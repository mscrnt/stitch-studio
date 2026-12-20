/** Downloads a project's pinned files, so that it can be opened without a connection. */
import { useCallback, useEffect, useState, useSyncExternalStore } from 'react';
import { ApiError, assetUrl, fetchAsset, fetchPhoto, loadForCopy, newId, renderPages } from '../projects/api.ts';
import type { Photo, PinnedFile, Project } from '../projects/types.ts';
import { currentUser, status } from './session.ts';
import { shellObstacle, shellReady, type ShellObstacle } from './shell.ts';
import { StoreError, deviceStore, photoAsset, type Kept, type KeepReason } from './store.ts';

export interface KeepState {
  /** `interrupted`: a window was closed during the download. `incomplete`: the browser removed some files. */
  state: 'unknown' | 'none' | 'downloading' | 'ready' | 'failed' | 'interrupted' | 'incomplete';
  reason: KeepReason | null;
  done: number;
  total: number;
  bytes: number;
}

const NOTHING: KeepState = { state: 'none', reason: null, done: 0, total: 0, bytes: 0 };
const running = new Map<string, AbortController>();
/** Resolves when a download has ended, however it ended. */
const ending = new Map<string, Promise<void>>();
const lockName = (user: string, project: string) => `stitch-keep:${user}:${project}`;

const sha256 = async (data: ArrayBuffer) =>
  Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', data)), byte => byte.toString(16).padStart(2, '0')).join('');

class KeepError extends Error {
  reason: KeepReason;
  constructor(reason: KeepReason) { super(reason); this.reason = reason; }
}

function reasonOf(error: unknown): KeepReason {
  if (error instanceof KeepError) return error.reason;
  if (error instanceof StoreError) return error.problem === 'full' ? 'full' : error.problem === 'signed_out' ? 'signed_out' : 'storage';
  if (error instanceof ApiError) {
    if (error.status === 401 || error.status === 403) return 'signed_out';
    if (error.status >= 400 && error.status < 500) return 'missing';
  }
  return 'network';
}

/**
 * Every file the workbench can show for this project. All of them belong to its pinned revision. With an approved written
 * pattern (ADR-031) also its approved bytes and the file it was read from: without them the copy is not complete.
 */
export function filesOf(detail: Project): PinnedFile[] {
  const files = detail.revision.sources.flatMap(({ original, pages }) => [...(original ? [original] : []), ...pages]);
  const native = detail.revision.native;
  for (const file of native ? [native.file, native.source.file] : []) if (file && !files.some(item => item.id === file.id)) files.push(file);
  for (const chart of detail.revision.charts ?? []) {
    // Missing source identity is missing content, never a ready offline chart.
    const source = chart.source ?? { id: `chart-source-${chart.sha256}`, sha256: chart.file_sha256,
      size: 0, media_type: '', filename: '', available: false };
    for (const file of [chart.file, chart.preview, source]) if (!files.some(item => item.id === file.id)) files.push(file);
  }
  return files;
}

/** Leave room for the changes that are made while offline. Some browsers report more than they allow; then a refused write says the same. */
async function needRoom(needed: number): Promise<void> {
  const { quota, usage } = await navigator.storage.estimate().catch(() => ({ quota: undefined, usage: undefined }));
  if (quota !== undefined && usage !== undefined && quota - usage < needed * 1.1 + 5_000_000) throw new KeepError('full');
}

async function download(user: string, project: string, attempt: string, signal: AbortSignal): Promise<void> {
  const keep = async (change: Parameters<typeof deviceStore.keep>[3], start = false) => {
    if (!await deviceStore.keep(user, project, attempt, change, start)) throw new KeepError('storage');
  };
  await keep({ state: 'downloading', reason: null, done: 0, total: 0, bytes: 0, assets: [] }, true);

  let detail = await loadForCopy(project);
  if (detail.revision.sources.some(item => item.source === 'pdf' && item.original?.available && !item.pages.length)) detail = await renderPages(project, true);
  const files = filesOf(detail);
  if (files.some(file => !file.available)) throw new KeepError('missing');
  const bytes = files.reduce((sum, file) => sum + file.size, 0);
  const present = await deviceStore.assetHashes(user, project);
  const missing = files.filter(file => present.get(file.id) !== file.sha256);

  await needRoom(missing.reduce((sum, file) => sum + file.size, 0));

  let done = files.length - missing.length;
  await keep({ total: files.length, done, bytes, assets: files.map(file => file.id) });
  for (const file of missing) {
    signal.throwIfAborted();
    const { data, type } = await fetchAsset(project, file.id, signal);
    if (data.byteLength !== file.size || await sha256(data) !== file.sha256) throw new KeepError('damaged');
    signal.throwIfAborted();
    if (!await deviceStore.putAsset(user, project, attempt, { asset: file.id, sha256: file.sha256, type, data })) throw new KeepError('storage');
    done += 1;
    await keep({ done });
  }
  // The small picture in lists is welcome, but nothing depends on it.
  if (detail.thumbnail_asset_id && !files.some(file => file.id === detail.thumbnail_asset_id)) {
    await fetchAsset(project, detail.thumbnail_asset_id, signal).then(async ({ data, type, etag }) => {
      const hash = await sha256(data);
      if (etag === `"${hash}"`) await deviceStore.putAsset(user, project, attempt, { asset: detail.thumbnail_asset_id!, sha256: hash, type, data });
    }).catch(() => undefined);
  }
  if (!await shellReady()) throw new KeepError('shell');
  signal.throwIfAborted();
  // Progress made during the download belongs in the copy as well.
  await keep({ state: 'ready', detail: await loadForCopy(project).catch(() => detail), saved_at: Date.now(), renew: false });
}

/** After the library was restored: fetch the kept projects again. What this browser has of their files is used where it is still the same. */
export async function renewKept(user: string): Promise<void> {
  const rows = await deviceStore.allKept(user).catch(() => []);
  for (const { project } of rows.filter(row => row.renew && (row.state === 'downloading' || row.reason === 'network'))) {
    if (currentUser() !== user) return;
    try {
      await loadForCopy(project);
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) await removeKept(project).catch(() => undefined);   // it was made after the backup
      continue;
    }
    await ending.get(project);
    await keepOffline(project);
  }
}

export function keepOffline(project: string): Promise<void> {
  const user = currentUser();
  if (!user || running.has(project) || shellObstacle()) return Promise.resolve();
  const work = fetchAll(user, project);
  ending.set(project, work);
  return work;
}

async function fetchAll(user: string, project: string): Promise<void> {
  const control = new AbortController();
  running.set(project, control);
  failures.delete(project);
  // Asking is all a page can do. The answer is shown, never assumed.
  void navigator.storage.persist?.().catch(() => false);
  const attempt = newId();
  try {
    await navigator.locks.request(lockName(user, project), { ifAvailable: true }, async lock => {
      if (!lock) return;   // another window is downloading it
      try {
        await download(user, project, attempt, control.signal);
      } catch (error) {
        if (control.signal.aborted) { await deviceStore.dropKept(user, project, attempt).catch(() => undefined); return; }
        const reason = reasonOf(error);
        if (reason === 'signed_out') return;
        const failed = { state: 'failed', reason } as const;
        // Without room, the unfinished copy makes place for changes.
        if (reason === 'full') await deviceStore.dropKept(user, project, attempt, { ...failed, done: 0 })
          .catch(() => deviceStore.dropKept(user, project, attempt)).catch(() => undefined);
        else await deviceStore.keep(user, project, attempt, failed).catch(() => undefined);
        failures.set(project, { attempt, reason });
      }
    });
  } finally {
    running.delete(project);
    listeners.forEach(listener => listener());
  }
}

/** What went wrong, for the case that storage cannot even hold the record of the failure. */
const failures = new Map<string, { attempt: string; reason: KeepReason }>();
const listeners = new Set<() => void>();

export function cancelKeep(project: string): void { running.get(project)?.abort(); }

export async function removeKept(project: string): Promise<void> {
  const user = currentUser();
  cancelKeep(project);
  failures.delete(project);
  if (user) await deviceStore.dropKept(user, project);
}

/** Signing out: nothing more may be fetched for the person who leaves. */
export function stopDownloads(): void {
  [...running.values(), ...fetching.values()].forEach(control => control.abort());
  failures.clear();
  photoFailures.clear();
}

// ── Progress photos, which are a choice of their own ───────────────────────

const SIDES = ['small', 'full'] as const;
const fetching = new Map<string, AbortController>();
const photoFailures = new Map<string, KeepReason>();

const missingOf = (photos: Photo[], there: Set<string>) => photos.filter(({ id }) => !SIDES.every(side => there.has(photoAsset(id, side))));

/** Fetches what is not here yet. What is claimed afterwards is counted from the files that are. */
export async function keepPhotos(project: string): Promise<void> {
  const user = currentUser();
  if (!user || fetching.has(project) || shellObstacle()) return;
  const control = new AbortController();
  fetching.set(project, control);
  photoFailures.delete(project);
  try {
    await navigator.locks.request(`stitch-photos:${user}:${project}`, { ifAvailable: true }, async lock => {
      if (!lock) return;   // another window is at it
      await deviceStore.wantPhotos(user, project, true);
      const photos = (await deviceStore.kept(user, project))?.detail?.records?.photos ?? [];
      const missing = missingOf(photos, await deviceStore.photoAssets(user, project));
      await needRoom(missing.reduce((sum, photo) => sum + photo.size + photo.thumb_size, 0));
      for (const photo of missing) for (const side of SIDES) {
        control.signal.throwIfAborted();
        const [sha, size] = side === 'full' ? [photo.sha256, photo.size] : [photo.thumb_sha256, photo.thumb_size];
        const data = await fetchPhoto(project, photo.id, side, control.signal, true);
        if (data.byteLength !== size || await sha256(data) !== sha) throw new KeepError('damaged');
        control.signal.throwIfAborted();
        if (!await deviceStore.putPhoto(user, project, photo.id, { asset: photoAsset(photo.id, side), sha256: sha, type: 'image/jpeg', data })) break;   // removed meanwhile
      }
    });
  } catch (error) {
    if (!control.signal.aborted) photoFailures.set(project, reasonOf(error));
  } finally {
    fetching.delete(project);
    listeners.forEach(listener => listener());
  }
}

export const cancelPhotos = (project: string): void => fetching.get(project)?.abort();

export async function dropPhotos(project: string): Promise<void> {
  const user = currentUser();
  cancelPhotos(project);
  photoFailures.delete(project);
  if (user) await deviceStore.wantPhotos(user, project, false).catch(error => { photoFailures.set(project, reasonOf(error)); listeners.forEach(listener => listener()); });
}

export interface PhotoCopies {
  /** The project itself is kept. Without it there is nothing to look at its photos in. */
  project: boolean; wanted: boolean; kept: number; busy: boolean; reason: KeepReason | null;
  /** Of what is not here. */
  bytes: number;
}

export function usePhotoCopies(project: string, photos: Photo[]): PhotoCopies | null {
  const user = currentUser();
  const [state, setState] = useState<PhotoCopies | null>(null);
  const load = useCallback(() => {
    if (!user) return;
    void Promise.all([deviceStore.kept(user, project), deviceStore.photoAssets(user, project)]).then(([row, there]) => {
      const missing = missingOf(photos, there);
      setState({
        project: row?.state === 'ready', wanted: Boolean(row?.photos), kept: photos.length - missing.length, busy: fetching.has(project),
        reason: photoFailures.get(project) ?? null, bytes: missing.reduce((sum, photo) => sum + photo.size + photo.thumb_size, 0),
      });
    }, () => setState(null));
  }, [user, project, photos]);
  useEffect(() => {
    load();
    listeners.add(load);
    const unwatch = deviceStore.watch(message => { if (message.topic === 'kept' && message.project === project) load(); });
    return () => { listeners.delete(load); unwatch(); };
  }, [load, project]);
  return state;
}

/** A photo from this device if it is here, otherwise from the server. It is never left in the browser's own cache. */
export function usePhoto(project: string, photo: Photo, side: 'full' | 'small'): { source?: string; missing: boolean } {
  const user = currentUser();
  const { online } = useSyncExternalStore(status.subscribe, status.get);
  const [state, setState] = useState<{ source?: string; missing: boolean }>({ missing: false });
  const shown = state.source !== undefined;
  useEffect(() => {
    if (shown) return undefined;
    const control = new AbortController();
    const load = async () => {
      const copy = user ? await deviceStore.asset(user, project, photoAsset(photo.id, side)).catch(() => null) : null;
      const data = copy?.data ?? await fetchPhoto(project, photo.id, side, control.signal);
      if (!control.signal.aborted) setState({ source: URL.createObjectURL(new Blob([data], { type: 'image/jpeg' })), missing: false });
    };
    load().catch(() => { if (!control.signal.aborted) setState({ missing: true }); });
    return () => control.abort();
  }, [user, project, photo.id, side, online, shown]);   // try again when the connection returns
  useEffect(() => () => { if (state.source) URL.revokeObjectURL(state.source); }, [state.source]);
  return state;
}

async function stateOf(project: string, row: Kept | null): Promise<KeepState> {
  const failure = failures.get(project);
  if (!row) return failure ? { ...NOTHING, state: 'failed', reason: failure.reason } : NOTHING;
  const facts = { reason: row.reason, done: row.done, total: row.total, bytes: row.bytes };
  if (row.state === 'ready') return { ...facts, state: row.missing ? 'incomplete' : 'ready' };
  if (row.state === 'failed') return { ...facts, state: 'failed' };
  if (failure?.attempt === row.attempt) return { ...facts, state: 'failed', reason: failure.reason };
  const { held = [] } = await navigator.locks?.query() ?? {};
  return { ...facts, state: held.some(lock => lock.name === lockName(row.user, project)) ? 'downloading' : 'interrupted' };
}

export function useKeepState(project: string): KeepState {
  const user = currentUser();
  const [state, setState] = useState<KeepState>({ ...NOTHING, state: 'unknown' });
  const load = useCallback(() => {
    if (!user) return;
    deviceStore.kept(user, project).then(row => stateOf(project, row), () => stateOf(project, null)).then(setState, () => undefined);
  }, [user, project]);
  useEffect(() => {
    load();
    listeners.add(load);
    const unwatch = deviceStore.watch(message => { if (message.topic === 'kept' && message.project === project) load(); });
    return () => { listeners.delete(load); unwatch(); };
  }, [load, project]);
  return state;
}

export const obstacle = (): ShellObstacle => shellObstacle();

/** A pinned text: from the copy on this device if there is one, otherwise from the server. `null` while neither answers. */
export function usePinnedText(project: string, file: PinnedFile, online: boolean): { text: string | null; failed: boolean } {
  const user = currentUser();
  const [state, setState] = useState<{ text: string | null; failed: boolean }>({ text: null, failed: false });
  useEffect(() => {
    const control = new AbortController();
    const load = async () => {
      const copy = user ? await deviceStore.asset(user, project, file.id).catch(() => null) : null;
      const { data } = copy ?? await fetchAsset(project, file.id, control.signal);
      if (!control.signal.aborted) setState({ text: new TextDecoder().decode(data), failed: false });
    };
    load().catch(() => { if (!control.signal.aborted) setState(current => ({ ...current, failed: current.text === null })); });
    return () => control.abort();
  }, [user, project, file.id, online]);   // try again when the connection returns
  return state;
}

/** The address to show a pinned file from: the copy on this device if there is one, otherwise the server. */
export function usePinnedFile(project: string, asset: string | null): string | undefined {
  const user = currentUser();
  const [source, setSource] = useState<string>();
  useEffect(() => {
    if (!asset) return undefined;
    let address = '', current = true;
    const online = () => { if (current) setSource(assetUrl(project, asset)); };
    if (!user) { online(); return undefined; }
    deviceStore.asset(user, project, asset).then(copy => {
      if (!current) return;
      if (!copy) { online(); return; }
      address = URL.createObjectURL(new Blob([copy.data], { type: copy.type }));
      setSource(address);
    }, online);
    return () => { current = false; if (address) URL.revokeObjectURL(address); };
  }, [user, project, asset]);
  return source;
}

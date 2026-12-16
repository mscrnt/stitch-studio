/** Downloads a project's pinned files, so that it can be opened without a connection. */
import { useCallback, useEffect, useState } from 'react';
import { ApiError, assetUrl, fetchAsset, loadForCopy, newId, renderPages } from '../projects/api.ts';
import type { PinnedFile, Project } from '../projects/types.ts';
import { currentUser } from './session.ts';
import { shellObstacle, shellReady, type ShellObstacle } from './shell.ts';
import { StoreError, deviceStore, type Kept, type KeepReason } from './store.ts';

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

/** Every file the workbench can show for this project. All of them belong to its pinned revision. */
export function filesOf(detail: Project): PinnedFile[] {
  return detail.revision.sources.flatMap(({ original, pages }) => [...(original ? [original] : []), ...pages]);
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

  const { quota, usage } = await navigator.storage.estimate().catch(() => ({ quota: undefined, usage: undefined }));
  const needed = missing.reduce((sum, file) => sum + file.size, 0);
  // Leave room for the changes that are made while offline. Some browsers report more than they allow;
  // then the refused write below says the same.
  if (quota !== undefined && usage !== undefined && quota - usage < needed * 1.1 + 5_000_000) throw new KeepError('full');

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
        if (reason === 'full') await deviceStore.dropKept(user, project, attempt, { ...failed, done: 0 }).catch(() => undefined);
        else await deviceStore.keep(user, project, attempt, failed).catch(() => undefined);
        failures.set(project, reason);
      }
    });
  } finally {
    running.delete(project);
    listeners.forEach(listener => listener());
  }
}

/** What went wrong, for the case that storage cannot even hold the record of the failure. */
const failures = new Map<string, KeepReason>();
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
  running.forEach(control => control.abort());
  failures.clear();
}

async function stateOf(project: string, row: Kept | null): Promise<KeepState> {
  if (!row) return failures.has(project) ? { ...NOTHING, state: 'failed', reason: failures.get(project)! } : NOTHING;
  const facts = { reason: row.reason, done: row.done, total: row.total, bytes: row.bytes };
  if (row.state === 'ready') return { ...facts, state: row.missing ? 'incomplete' : 'ready' };
  if (row.state === 'failed') return { ...facts, state: 'failed' };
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

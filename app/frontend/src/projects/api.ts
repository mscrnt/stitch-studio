import {browserStorage,previewUrl} from '../utils/preview.mjs';
/** The /api/projects client, and the one live sync object per user and project. */
import { authHeaders } from '../utils/api.js';
import { checkConnection, currentUser, status } from '../offline/session.ts';
import { deviceStore } from '../offline/store.ts';
import { isCurrent, onVisitEnd, shownVisit, visitIsOver } from '../offline/visit.ts';
import type {
  AddedDetail, CounterChange, Counters, DueReminder, EventAnswer, Photo, Project, ProjectPattern, ProjectStatus, ProjectSummary, ReadingPlace, RecordAnswer, Records, RevisionSummary, Versioned, Work,
} from './types.ts';
import { RecordSync, projectRecords } from './records.ts';
import type { Moment } from './timer.ts';
import { CounterSync, DraftSync, projectCounter, projectPrefix, readLegacy, type Legacy } from './sync.ts';

export class ApiError extends Error {
  status: number;
  code: string;
  current: unknown;
  detail: Record<string, unknown>;

  constructor(status: number, code: string, message: string, current?: unknown, detail: Record<string, unknown> = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.current = current;
    this.detail = detail;
  }
}

/** The library was restored from a backup after this was asked. The pages load again, and waiting work is sent again. */
const restored = () => new ApiError(0, 'library_restored', 'The library was restored from a backup');

/** The page that asked is from a sign-in that has ended. The server may have done it all the same. */
const over = () => new ApiError(0, 'visit_over', 'The sign-in changed');
export const isOver = (error: unknown): boolean => error instanceof ApiError && error.code === 'visit_over';

/** No answer from Stitch Studio itself, as opposed to an answer that says no. */
export const isUnreachable = (error: unknown): boolean => error instanceof ApiError && error.code === 'unreachable';
const GATEWAY = [502, 503, 504];

interface CallInit extends RequestInit {
  timeout?: number;
  /** The library that the versions in this request are from. The server refuses the request if it has another one. */
  library?: string | null;
  /**
   * Waiting work and copies for this device belong to the person, also after they had to sign in again.
   * Everything else belongs to the visit of the page that asks.
   */
  lasting?: boolean;
}

/** How far the server's clock was in front of this device's, to about a second. */
let offset: number | null = null;
export const clock = (): Moment => ({ wall: Date.now(), mono: performance.now(), offset });

function hear(response: Response, asked: number): void {
  const said = Date.parse(response.headers.get('date') ?? ''), now = Date.now();
  if (said && now >= asked && now - asked < 10_000) offset = said + 500 - (asked + now) / 2;
}

/** `read` takes the answer in. It can end long after the first lines of the answer, so whose it is, is looked at again then. */
async function call<T>(path: string, read: (response: Response) => Promise<T>, init: CallInit = {}): Promise<T> {
  const { timeout = 20_000, library = deviceStore.library, lasting = false, signal, headers, ...rest } = init;
  const user = currentUser(), visit = shownVisit();
  const check = () => { if (lasting ? currentUser() !== user : !isCurrent(visit)) throw over(); };
  check();
  const limit = AbortSignal.timeout(timeout), asked = Date.now();
  let response: Response;
  try {
    response = await window.fetch(`/api${path}`, {
      ...rest, credentials: 'include', signal: signal ? AbortSignal.any([signal, limit]) : limit,
      // The server compares this with its own session, so one person's waiting work cannot become another's.
      headers: { ...authHeaders(), ...(user ? { 'X-Stitch-User': user } : {}), ...(library ? { 'X-Stitch-Library': library } : {}), ...headers },
    });
  } catch {
    signal?.throwIfAborted();
    void checkConnection();
    throw new ApiError(0, 'unreachable', 'No connection');
  }
  if (response.ok) {
    let answer: T;
    try {
      hear(response, asked);
      answer = await read(response);
    } catch {
      signal?.throwIfAborted();
      check();
      throw new ApiError(0, 'unreachable', 'Unexpected answer');   // something in between answered in its name, or the rest got lost
    }
    // Versions are only compared within one library, so an answer of the one before must not get any further.
    if (library !== deviceStore.library) throw restored();
    check();
    return answer;
  }
  if (GATEWAY.includes(response.status)) { void checkConnection(); throw new ApiError(0, 'unreachable', response.statusText); }
  const detail = (await response.json().catch(() => null))?.detail;
  const known = detail && typeof detail === 'object' && !Array.isArray(detail) ? detail : {};
  if (known.code === 'library_restored') { void checkConnection(); throw restored(); }
  if (library !== deviceStore.library) throw restored();
  if (response.status === 401 || known.code === 'password_change_required') void checkConnection();
  check();
  throw new ApiError(response.status, known.code ?? `http_${response.status}`,
    known.message ?? (typeof detail === 'string' ? detail : response.statusText), known.current, known);
}

const json = <T>(response: Response) => response.json() as Promise<T>;

export function request<T>(method: string, path: string, body?: unknown, timeout = 20_000, library = deviceStore.library, lasting = false): Promise<T> {
  const text = body === undefined ? undefined : JSON.stringify(body);
  return call<T>(path, json, {
    method, body: text, library, lasting, headers: text ? { 'Content-Type': 'application/json' } : {},
    timeout: path.endsWith('/render-pages') ? 180_000 : timeout,
    keepalive: method !== 'GET' && (text?.length ?? 0) < 15_000,   // lets a save outlive a closing page
  });
}

/** For waiting work, see `lasting`. */
const deliverWork = <T>(method: string, path: string, body?: unknown): Promise<T> => request<T>(method, path, body, undefined, undefined, true);

/** Sends files. The server looks at the files themselves, whatever their names and types say. */
export const send = <T>(path: string, body: FormData, timeout = 120_000, method = 'POST'): Promise<T> =>
  call<T>(path, json, { method, body, timeout });

export async function upload<T>(path: string, file: Blob): Promise<T> {
  const body = new FormData();
  body.append('file', file, 'photo');
  return send<T>(path, body);
}

/** A file to save, with the name the server gives it. */
export const fetchFile = (path: string): Promise<{ data: Blob; name: string }> => call(path, async response => {
  const name = /filename\*=UTF-8''([^;]+)/.exec(response.headers.get('content-disposition') ?? '')?.[1];
  return { data: await response.blob(), name: name ? decodeURIComponent(name) : 'pattern' };
}, { timeout: 300_000, cache: 'no-store' });

/** A picture and what the server says about it in a header (a chart page: its size and how many pages there are). */
export const fetchPicture = (path: string, header: string, signal?: AbortSignal): Promise<{ data: Blob; about: string | null }> => call(path, async response => (
  { data: await response.blob(), about: response.headers.get(header) }
), { timeout: 60_000, cache: 'no-store', signal });

/** Whose pinned files: the project's own version, or (ST-160) a pattern added to it. A device keeps both under the project. */
export type Pinned = string | { project: string; pattern: string };
export const pinnedProject = (pinned: Pinned) => (typeof pinned === 'string' ? pinned : pinned.project);
/** One string for a pinned source, for a hook that must not start again for an equal object. */
export const pinnedKey = (pinned: Pinned) => (typeof pinned === 'string' ? pinned : `${pinned.project}/${pinned.pattern}`);
const pinnedAt = (pinned: Pinned) => (typeof pinned === 'string' ? at(pinned)
  : `${at(pinned.project)}/patterns/${encodeURIComponent(pinned.pattern)}`);

export const fetchAsset = (pinned: Pinned, assetId: string, signal: AbortSignal) =>
  call(`${pinnedAt(pinned)}/assets/${encodeURIComponent(assetId)}`, async response => (
    { data: await response.arrayBuffer(), type: response.headers.get('content-type') ?? '', etag: response.headers.get('etag') }
  ), { signal, timeout: 120_000, cache: 'no-store', lasting: true });

const at = (projectId: string) => `/projects/${encodeURIComponent(projectId)}`;

// ── Progress photos. Every answer is the whole of the project's records ──

const photoAt = (projectId: string, id: string) => `${at(projectId)}/photos/${encodeURIComponent(id)}`;

/** Sending it again after a lost answer uses the same `id`, and makes no second photo. */
export function addPhoto(projectId: string, id: string, file: Blob, caption: string, takenOn: string): Promise<Records> {
  const body = new FormData();
  for (const [name, value] of [['photo_id', id], ['caption', caption], ['taken_on', takenOn]] as const) body.append(name, value);
  body.append('file', file, 'photo');
  return send<Records>(`${at(projectId)}/photos`, body);
}
export const changePhoto = (projectId: string, photo: Photo, data: { op_id: string; caption: string; taken_on: string }) =>
  request<Records>('PUT', photoAt(projectId, photo.id), { ...data, version: photo.version });
export const removePhoto = (projectId: string, id: string) => request<Records>('DELETE', photoAt(projectId, id));
/** `lasting`: for the copy on this device. */
export const fetchPhoto = (projectId: string, id: string, side: 'full' | 'small', signal: AbortSignal, lasting = false) =>
  call(`${photoAt(projectId, id)}/${side}`, async response => response.arrayBuffer(), { signal, timeout: 120_000, cache: 'no-store', lasting });

export const loadWork = (projectId: string, offset: number) => request<{ work: Work[]; work_count: number }>('GET', `${at(projectId)}/work?offset=${offset}`);
export interface PastWork { started_at: string; ended_at: string; note: string; removed: boolean; saved_at: string }
export const workHistory = (projectId: string, id: string) =>
  request<{ history: PastWork[] }>('GET', `${at(projectId)}/work/${encodeURIComponent(id)}/history`).then(answer => answer.history);

export const listProjects = (filter: { status?: string; recipe_id?: string } = {}) =>
  request<{ projects: ProjectSummary[] }>('GET', `/projects?${new URLSearchParams(filter)}`).then(answer => answer.projects);
export const loadProject = (id: string) => request<Project>('GET', at(id));
/** For copies on this device. */
export const loadForCopy = (id: string) => deliverWork<Project>('GET', at(id));
export type { AddedDetail };
const linkAt = (projectId: string, linkId: string) => `${at(projectId)}/patterns/${encodeURIComponent(linkId)}`;
export const loadAddedPattern = (projectId: string, linkId: string) => request<AddedDetail>('GET', linkAt(projectId, linkId));
/** For copies on this device. */
export const loadAddedForCopy = (projectId: string, linkId: string) => deliverWork<AddedDetail>('GET', linkAt(projectId, linkId));
export const renderAddedPages = (projectId: string, linkId: string) => request<AddedDetail>('POST', `${linkAt(projectId, linkId)}/render-pages`);
export const removeProjectPattern = (projectId: string, linkId: string) => request<{ removed: string }>('DELETE', linkAt(projectId, linkId));
/** ST-160: add a pattern to a project, as it is now or as the saved version named. The same project and pattern always
 * give the one link (created: false); another version of a pattern it has is refused (pattern_added_other_version). */
export const addProjectPattern = (projectId: string, recipeId: string, revisionId?: string) =>
  request<{ pattern: ProjectPattern; created: boolean }>('POST', `${at(projectId)}/patterns`, { recipe_id: recipeId, ...(revisionId ? { revision_id: revisionId } : {}) });
export const createProject = (data: {
  recipe_id: string; revision_id?: string; name: string; status: 'planned' | 'active'; creation_key: string;
}) => request<Project>('POST', '/projects', data);
/** `library`: of the project on screen, whose version this is. */
export const updateProject = (id: string, data: { version: number; name?: string; status?: ProjectStatus }, library?: string) =>
  request<Project>('PUT', at(id), data, undefined, library);
export const deleteProject = (id: string) => request<unknown>('DELETE', at(id), undefined, 60_000);
export const renderPages = (id: string, lasting = false) => request<Project>('POST', `${at(id)}/render-pages`, undefined, undefined, undefined, lasting);
export const adoptEarlierProgress = (id: string) => request<Project>('POST', `${at(id)}/earlier-progress`);
export const addCounter = (id: string, key: string, label: string) =>
  request<{ counters: Counters }>('POST', `${at(id)}/counters`, { key, label });
export const removeCounter = (id: string, key: string) =>
  request<{ counters: Counters }>('DELETE', `${at(id)}/counters/${encodeURIComponent(key)}`);
export const assetUrl = (pinned: Pinned, assetId: string) => previewUrl(`/api${pinnedAt(pinned)}/assets/${encodeURIComponent(assetId)}`);
export const listRevisions = (recipeId: string) => request<{ current_revision_id: string | null; revisions: RevisionSummary[] }>(
  'GET', `/recipes/${encodeURIComponent(recipeId)}/revisions`);

// crypto.randomUUID needs HTTPS, and home servers are often reached over plain HTTP.
export function newId(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('');
}

export function readNotes(current: unknown): Versioned<string> {
  const { body, revision } = current as Project['notes'];
  return { value: body, revision };
}

export function readPlace(current: unknown): Versioned<ReadingPlace> {
  const { source, page, page_offset, scroll_y, zoom, section, cue, native, chart, revision } = current as Project['position'];
  // A server or a kept copy from before steps or written places says nothing about them: then nothing is sent about them either.
  return { value: { source, page, page_offset, scroll_y, zoom, section, ...(cue === undefined ? {} : { cue }), ...(native === undefined ? {} : { native }), ...(chart === undefined ? {} : { chart }) }, revision };
}

// ── Reading with or without a connection ─────────────────────────────────

function partsDone(...of: Parameters<typeof projectRecords>) {
  const { parts } = projectRecords(...of);
  return { done: parts.filter(part => part.done).length, total: parts.length };
}

/** This person's kept projects, with the changes that only this device knows. */
async function keptProjects(user: string): Promise<ProjectSummary[]> {
  const [kept, unsent] = await Promise.all([deviceStore.allKept(user), deviceStore.unsent(user)]);
  const time = (iso: string) => Date.parse(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`) || 0;
  return kept.flatMap(({ state, missing, detail }) => {
    if (state !== 'ready' || missing || !detail) return [];
    const work = unsent.find(item => item.project === detail.id);
    const place = work?.drafts.find(draft => draft.name === 'place')?.value as ReadingPlace | undefined;
    return [{ at: Math.max(time(detail.updated_at), work?.at ?? 0), summary: {
      ...detail, section: place?.section ?? detail.section, page: place?.page ?? detail.page,
      counters: detail.counters.items.map(item => ({ key: item.key, label: item.label, value: projectCounter(item, work?.changes ?? []).value })),
      parts: partsDone(detail.records ?? null, work?.records ?? []),
    } }];
  }).sort((a, b) => b.at - a.at).map(({ summary }) => summary);
}

export interface ProjectList { projects: ProjectSummary[]; local: boolean }

/** All projects from the server, or the kept ones when there is no connection. A refusal stays a refusal. */
export async function browseProjects(): Promise<ProjectList> {
  const user = currentUser();
  try {
    if (!status.get().online && user) return { projects: await keptProjects(user), local: true };
    return { projects: await listProjects(), local: false };
  } catch (error) {
    if (!user || !isUnreachable(error)) throw error;
    return { projects: await keptProjects(user), local: true };
  }
}

export interface Upcoming { reminders: (DueReminder & { waiting?: boolean })[]; local: boolean }

/** Open reminders of all projects, the next one first, with what only this device knows. Without a connection, those of the kept projects. */
export async function browseReminders(): Promise<Upcoming> {
  const user = currentUser();
  const combine = async (of: Map<string, { name: string; reminders: DueReminder[] }>, local: boolean): Promise<Upcoming> => {
    for (const { project, name, records } of user ? await deviceStore.unsent(user).catch(() => []) : []) {
      if (!of.has(project)) of.set(project, { name, reminders: [] });
      of.get(project)!.reminders = projectRecords({ reminders: of.get(project)!.reminders }, records).reminders as DueReminder[];
    }
    return { local, reminders: [...of].flatMap(([id, { name, reminders }]) => reminders.filter(item => item.state === 'open')
      .map(item => ({ ...item, project_id: id, project_name: item.project_name ?? name }))).sort((a, b) => a.due_at.localeCompare(b.due_at)) };
  };
  const kept = async () => combine(new Map((user ? await deviceStore.allKept(user) : []).flatMap(({ project, detail }) => (
    detail ? [[project, { name: detail.name, reminders: (detail.records?.reminders ?? []) as DueReminder[] }]] : []))), true);
  if (!status.get().online) return kept();
  try {
    const of = new Map<string, { name: string; reminders: DueReminder[] }>();
    for (const item of (await request<{ reminders: DueReminder[] }>('GET', '/reminders')).reminders) {
      if (!of.has(item.project_id)) of.set(item.project_id, { name: item.project_name, reminders: [] });
      of.get(item.project_id)!.reminders.push(item);
    }
    return await combine(of, false);
  } catch (error) {
    if (!isUnreachable(error)) throw error;
    return kept();
  }
}

export interface OpenedProject { project: Project; local: boolean }

export async function openProject(id: string): Promise<OpenedProject> {
  const user = currentUser();
  const copy = async () => {
    const kept = user ? await deviceStore.kept(user, id).catch(() => null) : null;
    if (kept?.state !== 'ready' || kept.missing || !kept.detail) throw new ApiError(0, 'not_kept', 'Not kept on this device');
    return { project: kept.detail, local: true };
  };
  if (!status.get().online) return copy();
  try {
    return { project: await freshProject(id), local: false };
  } catch (error) {
    if (!isUnreachable(error)) throw error;
    return copy();
  }
}

/** Loads from the server and lets a kept copy follow. */
export async function freshProject(id: string): Promise<Project> {
  const project = await loadProject(id);
  followServer(project);
  return project;
}

export function followServer(project: Project): void {
  const user = currentUser();
  if (user) void deviceStore.refresh(user, project).catch(() => undefined);
}

// ── Work in progress ───────────────────────────────────────────────────────

const exclusive = async (name: string, work: () => Promise<void>): Promise<boolean> => {
  // Only secure addresses have locks. Without them two windows may send the same event; the server counts it once.
  if (!navigator.locks) { await work(); return true; }
  return navigator.locks.request(`stitch-send:${name}`, { ifAvailable: true }, async lock => {
    if (lock) await work();
    return lock !== null;
  });
};

export interface ProjectSync {
  counters: CounterSync; notes: DraftSync<string>; place: DraftSync<ReadingPlace>; records: RecordSync;
  /** ST-160: the place in each pattern added to it, by link. Made when first wanted. */
  links: Map<string, DraftSync<ReadingPlace>>;
}

const live = new Map<string, ProjectSync>();

/** The same object for as long as this user is signed in, so leaving a project does not interrupt its saves. */
export function projectSync(userId: string, projectId: string): ProjectSync {
  const prefix = projectPrefix(userId, projectId);
  let sync = live.get(prefix);
  if (!sync) {
    const shared = { store: deviceStore.work(userId, projectId), newId, exclusive };
    sync = {
      counters: new CounterSync(prefix, {
        ...shared,
        send: (change: CounterChange) => deliverWork<EventAnswer>('POST', `${at(projectId)}/counter-events`, change),
        load: () => loadForCopy(projectId).then(project => project.counters),
      }),
      notes: new DraftSync<string>(prefix, 'notes', {
        ...shared, delay: 800, read: readNotes, combine: (one, other) => [one, other].filter(Boolean).join('\n\n'),
        save: (base, body) => deliverWork<unknown>('PUT', `${at(projectId)}/notes`, { base_revision: base, body }).then(readNotes),
      }),
      place: new DraftSync<ReadingPlace>(prefix, 'place', {
        ...shared, delay: 800, read: readPlace, combine: one => one,
        save: (base, place) => deliverWork<unknown>('PUT', `${at(projectId)}/position`, { base_revision: base, ...place }).then(readPlace),
      }),
      records: new RecordSync(prefix, {
        ...shared, clock,
        send: change => deliverWork<RecordAnswer>('POST', `${at(projectId)}/records`, change),
        load: () => deliverWork<Records>('GET', `${at(projectId)}/records`),
      }),
      links: new Map(),
    };
    live.set(prefix, sync);
  }
  return sync;
}

/** ST-160: where the person is in a pattern added to the project. Kept and sent like the project's own place, but by link;
 * a link that was taken out since has no place any more, so what was waiting for it is let go. */
export function linkPlace(userId: string, projectId: string, linkId: string): DraftSync<ReadingPlace> {
  const sync = projectSync(userId, projectId);
  let place = sync.links.get(linkId);
  if (!place) {
    place = new DraftSync<ReadingPlace>(projectPrefix(userId, projectId), `place:${linkId}`, {
      store: deviceStore.work(userId, projectId), newId, exclusive, delay: 800, read: readPlace, combine: one => one,
      save: (base, { cue: _step, ...value }) => deliverWork<unknown>('PUT', `${at(projectId)}/patterns/${encodeURIComponent(linkId)}/position`,
        { base_revision: base, ...value }).then(readPlace, error => {
        if (error instanceof ApiError && error.code === 'project_pattern_not_found') return { value, revision: base ?? 0 };
        throw error;
      }),
    });
    sync.links.set(linkId, place);
  }
  return place;
}

const parts = (sync: ProjectSync) => [sync.counters, sync.notes, sync.place, sync.records, ...sync.links.values()];
const everySync = () => [...live.values()].flatMap(parts);

// In the same step in which requests begin to name the other library.
deviceStore.watch(message => { if (message.topic === 'library') everySync().forEach(sync => sync.renew()); });

// A timer is looked at whenever the page goes and comes, because in between the device may sleep or forget the page.
const lookAtTimers = () => live.forEach(sync => void sync.records.look());
document.addEventListener('visibilitychange', lookAtTimers);
window.addEventListener('pageshow', lookAtTimers);
onVisitEnd(() => { if (visitIsOver()) live.forEach(sync => sync.records.visitEnded()); });

// What storage refused exists only in this window, so closing it needs a decision. The browser asks the question.
window.addEventListener('beforeunload', event => {
  if (everySync().some(sync => { const { unstored, storage } = sync.view(); return unstored && storage; })) event.preventDefault();
});

/** Send everything that is waiting, for example when the page is hidden or the network returns. */
export const sendWaiting = () => everySync().forEach(sync => sync.retry());

/** Finish what earlier visits could not deliver, in every project of this person. */
export async function resumeWaiting(userId: string): Promise<boolean> {
  const unsent = await deviceStore.unsent(userId).catch(() => null);
  if (currentUser() !== userId) return false;
  for (const { project, drafts } of unsent ?? []) {
    projectSync(userId, project);
    for (const { name } of drafts) if (name.startsWith('place:')) linkPlace(userId, project, name.slice('place:'.length));
  }
  sendWaiting();
  return unsent !== null;
}

/** The signed-in person changed: nothing of the previous one may be sent or shown. */
export function closeProjects(): void {
  everySync().forEach(sync => sync.close());
  live.clear();
}

export interface UnsentWork { project: string; name: string; count: number; timer?: 'running' | 'review' }

/** `unknown`: this browser could not read what it has stored, so there may be more. That is never the same as nothing. */
export interface UnsentReport { items: UnsentWork[]; unknown: boolean }

/** Everything that would be lost if this device forgot it now, including what could not be stored. */
export async function unsentWork(userId: string, only?: string): Promise<UnsentReport> {
  const found = new Map<string, UnsentWork>();
  const stored = await deviceStore.unsent(userId).catch(() => null);
  for (const item of stored ?? []) {
    found.set(item.project, { project: item.project, name: item.name, count: item.changes.length + item.drafts.length + item.records.length,
      timer: item.run ? item.run.state === 'review' ? 'review' : 'running' : undefined });
  }
  for (const [prefix, sync] of live) {
    const project = decodeURIComponent(prefix.split(':')[2]!);
    const views = parts(sync).map(part => part.view());
    if (!prefix.startsWith(projectPrefix(userId, '')) || found.has(project) || !views.some(view => view.unstored)) continue;
    found.set(project, { project, name: '', count: views.filter(view => view.unstored).length });
  }
  // Records of an earlier version that could not be taken over yet, or not be read.
  const legacy = oldRecords(userId);
  for (const { project, changes, drafts } of legacy.work) {
    if (!found.has(project)) found.set(project, { project, name: '', count: changes.length + drafts.length });
  }
  if (legacy.unreadable.length && only === undefined) found.set('', { project: '', name: '', count: legacy.unreadable.length });
  return { items: [...found.values()].filter(item => only === undefined || item.project === only), unknown: stored === null };
}

function oldRecords(userId: string): Pick<Legacy, 'work' | 'unreadable'> {
  try { return readLegacy(browserStorage(), userId); } catch { return { work: [], unreadable: [] }; }
}

/** Try to send now, and report what is still left when nothing moves any more. A timer that runs is stopped, so that its time can be sent. */
export async function deliver(userId: string, only?: string): Promise<UnsentReport> {
  const known = await resumeWaiting(userId);
  const mine = [...live].filter(([prefix]) => prefix.startsWith(only === undefined ? projectPrefix(userId, '') : projectPrefix(userId, only))).map(([, sync]) => sync);
  await Promise.all(mine.flatMap(parts).map(part => part.ready));
  for (const { records } of mine) if (records.view().run?.state === 'running') await records.stop();
  const until = Date.now() + 20_000;
  for (;;) {
    const left = await unsentWork(userId, only);
    if (!known || left.unknown) return { ...left, unknown: true };
    const stuck = everySync().some(sync => { const { problem, unstored, storage } = sync.view(); return problem || (unstored && storage); })
      || !mine.some(({ counters, notes, place, records, links }) => counters.view().waiting || records.view().waiting
        || [notes.view(), place.view(), ...[...links.values()].map(link => link.view())].some(draft => draft.state === 'saving' && !draft.rejected));
    if (!left.items.length || Date.now() > until || !status.get().online || stuck) return left;
    await new Promise(resolve => { setTimeout(resolve, 250); });
  }
}

/** The person decided to give up this project's unsent changes. */
export async function discardWork(userId: string, projectId: string): Promise<void> {
  // Fails before anything else changes, so that work that is still there stays in use.
  await deviceStore.discardWork(userId, projectId);
  for (const { project, changes, drafts } of oldRecords(userId).work) {
    if (project === projectId) for (const { key } of [...changes, ...drafts]) browserStorage().removeItem(key);
  }
  const prefix = projectPrefix(userId, projectId);
  const sync = live.get(prefix);
  if (sync) parts(sync).forEach(part => part.close());
  live.delete(prefix);
}

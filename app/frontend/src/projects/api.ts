/** The /api/projects client, and the one live sync object per user and project. */
import { authHeaders } from '../utils/api.js';
import { checkConnection, currentUser, status } from '../offline/session.ts';
import { deviceStore } from '../offline/store.ts';
import type {
  CounterChange, Counters, EventAnswer, Project, ProjectStatus, ProjectSummary, ReadingPlace, RevisionSummary, Versioned,
} from './types.ts';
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

/** No answer from Stitch Studio itself, as opposed to an answer that says no. */
export const isUnreachable = (error: unknown): boolean => error instanceof ApiError && error.code === 'unreachable';
const GATEWAY = [502, 503, 504];

interface CallInit extends RequestInit {
  timeout?: number;
  /** The library that the versions in this request are from. The server refuses the request if it has another one. */
  library?: string | null;
}

async function call(path: string, init: CallInit = {}): Promise<Response> {
  const { timeout = 20_000, library = deviceStore.library, signal, headers, ...rest } = init;
  const user = currentUser();
  const limit = AbortSignal.timeout(timeout);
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
  if (response.ok) return response;
  if (GATEWAY.includes(response.status)) { void checkConnection(); throw new ApiError(0, 'unreachable', response.statusText); }
  const detail = (await response.json().catch(() => null))?.detail;
  const known = detail && typeof detail === 'object' && !Array.isArray(detail) ? detail : {};
  if (known.code === 'library_restored') { void checkConnection(); throw restored(); }
  if (library !== deviceStore.library) throw restored();
  if (response.status === 401 || known.code === 'password_change_required') void checkConnection();
  throw new ApiError(response.status, known.code ?? `http_${response.status}`,
    known.message ?? (typeof detail === 'string' ? detail : response.statusText), known.current, known);
}

export async function request<T>(method: string, path: string, body?: unknown, timeout = 20_000, library = deviceStore.library): Promise<T> {
  const text = body === undefined ? undefined : JSON.stringify(body);
  const response = await call(path, {
    method, body: text, library, headers: text ? { 'Content-Type': 'application/json' } : {},
    timeout: path.endsWith('/render-pages') ? 180_000 : timeout,
    keepalive: method !== 'GET' && (text?.length ?? 0) < 15_000,   // lets a save outlive a closing page
  });
  // Something between here and the server answered in its name.
  const answer = await response.json().catch(() => { throw new ApiError(0, 'unreachable', 'Unexpected answer'); }) as T;
  // Versions are only compared within one library, so an answer of the one before must not get any further.
  if (library !== deviceStore.library) throw restored();
  return answer;
}

/** Sends files. The server looks at the files themselves, whatever their names and types say. */
export async function send<T>(path: string, body: FormData, timeout = 120_000, method = 'POST'): Promise<T> {
  const response = await call(path, { method, body, timeout });
  return response.json().catch(() => { throw new ApiError(0, 'unreachable', 'Unexpected answer'); }) as Promise<T>;
}

export async function upload<T>(path: string, file: Blob): Promise<T> {
  const body = new FormData();
  body.append('file', file, 'photo');
  return send<T>(path, body);
}

/** A file to save, with the name the server gives it. */
export async function fetchFile(path: string): Promise<{ data: Blob; name: string }> {
  const response = await call(path, { timeout: 300_000, cache: 'no-store' });
  const name = /filename\*=UTF-8''([^;]+)/.exec(response.headers.get('content-disposition') ?? '')?.[1];
  try {
    return { data: await response.blob(), name: name ? decodeURIComponent(name) : 'pattern' };
  } catch {
    throw new ApiError(0, 'unreachable', 'The download was interrupted');
  }
}

export async function fetchAsset(projectId: string, assetId: string, signal: AbortSignal) {
  const response = await call(`${at(projectId)}/assets/${encodeURIComponent(assetId)}`, { signal, timeout: 120_000, cache: 'no-store' });
  try {
    return { data: await response.arrayBuffer(), type: response.headers.get('content-type') ?? '', etag: response.headers.get('etag') };
  } catch {
    signal.throwIfAborted();
    throw new ApiError(0, 'unreachable', 'The download was interrupted');
  }
}

const at = (projectId: string) => `/projects/${encodeURIComponent(projectId)}`;

export const listProjects = (filter: { status?: string; recipe_id?: string } = {}) =>
  request<{ projects: ProjectSummary[] }>('GET', `/projects?${new URLSearchParams(filter)}`).then(answer => answer.projects);
export const loadProject = (id: string) => request<Project>('GET', at(id));
export const createProject = (data: {
  recipe_id: string; revision_id?: string; name: string; status: 'planned' | 'active'; creation_key: string;
}) => request<Project>('POST', '/projects', data);
/** `library`: of the project on screen, whose version this is. */
export const updateProject = (id: string, data: { version: number; name?: string; status?: ProjectStatus }, library?: string) =>
  request<Project>('PUT', at(id), data, undefined, library);
export const renderPages = (id: string) => request<Project>('POST', `${at(id)}/render-pages`);
export const adoptEarlierProgress = (id: string) => request<Project>('POST', `${at(id)}/earlier-progress`);
export const addCounter = (id: string, key: string, label: string) =>
  request<{ counters: Counters }>('POST', `${at(id)}/counters`, { key, label });
export const removeCounter = (id: string, key: string) =>
  request<{ counters: Counters }>('DELETE', `${at(id)}/counters/${encodeURIComponent(key)}`);
export const assetUrl = (projectId: string, assetId: string) => `/api${at(projectId)}/assets/${encodeURIComponent(assetId)}`;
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
  const { source, page, page_offset, scroll_y, zoom, section, revision } = current as Project['position'];
  return { value: { source, page, page_offset, scroll_y, zoom, section }, revision };
}

// ── Reading with or without a connection ─────────────────────────────────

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

export interface ProjectSync { counters: CounterSync; notes: DraftSync<string>; place: DraftSync<ReadingPlace> }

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
        send: (change: CounterChange) => request<EventAnswer>('POST', `${at(projectId)}/counter-events`, change),
        load: () => loadProject(projectId).then(project => project.counters),
      }),
      notes: new DraftSync<string>(prefix, 'notes', {
        ...shared, delay: 800, read: readNotes, combine: (one, other) => [one, other].filter(Boolean).join('\n\n'),
        save: (base, body) => request('PUT', `${at(projectId)}/notes`, { base_revision: base, body }).then(readNotes),
      }),
      place: new DraftSync<ReadingPlace>(prefix, 'place', {
        ...shared, delay: 800, read: readPlace, combine: one => one,
        save: (base, place) => request('PUT', `${at(projectId)}/position`, { base_revision: base, ...place }).then(readPlace),
      }),
    };
    live.set(prefix, sync);
  }
  return sync;
}

const parts = (sync: ProjectSync) => [sync.counters, sync.notes, sync.place];
const everySync = () => [...live.values()].flatMap(parts);

// In the same step in which requests begin to name the other library.
deviceStore.watch(message => { if (message.topic === 'library') everySync().forEach(sync => sync.renew()); });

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
  for (const { project } of unsent ?? []) projectSync(userId, project);
  sendWaiting();
  return unsent !== null;
}

/** The signed-in person changed: nothing of the previous one may be sent or shown. */
export function closeProjects(): void {
  everySync().forEach(sync => sync.close());
  live.clear();
}

export interface UnsentWork { project: string; name: string; count: number }

/** `unknown`: this browser could not read what it has stored, so there may be more. That is never the same as nothing. */
export interface UnsentReport { items: UnsentWork[]; unknown: boolean }

/** Everything that would be lost if this device forgot it now, including what could not be stored. */
export async function unsentWork(userId: string, only?: string): Promise<UnsentReport> {
  const found = new Map<string, UnsentWork>();
  const stored = await deviceStore.unsent(userId).catch(() => null);
  for (const item of stored ?? []) {
    found.set(item.project, { project: item.project, name: item.name, count: item.changes.length + item.drafts.length });
  }
  for (const [prefix, sync] of live) {
    const project = decodeURIComponent(prefix.split(':')[2]!);
    const views = [sync.counters.view(), sync.notes.view(), sync.place.view()];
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
  try { return readLegacy(localStorage, userId); } catch { return { work: [], unreadable: [] }; }
}

/** Try to send now, and report what is still left when nothing moves any more. */
export async function deliver(userId: string, only?: string): Promise<UnsentReport> {
  const known = await resumeWaiting(userId);
  const until = Date.now() + 20_000;
  for (;;) {
    const left = await unsentWork(userId, only);
    if (!known || left.unknown) return { ...left, unknown: true };
    const views = [...live.values()].flatMap(sync => [sync.counters.view(), sync.notes.view(), sync.place.view()]);
    const stuck = views.some(view => view.problem || (view.unstored && view.storage));
    if (!left.items.length || Date.now() > until || !status.get().online || stuck) return left;
    await new Promise(resolve => { setTimeout(resolve, 250); });
  }
}

/** The person decided to give up this project's unsent changes. */
export async function discardWork(userId: string, projectId: string): Promise<void> {
  // Fails before anything else changes, so that work that is still there stays in use.
  await deviceStore.discardWork(userId, projectId);
  for (const { project, changes, drafts } of oldRecords(userId).work) {
    if (project === projectId) for (const { key } of [...changes, ...drafts]) localStorage.removeItem(key);
  }
  const prefix = projectPrefix(userId, projectId);
  const sync = live.get(prefix);
  if (sync) parts(sync).forEach(part => part.close());
  live.delete(prefix);
}

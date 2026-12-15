/** The /api/projects client, and the one live sync object per user and project. */
import { authHeaders } from '../utils/api.js';
import type {
  CounterChange, Counters, EventAnswer, Project, ProjectStatus, ProjectSummary, ReadingPlace, RevisionSummary, Versioned,
} from './types.ts';
import { CounterSync, DraftSync, projectPrefix, projectsWithWaitingCounts } from './sync.ts';

export class ApiError extends Error {
  status: number;
  code: string;
  current: unknown;

  constructor(status: number, code: string, message: string, current?: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.current = current;
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const text = body === undefined ? undefined : JSON.stringify(body);
  const response = await window.fetch(`/api${path}`, {
    method, body: text, credentials: 'include',
    headers: { ...authHeaders(), ...(text ? { 'Content-Type': 'application/json' } : {}) },
    signal: AbortSignal.timeout(path.endsWith('/render-pages') ? 180_000 : 20_000),
    keepalive: method !== 'GET' && (text?.length ?? 0) < 15_000,   // lets a save outlive a closing page
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = data?.detail;
    const known = detail && typeof detail === 'object' && !Array.isArray(detail) ? detail : {};
    throw new ApiError(response.status, known.code ?? `http_${response.status}`,
      known.message ?? (typeof detail === 'string' ? detail : response.statusText), known.current);
  }
  return data as T;
}

const at = (projectId: string) => `/projects/${encodeURIComponent(projectId)}`;

export const listProjects = (filter: { status?: string; recipe_id?: string } = {}) =>
  request<{ projects: ProjectSummary[] }>('GET', `/projects?${new URLSearchParams(filter)}`).then(answer => answer.projects);
export const loadProject = (id: string) => request<Project>('GET', at(id));
export const createProject = (data: {
  recipe_id: string; revision_id?: string; name: string; status: 'planned' | 'active'; creation_key: string;
}) => request<Project>('POST', '/projects', data);
export const updateProject = (id: string, data: { version: number; name?: string; status?: ProjectStatus }) =>
  request<Project>('PUT', at(id), data);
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

export interface ProjectSync { counters: CounterSync; notes: DraftSync<string>; place: DraftSync<ReadingPlace> }

const live = new Map<string, ProjectSync>();

/** The same object for as long as this user is signed in, so leaving a project does not interrupt its saves. */
export function projectSync(userId: string, projectId: string): ProjectSync {
  const prefix = projectPrefix(userId, projectId);
  let sync = live.get(prefix);
  if (!sync) {
    const storage = window.localStorage;
    sync = {
      counters: new CounterSync(prefix, {
        storage, newId,
        send: (change: CounterChange) => request<EventAnswer>('POST', `${at(projectId)}/counter-events`, change),
        load: () => loadProject(projectId).then(project => project.counters),
      }),
      notes: new DraftSync<string>(prefix, 'notes', {
        storage, delay: 800, read: readNotes,
        save: (base, body) => request('PUT', `${at(projectId)}/notes`, { base_revision: base, body }).then(readNotes),
      }),
      place: new DraftSync<ReadingPlace>(prefix, 'place', {
        storage, delay: 800, read: readPlace,
        save: (base, place) => request('PUT', `${at(projectId)}/position`, { base_revision: base, ...place }).then(readPlace),
      }),
    };
    live.set(prefix, sync);
  }
  return sync;
}

const everySync = () => [...live.values()].flatMap(sync => [sync.counters, sync.notes, sync.place]);

/** Send everything that is waiting, for example when the page is hidden or the network returns. */
export const sendWaiting = () => everySync().forEach(sync => sync.retry());

/** After sign-in: finish clicks that an earlier visit could not deliver. */
export function resumeWaitingCounts(userId: string): void {
  for (const projectId of projectsWithWaitingCounts(window.localStorage, userId)) {
    const { counters } = projectSync(userId, projectId);
    loadProject(projectId).then(project => counters.accept(project.counters), (error: unknown) => {
      if (error instanceof ApiError && error.status === 404) counters.discard();   // its owner deleted it
    });
  }
}

/** The signed-in person changed: nothing of the previous one may be sent or shown. */
export function closeProjects(): void {
  everySync().forEach(sync => sync.close());
  live.clear();
}

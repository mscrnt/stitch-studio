/**
 * Everything this browser keeps for a signed-in person: changes that the server
 * has not confirmed, unsaved text, and the projects kept for use offline.
 *
 * One IndexedDB database, one rule: every transaction first checks that the
 * person it works for is still the one who uses this browser. Signing out raises
 * the generation in the same transaction that deletes their data, so an answer
 * or a download that arrives later finds the door closed and can restore nothing.
 *
 * It also remembers which library the copies are from. Restoring a backup gives the library
 * another name, and version numbers mean nothing across that. So the transaction that stores
 * the new name drops the copies of the old one and takes the base from unsent text. A window
 * that has not noticed yet works with the old name: it can add work, but no copy and no base.
 */
import {
  withoutBase, type DraftRow, type LegacyProject, type ServerState, type StoreProblem, type WaitingChange, type WorkMessage, type WorkStore,
} from '../projects/sync.ts';
import { withoutVersions, type RecordChange, type RecordState, type RecordStore } from '../projects/records.ts';
import { review, type Run, type RunReason } from '../projects/timer.ts';
import type { AddedDetail, Project } from '../projects/types.ts';
import { leaving, overtaken, signOuts, type Asked } from './leaving.ts';
import {previewDatabase} from '../utils/preview.mjs';

/**
 * 3: working steps and bookmarks are records too (ADR-026). An app from before would not know them, so it may not read
 * this store any more: the upgrade closes its connection, and it then says that the app was updated in another window.
 * Nothing is moved or removed by the upgrade.
 * 4: places in an approved written pattern (ADR-031) go with the reading place, steps and bookmarks. An app from before
 * would send them without it, so it is closed out in the same way. Nothing is moved or removed by this upgrade either:
 * what it had waiting is sent once by the new app.
 */
// 5: chart places join the same durable drafts/records. Preserve every row;
// older windows close on versionchange and report outdated instead of reading
// chart anchors as file anchors. No store, key or queued operation is rewritten.
const VERSION = 5;
const STORES = ['meta', 'outbox', 'drafts', 'kept', 'assets', 'records', 'runs'] as const;
type StoreName = typeof STORES[number];
const PRIVATE: StoreName[] = ['outbox', 'drafts', 'kept', 'assets', 'records', 'runs'];
/** Where there is something that only this device knows. */
const UNSENT: StoreName[] = ['outbox', 'drafts', 'records', 'runs'];

export class StoreError extends Error {
  problem: StoreProblem;
  constructor(problem: StoreProblem, cause?: unknown) {
    super(`Browser storage: ${problem}`, { cause });
    this.problem = problem;
  }
}

/** The parts of the account that the app needs to start without the server. Never a credential. */
export interface Profile {
  id: string; username: string; theme?: string; colour_theme?: string; background?: string; language?: string; currency?: string;
  /** The name of the library that the server has now. */
  library?: string;
  preview?:{id:string;actor:string;expires_at:string};
}

export interface Session {
  user: Profile | null;
  generation: number;
  /** Where every copy in this database is from, whoever it belongs to. */
  library: string | null;
  /** The server said that this person is no longer signed in. */
  denied: boolean;
  /** This person left while the server could not be told. */
  signOutPending: boolean;
  /** Something they did has not reached the server. */
  waiting: boolean;
}

export type KeepReason = 'network' | 'full' | 'storage' | 'missing' | 'damaged' | 'signed_out' | 'shell';
export interface KeptRow {
  user: string;
  project: string;
  state: 'downloading' | 'ready' | 'failed';
  reason: KeepReason | null;
  /** Names one download, so an overtaken one cannot finish on behalf of the next. */
  attempt: string;
  done: number;
  total: number;
  bytes: number;
  assets: string[];
  detail: Project | null;
  saved_at: number;
  /** The library was restored since, so this has to be fetched again. Files that are still the same stay. */
  renew?: boolean;
  /** The person wants the progress photos here too. That says nothing about which of them are. */
  photos?: boolean;
  /** ST-160: the patterns added to the project that this copy has, each as its pinned version. Their files are in `assets`.
   * One added after the download began is not here: the copy never claims what it did not receive. */
  added?: AddedDetail[];
}
/** What the screen may claim about a kept project. "Ready" is checked against the files that are really there. */
export interface Kept extends KeptRow { missing: number }

/** In the same place as the pinned files, so whatever removes those removes these as well. */
export const photoAsset = (id: string, side: 'full' | 'small') => `photo:${id}:${side}`;

export interface Asset { asset: string; sha256: string; type: string; data: ArrayBuffer }
/** `at` is this device's clock. It only decides which project is offered first, never which version counts. */
export interface Unsent { project: string; name: string; changes: WaitingChange[]; drafts: { name: string; value: unknown }[]; records: RecordChange[]; run: Run | null; at: number }

export type StoreMessage = WorkMessage & { user: string; project: string; library?: string | null } | { topic: 'kept'; user: string; project: string }
  /** `left`: this person signed out, even if their data could not be removed yet. */
  /** `again`: the same person has signed in anew. */
  | { topic: 'session'; left?: string; again?: boolean }
  | { topic: 'library'; library: string | null };

const ask = <T>(request: IDBRequest<T>): Promise<T> => new Promise((resolve, reject) => {
  request.onsuccess = () => resolve(request.result);
  request.onerror = () => reject(request.error);
});

function problemOf(error: unknown): StoreError {
  if (error instanceof StoreError) return error;
  const name = (error as DOMException | null)?.name;
  return new StoreError(name === 'QuotaExceededError' ? 'full' : name === 'VersionError' ? 'outdated'
    : name === 'SecurityError' || name === 'ReferenceError' ? 'blocked' : 'failed', error);
}

/** Arrays sort after strings, so this covers every longer key that starts with these parts. */
const below = (...parts: string[]) => IDBKeyRange.bound(parts, [...parts, []]);

type Open = (name: StoreName) => IDBObjectStore;
type RunRow = Run & { user: string; project: string };
/** After a pause nothing is left that could be lost. */
const counts = (run: Run) => run.state !== 'paused';

async function holdsWork(open: Open, user: string): Promise<boolean> {
  for (const name of ['outbox', 'drafts', 'records'] as const) if (await ask(open(name).count(below(user)))) return true;
  return (await ask(open('runs').getAll(below(user))) as RunRow[]).some(counts);
}

/** Whoever signs in next has not started these, and after a restore nobody has. */
async function halt(open: Open, reason: RunReason, user?: string): Promise<void> {
  for (const row of await ask(user === undefined ? open('runs').getAll() : open('runs').getAll(below(user))) as RunRow[]) {
    if (row.state === 'running') await ask(open('runs').put({ ...row, ...review(row, reason) }));
  }
}

const photosOf = (user: string, project: string) => IDBKeyRange.bound([user, project, 'photo:'], [user, project, 'photo;']);

/** Photos that are no longer in the project are not kept either. */
async function prune(open: Open, { user, project, detail }: KeptRow): Promise<void> {
  if (!detail?.records) return;
  const there = new Set(detail.records.photos.map(photo => photo.id));
  for (const key of await ask(open('assets').getAllKeys(photosOf(user, project)))) {
    if (!there.has((key as string[])[2]!.split(':')[1]!)) await ask(open('assets').delete(key));
  }
}

export class DeviceStore {
  readonly window = Array.from(crypto.getRandomValues(new Uint8Array(8)), byte => byte.toString(16).padStart(2, '0')).join('');
  #name: string;
  #db: Promise<IDBDatabase> | undefined;
  /** `unrecorded`: storage failed when the server confirmed this person, so it may not know the library yet. */
  #session: { user: Profile; generation: number | null; mark: string; unrecorded?: boolean } | null = null;
  #library: string | null = null;
  #listeners = new Set<(message: StoreMessage) => void>();
  #channel: BroadcastChannel | null = null;

  constructor(name = previewDatabase??'stitch-studio') {
    this.#name = name;
    if (typeof BroadcastChannel === 'undefined') return;
    this.#channel = new BroadcastChannel(`${name}-changes`);
    this.#channel.onmessage = event => {
      const message = event.data as StoreMessage;
      if (message.topic === 'library') this.#follow(message.library); else this.#deliver(message);
    };
  }

  async discardPreview():Promise<void>{
    if(!previewDatabase||this.#name!==previewDatabase)return;
    const db=await this.#db?.catch(()=>undefined);db?.close();this.#channel?.close();this.#db=undefined;
    indexedDB.deleteDatabase(this.#name);
  }

  /** The library that this window works with. Requests name it, and an answer only counts while it stays the same. */
  get library(): string | null { return this.#library; }

  /** From here on, in one step, everything in this window works with that library. */
  #follow(library: string | null): void {
    if (library === this.#library) return;
    this.#library = library;
    this.#deliver({ topic: 'library', library });
  }

  // ── Database ─────────────────────────────────────────────────────────────

  #open(): Promise<IDBDatabase> {
    this.#db ??= new Promise<IDBDatabase>((resolve, reject) => {
      const request = indexedDB.open(this.#name, VERSION);
      let late = false;
      // Another window holds an older version open and did not let go.
      const timer = setTimeout(() => { late = true; reject(new StoreError('blocked')); }, 8_000);
      request.onupgradeneeded = () => {
        const db = request.result;
        const create = (name: StoreName, keyPath: string | string[]) => {
          if (!db.objectStoreNames.contains(name)) db.createObjectStore(name, { keyPath });
        };
        create('meta', 'key');
        create('outbox', ['user', 'project', 'id']);
        create('drafts', ['user', 'project', 'name']);
        create('kept', ['user', 'project']);
        create('assets', ['user', 'project', 'asset']);
        create('records', ['user', 'project', 'id']);
        create('runs', ['user', 'project']);
      };
      request.onerror = () => { clearTimeout(timer); reject(request.error); };
      request.onsuccess = () => {
        clearTimeout(timer);
        const db = request.result;
        if (late) { db.close(); return; }
        db.onclose = () => { this.#db = undefined; };            // removed by the browser or the person
        db.onversionchange = () => { db.close(); this.#db = undefined; };   // a newer app version needs to upgrade
        resolve(db);
      };
    }).catch((error: unknown) => { this.#db = undefined; throw problemOf(error); });
    return this.#db;
  }

  /** Resolves only after the transaction is complete, so success really means "stored". */
  async #transact<T>(mode: IDBTransactionMode, stores: StoreName[], work: (open: Open) => Promise<T>): Promise<T> {
    for (let attempt = 0; ; attempt += 1) {
      const db = await this.#open();
      let tx: IDBTransaction;
      try {
        tx = db.transaction(['meta', ...stores], mode, { durability: 'strict' });
      } catch (error) {
        this.#db = undefined;   // the connection was closed underneath us: open a new one, once
        if (attempt > 0) throw problemOf(error);
        continue;
      }
      const finished = new Promise<void>((resolve, reject) => {
        tx.oncomplete = () => resolve();
        tx.onabort = () => reject(tx.error ?? new StoreError('failed'));
      });
      finished.catch(() => undefined);   // reported below
      try {
        const result = await work(name => tx.objectStore(name));
        await finished;
        return result;
      } catch (error) {
        try { tx.abort(); } catch { /* already over */ }
        throw problemOf(tx.error ?? error);
      }
    }
  }

  /** `same`: what the caller knows about the server is from the library that this database is about. */
  async #own<T>(user: string, mode: IDBTransactionMode, stores: StoreName[], work: (open: Open, same: boolean) => Promise<T>): Promise<T> {
    const session = this.#session, library = this.#library;
    if (!session || session.user.id !== user) throw new StoreError('signed_out');
    if (session.generation !== null && leaving.of(user)) throw new StoreError('signed_out');
    // Storage failed when this person signed in. It may work by now.
    if (session.generation === null || session.unrecorded) await this.begin(session.user, { generation: session.generation, mark: session.mark });
    const { generation } = session;
    return this.#transact(mode, stores, async open => {
      const row = await ask(open('meta').get('session')) as Session | undefined;
      if (row?.user?.id !== user || row.generation !== generation) throw new StoreError('signed_out');
      return work(open, (row.library ?? null) === library);
    });
  }

  readonly watch = (listener: (message: StoreMessage) => void): (() => void) => {
    this.#listeners.add(listener);
    return () => { this.#listeners.delete(listener); };
  };

  #deliver(message: StoreMessage): void { this.#listeners.forEach(listener => listener(message)); }

  #tell(message: StoreMessage, here = false): void {
    this.#channel?.postMessage(message);
    if (here) this.#deliver(message);
  }

  // ── Who uses this browser ────────────────────────────────────────────────

  session(): Promise<Session> {
    return this.#transact('readonly', UNSENT, async open => {
      const row = await ask(open('meta').get('session')) as Partial<Session> | undefined;
      const id = row?.user?.id;
      const waiting = id !== undefined && await holdsWork(open, id);
      return {
        user: row?.user ?? null, generation: row?.generation ?? 0, library: row?.library ?? null, denied: row?.denied ?? false,
        signOutPending: row?.signOutPending ?? false, waiting,
      };
    });
  }

  /**
   * The server confirmed this person. `since` is what was known before asking the
   * server: when somebody signed out in the meantime, the answer is too old.
   * Without it, the person has just signed in.
   */
  async begin(user: Profile, since?: Asked): Promise<boolean> {
    const { id, username, theme, colour_theme, background, language, currency, library = null } = user;
    const profile: Profile = { id, username, theme, colour_theme, background, language, currency, library: library ?? undefined };
    if (since && overtaken(since)) { this.#session = null; return false; }
    if (since && this.#session?.user.id === id) this.#session.user = profile;
    else this.#session = { user: profile, generation: null, mark: since?.mark ?? signOuts.mark() };
    const mine = this.#session;
    let switched = false, restored = false;
    const left = leaving.of(id);
    const accepted = await this.#transact('readwrite', left ? PRIVATE : ['drafts', 'kept', 'records', 'runs'], async open => {
      const row = await ask(open('meta').get('session')) as Session | undefined;
      const before = row?.generation ?? 0;
      if (since && (overtaken(since) || (since.generation !== null && before !== since.generation && row?.user?.id !== id))) return false;
      // They gave this work up when they left, but it could not be removed then.
      if (left === 'discard') await this.#remove(open, id);
      switched = row?.user?.id !== id;
      const generation = switched ? before + 1 : before;
      restored = (row?.library ?? null) !== library;
      if (restored) await this.#supersede(open);
      else if (!since || switched) await halt(open, 'signed_out');
      await ask(open('meta').put({ key: 'session', user: profile, generation, library, denied: false }));
      mine.generation = generation;
      if (since) mine.mark = since.mark;
      return true;
    }).catch((error: unknown) => {
      mine.unrecorded = true;
      this.#follow(library);   // this window goes on without storage, with the library that the server has
      throw error;
    });
    if (accepted && left) leaving.done(id);
    if (accepted) {
      mine.unrecorded = false;
      this.#follow(library);
      if (restored) this.#tell({ topic: 'library', library });
    } else this.#session = null;
    if (switched) this.#tell({ topic: 'session' });
    else if (accepted && !since) this.#tell({ topic: 'session', again: true });
    return accepted;
  }

  /** The server has another library than the one these copies are from. This is about everybody who uses this browser. */
  async #supersede(open: Open): Promise<void> {
    for (const row of await ask(open('drafts').getAll()) as DraftRow<unknown>[]) await ask(open('drafts').put(withoutBase(row)));
    for (const row of await ask(open('records').getAll()) as RecordChange[]) await ask(open('records').put(withoutVersions({ changes: [row], run: null }).changes[0]));
    await halt(open, 'restored');
    for (const row of await ask(open('kept').getAll()) as KeptRow[]) {
      // Without an attempt, a download that is still running finds that it was overtaken.
      await ask(open('kept').put({ ...row, detail: null, attempt: '', ...(row.state === 'failed' ? {} : { state: 'downloading', done: 0, renew: true }) }));
    }
  }

  /** Work with what this browser remembers, without asking the server. */
  async resume(): Promise<Profile | null> {
    const { user, generation, library, denied } = await this.session();
    if (!user || denied) return null;
    this.#session = { user, generation, mark: signOuts.mark() };
    this.#follow(library);
    return user;
  }

  /** The server refused this person. Their work stays for them, but nothing opens without signing in. */
  async deny(user?: string): Promise<void> {
    await this.#transact('readwrite', ['runs'], async open => {
      const row = await ask(open('meta').get('session')) as Session | undefined;
      if (!row?.user || (user !== undefined && row.user.id !== user)) return;
      await ask(open('meta').put({ ...row, denied: true }));
      await halt(open, 'signed_out', row.user.id);
    });
  }

  async #remove(open: Open, user: string): Promise<void> {
    await Promise.all(PRIVATE.map(name => ask(open(name).delete(below(user)))));
  }

  /**
   * Sign out: remove everything of this person, nothing of anybody else, and close the door for
   * late arrivals, in one step. Unless the person chose to discard it, unsent work stops all of
   * this: then nothing is changed and the answer is false. `again`: a removal that failed before.
   */
  async purge(user: string, discard: boolean, again = false): Promise<boolean> {
    const removed = await this.#transact('readwrite', PRIVATE, async open => {
      const row = await ask(open('meta').get('session')) as Session | undefined;
      if (again && !leaving.of(user)) return null;   // settled in another window, where they may have signed in again
      if (!discard && await holdsWork(open, user)) return false;
      await this.#remove(open, user);
      if (!row || row.user?.id === user) {
        await ask(open('meta').put({ key: 'session', user: null, generation: (row?.generation ?? 0) + 1, library: row?.library ?? null, signOutPending: true }));
      }
      return true;
    });
    if (removed) { leaving.done(user); this.leave(user); }
    return removed !== false;
  }

  /** This person is gone, here and in the other windows. */
  leave(user: string): void {
    if (this.#session?.user.id === user) this.#session = null;
    this.#tell({ topic: 'session', left: user });
  }

  /** The server session has ended too. */
  async signOutFinished(): Promise<void> {
    await this.#transact('readwrite', [], async open => {
      const row = await ask(open('meta').get('session')) as Session | undefined;
      if (row?.signOutPending) await ask(open('meta').put({ ...row, signOutPending: false }));
    });
  }

  // ── Work that the server has not confirmed ───────────────────────────────

  work(user: string, project: string): WorkStore & RecordStore {
    const own = <T>(mode: IDBTransactionMode, stores: StoreName[], work: (open: Open, same: boolean) => Promise<T>) => this.#own(user, mode, stores, work);

    /** A kept project follows what the server confirms, and never goes back to an older version. */
    const follow = async (open: Open, same: boolean, server?: ServerState, link?: string) => {
      if (!server || !same) return;
      const row = await ask(open('kept').get([user, project])) as KeptRow | undefined;
      if (!row?.detail || !(link ? freshenAdded(row, link, server) : freshen(row.detail, server))) return;
      await ask(open('kept').put(row));
      if (server.records) await prune(open, row);
    };
    const strip = ({ user: _user, project: _project, at: _at, ...row }: Record<string, unknown>) => row;

    const recorded = async (open: Open): Promise<RecordState> => {
      const changes = (await ask(open('records').getAll(below(user, project))) as Record<string, unknown>[]).map(strip) as unknown as RecordChange[];
      const run = await ask(open('runs').get([user, project])) as Record<string, unknown> | undefined;
      return { changes: changes.sort((a, b) => a.order - b.order), run: run ? strip(run) as unknown as Run : null };
    };

    return {
      window: this.window,
      records: () => own('readonly', ['records', 'runs'], async (open, same) => (same ? await recorded(open) : withoutVersions(await recorded(open)))),

      editRecords: async (edit, confirmed, quiet = false) => {
        const library = this.#library, server = confirmed && { records: confirmed };
        const result = await own('readwrite', ['records', 'runs', 'kept', 'assets'], async (open, same) => {
          const before = await recorded(open), edited = edit(before), next = edited && !same ? withoutVersions(edited) : edited;
          if (next) {
            const known = new Map(before.changes.map(row => [row.id, JSON.stringify(row)]));
            for (const row of next.changes) {
              if (known.get(row.id) !== JSON.stringify(row)) await ask(open('records').put({ ...row, at: Date.now(), user, project }));
              known.delete(row.id);
            }
            for (const id of known.keys()) await ask(open('records').delete([user, project, id]));
            if (!next.run) await ask(open('runs').delete([user, project]));
            else if (next.run !== before.run) await ask(open('runs').put({ ...next.run, user, project }));
          }
          await follow(open, same, server);
          return next ?? before;
        });
        if (!quiet) this.#tell({ topic: 'records', server, user, project, library });
        return result;
      },

      changes: () => own('readonly', ['outbox'], async open =>
        (await ask(open('outbox').getAll(below(user, project))) as Record<string, unknown>[]).map(strip) as unknown as WaitingChange[]),

      addChanges: async changes => {
        const places = await own('readwrite', ['outbox'], async open => {
          const rows = await ask(open('outbox').getAll(below(user, project))) as WaitingChange[];
          const known = new Map(rows.map(row => [row.id, row.order]));
          let last = Math.max(0, ...known.values());
          const found: number[] = [];
          for (const change of changes) {
            if (!known.has(change.id)) {
              last += 1;
              known.set(change.id, last);
              await ask(open('outbox').put({ ...change, order: last, at: Date.now(), user, project }));
            }
            found.push(known.get(change.id)!);
          }
          return found;
        });
        this.#tell({ topic: 'changes', user, project });
        return places;
      },

      editChange: async (id, edit, server) => {
        const library = this.#library;
        const result = await own('readwrite', ['outbox', 'kept'], async (open, same) => {
          const row = await ask(open('outbox').get([user, project, id])) as WaitingChange | undefined;
          const next = row ? edit(row) : null;
          if (row && next === null) await ask(open('outbox').delete([user, project, id]));
          else if (row && next) await ask(open('outbox').put({ ...next, user, project }));
          await follow(open, same, server);
          return next ?? null;
        });
        this.#tell({ topic: 'changes', server, user, project, library });
        return result;
      },

      draft: name => own('readonly', ['drafts'], async (open, same) => {
        const row = await ask(open('drafts').get([user, project, name])) as Record<string, unknown> | undefined;
        const draft = row ? strip(row) as unknown as DraftRow<never> : null;
        return draft && !same ? withoutBase(draft) : draft;
      }),

      editDraft: async (name, edit, server) => {
        const library = this.#library;
        const result = await own('readwrite', ['drafts', 'kept'], async (open, same) => {
          const row = await ask(open('drafts').get([user, project, name])) as DraftRow<never> | undefined;
          const edited = edit(row ? strip(row as unknown as Record<string, unknown>) as unknown as DraftRow<never> : null);
          const next = edited && !same ? withoutBase(edited) : edited;
          if (next === null && row) await ask(open('drafts').delete([user, project, name]));
          else if (next) await ask(open('drafts').put({ ...next, at: Date.now(), name, user, project }));
          await follow(open, same, server, name.startsWith('place:') ? name.slice('place:'.length) : undefined);
          return next === undefined ? row ?? null : next;
        });
        this.#tell({ topic: name, server, user, project, library });
        return result;
      },

      watch: listener => this.watch(message => {
        if (!('project' in message) || message.topic === 'kept' || message.user !== user || message.project !== project) return;
        listener(message.server && message.library !== this.#library ? { topic: message.topic } : message);
      }),
    };
  }

  /** Every project of this person with something the server has not confirmed. */
  unsent(user: string): Promise<Unsent[]> {
    return this.#own(user, 'readonly', [...UNSENT, 'kept'], async open => {
      const found = new Map<string, Unsent>();
      const entry = (project: string, at = 0) => {
        if (!found.has(project)) found.set(project, { project, name: '', changes: [], drafts: [], records: [], run: null, at: 0 });
        const item = found.get(project)!;
        item.at = Math.max(item.at, at);
        return item;
      };
      type Row = { project: string; at?: number };
      const changes = await ask(open('outbox').getAll(below(user))) as (Row & WaitingChange)[];
      for (const row of changes.sort((a, b) => a.order - b.order)) entry(row.project, row.at).changes.push(row);
      for (const row of await ask(open('drafts').getAll(below(user))) as (Row & { name: string; value: unknown })[]) {
        entry(row.project, row.at).drafts.push({ name: row.name, value: row.value });
      }
      const records = await ask(open('records').getAll(below(user))) as (Row & RecordChange)[];
      for (const row of records.sort((a, b) => a.order - b.order)) entry(row.project, row.at).records.push(row);
      for (const row of await ask(open('runs').getAll(below(user))) as RunRow[]) if (counts(row)) entry(row.project, row.seen).run = row;
      for (const item of found.values()) {
        item.name = (await ask(open('kept').get([user, item.project])) as KeptRow | undefined)?.detail?.name ?? item.run?.label ?? '';
      }
      return [...found.values()];
    });
  }

  /** Every timer of this person in this browser, also paused ones. */
  runs(user: string): Promise<(Run & { project: string })[]> {
    return this.#own(user, 'readonly', ['runs'], async open => await ask(open('runs').getAll(below(user))) as RunRow[]);
  }

  /** The person decided to give up the unsent work of one project. */
  async discardWork(user: string, project: string): Promise<void> {
    await this.#own(user, 'readwrite', UNSENT, async open => {
      for (const name of ['outbox', 'drafts', 'records'] as const) await ask(open(name).delete(below(user, project)));
      await ask(open('runs').delete([user, project]));
    });
    for (const topic of ['changes', 'notes', 'place', 'records'] as const) this.#tell({ topic, user, project });
  }

  /**
   * Take over work that an earlier app version kept in localStorage, and return
   * the old records that are now stored here. Running it twice adds nothing:
   * events keep their ids, and equal text is recognised.
   */
  async takeOver(user: string, work: LegacyProject[]): Promise<string[]> {
    const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
    const taken = await this.#own(user, 'readwrite', ['outbox', 'drafts'], async open => {
      const keys: string[] = [];
      for (const { project, changes, drafts } of work) {
        const rows = await ask(open('outbox').getAll(below(user, project))) as WaitingChange[];
        let order = Math.max(0, ...rows.map(row => row.order));
        for (const { key, change } of [...changes].sort((a, b) => a.change.order - b.change.order)) {
          keys.push(key);
          if (rows.some(row => row.id === change.id)) continue;
          order += 1;
          await ask(open('outbox').put({ ...change, order, user, project }));
        }
        for (const { key, name, value } of drafts) {
          const row = await ask(open('drafts').get([user, project, name])) as DraftRow<unknown> | undefined;
          if (row?.theirs && !same(row.theirs.value, value) && !same(row.value, value)) continue;   // after the open question
          keys.push(key);
          if (row && (same(row.value, value) || row.theirs)) continue;
          const draft: DraftRow<unknown> = row
            ? { ...row, theirs: { value, revision: null } }   // newer unsaved text is already here: keep both and ask
            // Nobody wrote down of which library its version was, so there is no base.
            : { value, base: null, token: `${this.window}-${order}`, window: this.window, sent: [], theirs: null, rejected: null };
          await ask(open('drafts').put({ ...draft, name, user, project }));
        }
      }
      return keys;
    });
    for (const { project } of work) for (const topic of ['changes', 'notes', 'place'] as const) this.#tell({ topic, user, project });
    return taken;
  }

  // ── Projects kept for use offline ────────────────────────────────────────

  async #inspect(open: Open, row: KeptRow): Promise<Kept> {
    const present = new Set((await ask(open('assets').getAllKeys(below(row.user, row.project)))).map(key => (key as string[])[2]));
    // A copy made before written patterns were kept (ADR-031) did not list them: what the project needs now counts too.
    const native = row.detail?.revision?.native;
    const charts = row.detail?.revision?.charts ?? [];
    const chartFiles = charts.flatMap(chart => [chart.file.id, chart.preview.id, chart.source?.id ?? `chart-source-${chart.sha256}`]);
    const wanted = new Set([...row.assets, ...(native ? [native.file.id, native.source.file?.id ?? ''] : []), ...chartFiles].filter(Boolean));
    return { ...row, missing: [...wanted].filter(id => !present.has(id)).length };
  }

  kept(user: string, project: string): Promise<Kept | null> {
    return this.#own(user, 'readonly', ['kept', 'assets'], async open => {
      const row = await ask(open('kept').get([user, project])) as KeptRow | undefined;
      return row ? this.#inspect(open, row) : null;
    });
  }

  allKept(user: string): Promise<Kept[]> {
    return this.#own(user, 'readonly', ['kept', 'assets'], async open =>
      Promise.all((await ask(open('kept').getAll(below(user))) as KeptRow[]).map(row => this.#inspect(open, row))));
  }

  /** Changes the record of a download, unless another one has taken over or it was removed. */
  async keep(user: string, project: string, attempt: string, change: Partial<KeptRow>, start = false): Promise<boolean> {
    const done = await this.#own(user, 'readwrite', ['kept', 'assets'], async (open, same) => {
      const row = await ask(open('kept').get([user, project])) as KeptRow | undefined;
      if (!same || (!start && row?.attempt !== attempt)) return false;
      const base: KeptRow = row ?? {
        user, project, state: 'downloading', reason: null, attempt, done: 0, total: 0, bytes: 0, assets: [], detail: null, saved_at: 0,
      };
      const next = { ...base, ...change, attempt };
      if (next.detail && row?.detail) next.detail = newest(next.detail, row.detail);
      if (next.state === 'ready' && (!next.detail || (await this.#inspect(open, next)).missing > 0)) return false;
      await ask(open('kept').put(next));
      await prune(open, next);
      return true;
    });
    this.#tell({ topic: 'kept', user, project }, true);
    return done;
  }

  async putAsset(user: string, project: string, attempt: string, asset: Asset): Promise<boolean> {
    return this.#own(user, 'readwrite', ['kept', 'assets'], async open => {
      const row = await ask(open('kept').get([user, project])) as KeptRow | undefined;
      if (row?.attempt !== attempt) return false;
      await ask(open('assets').put({ ...asset, user, project }));
      return true;
    });
  }

  /** Whether the photos of a kept project are wanted here. Without, they go at once. */
  async wantPhotos(user: string, project: string, photos: boolean): Promise<void> {
    await this.#own(user, 'readwrite', ['kept', 'assets'], async open => {
      const row = await ask(open('kept').get([user, project])) as KeptRow | undefined;
      if (row) await ask(open('kept').put({ ...row, photos }));
      if (!photos) await ask(open('assets').delete(photosOf(user, project)));
    });
    this.#tell({ topic: 'kept', user, project }, true);
  }

  /** False when it is not wanted any more, or no longer in the project. */
  async putPhoto(user: string, project: string, id: string, asset: Asset): Promise<boolean> {
    const done = await this.#own(user, 'readwrite', ['kept', 'assets'], async (open, same) => {
      const row = await ask(open('kept').get([user, project])) as KeptRow | undefined;
      if (!same || !row?.photos || !row.detail?.records?.photos.some(photo => photo.id === id)) return false;
      await ask(open('assets').put({ ...asset, user, project }));
      return true;
    });
    if (done) this.#tell({ topic: 'kept', user, project }, true);
    return done;
  }

  /** Only what had the right fingerprint is stored, and a photo never changes, so being there is enough. */
  async photoAssets(user: string, project: string): Promise<Set<string>> {
    return this.#own(user, 'readonly', ['assets'], async open =>
      new Set((await ask(open('assets').getAllKeys(photosOf(user, project)))).map(key => (key as string[])[2]!)));
  }

  asset(user: string, project: string, asset: string): Promise<Asset | null> {
    return this.#own(user, 'readonly', ['assets'], async open => await ask(open('assets').get([user, project, asset])) as Asset | undefined ?? null);
  }

  assetHashes(user: string, project: string): Promise<Map<string, string>> {
    return this.#own(user, 'readonly', ['assets'], async open => {
      const found = new Map<string, string>();
      await new Promise<void>((resolve, reject) => {
        const request = open('assets').openCursor(below(user, project));
        request.onerror = () => reject(request.error);
        request.onsuccess = () => {
          const cursor = request.result;
          if (!cursor) { resolve(); return; }
          const { asset, sha256 } = cursor.value as Asset;
          found.set(asset, sha256);
          cursor.continue();
        };
      });
      return found;
    });
  }

  /** Remove downloaded files. Unsent changes are separate records and are never touched here. */
  async dropKept(user: string, project: string, attempt?: string, keepRecord?: Partial<KeptRow>): Promise<void> {
    await this.#own(user, 'readwrite', ['kept', 'assets'], async open => {
      const row = await ask(open('kept').get([user, project])) as KeptRow | undefined;
      if (attempt !== undefined && row?.attempt !== attempt) return;
      await ask(open('assets').delete(below(user, project)));
      if (keepRecord && row) await ask(open('kept').put({ ...row, ...keepRecord }));
      else await ask(open('kept').delete([user, project]));
    });
    this.#tell({ topic: 'kept', user, project }, true);
  }

  /** The server sent this project: a kept copy follows it. */
  async refresh(user: string, detail: Project): Promise<void> {
    const photos = await this.#own(user, 'readwrite', ['kept', 'assets'], async (open, same) => {
      const row = await ask(open('kept').get([user, detail.id])) as KeptRow | undefined;
      if (!same || !row?.detail) return false;
      const next = { ...row, detail: newest(detail, row.detail) };
      await ask(open('kept').put(next));
      await prune(open, next);
      return row.photos && next.detail.records?.revision !== row.detail.records?.revision;
    });
    if (photos) this.#tell({ topic: 'kept', user, project: detail.id }, true);   // some may not be kept yet
  }
}

/** Puts confirmed values into a kept project. Returns false when it already had newer ones. */
function freshen(detail: Project, server: ServerState): boolean {
  if (server.counters && server.counters.revision >= detail.counters.revision) { detail.counters = server.counters; return true; }
  if (server.notes && server.notes.revision >= detail.notes.revision) {
    detail.notes = { body: server.notes.value, revision: server.notes.revision };
    return true;
  }
  if (server.place && server.place.revision >= detail.position.revision) {
    detail.position = { ...server.place.value, revision: server.place.revision };
    detail.section = server.place.value.section;
    detail.page = server.place.value.page;
    return true;
  }
  if (server.records && server.records.revision >= (detail.records?.revision ?? 0)) { detail.records = server.records; return true; }
  return false;
}

/** ST-160: the place in a kept pattern added to the project follows its own link, never the project's place. */
function freshenAdded(row: KeptRow, link: string, server: ServerState): boolean {
  const place = (server as Record<string, ServerState['place']>)[`place:${link}`];
  const one = row.added?.find(item => item.pattern.id === link);
  if (!place || !one || place.revision < one.position.revision) return false;
  one.position = { ...place.value, revision: place.revision };
  return true;
}

/** Answers can overtake each other, so each part is taken from whichever version is newer. */
function newest(next: Project, known: Project): Project {
  const base = next.version >= known.version ? next : known;
  const position = next.position.revision >= known.position.revision ? next.position : known.position;
  return {
    ...base, position, section: position.section, page: position.page,
    counters: next.counters.revision >= known.counters.revision ? next.counters : known.counters,
    notes: next.notes.revision >= known.notes.revision ? next.notes : known.notes,
    records: next.records && next.records.revision >= (known.records?.revision ?? 0) ? next.records : known.records,
  };
}

export const deviceStore = new DeviceStore();

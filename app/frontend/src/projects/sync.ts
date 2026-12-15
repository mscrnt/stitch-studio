/**
 * Keeps one project's counters, notes and place in step with the server.
 *
 * A counter click becomes an event with its own id before anything is sent.
 * Events go out one at a time and stay in browser storage until the server
 * answers, so a lost answer, a reload or a closed tab can neither lose a click
 * nor count it twice. Nothing here depends on React or on the device clock.
 */
import type {
  CounterChange, CounterKind, Counters, EventAnswer, Versioned,
} from './types.ts';

export interface SyncStorage {
  readonly length: number;
  key(index: number): string | null;
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

/** What went wrong, in the terms the screen needs. */
export type SaveProblem = 'retrying' | 'signed_out' | 'not_found';

interface Failure { status?: number; code?: string; current?: unknown }

const ROOT = 'stitch_project_v1';
const RETRY_DELAYS = [2_000, 5_000, 15_000, 30_000];

const failure = (error: unknown): Failure => (error && typeof error === 'object' ? error as Failure : {});

function problemOf({ status }: Failure): SaveProblem {
  if (status === 401 || status === 403) return 'signed_out';
  return status === 404 ? 'not_found' : 'retrying';
}

/** The server understood the request and will never accept it; sending it again is pointless. */
const isFinal = ({ status }: Failure) => status === 400 || status === 409 || status === 422;

function storageKeys(storage: SyncStorage, prefix: string): string[] {
  const keys: string[] = [];
  try {
    for (let index = 0; index < storage.length; index += 1) {
      const key = storage.key(index);
      if (key?.startsWith(prefix)) keys.push(key);
    }
  } catch { /* storage is blocked: work continues in memory */ }
  return keys;
}

function store(storage: SyncStorage, key: string, value: unknown): void {
  try {
    if (value === undefined) storage.removeItem(key);
    else storage.setItem(key, JSON.stringify(value));
  } catch { /* full or blocked: work continues in memory */ }
}

function restore<T>(storage: SyncStorage, key: string): T | undefined {
  try {
    const text = storage.getItem(key);
    return text ? JSON.parse(text) as T : undefined;
  } catch {
    return undefined;
  }
}

/** Shared by counters and drafts: one listener set, one retry timer, one stop switch. */
abstract class Sync<View> {
  protected problem: SaveProblem | null = null;
  protected busy = false;
  protected closed = false;
  #view: View | undefined;
  #listeners = new Set<() => void>();
  #timer: ReturnType<typeof setTimeout> | undefined;
  #attempts = 0;

  protected abstract render(): View;
  protected abstract pump(): Promise<void>;

  readonly subscribe = (listener: () => void): (() => void) => {
    this.#listeners.add(listener);
    return () => { this.#listeners.delete(listener); };
  };

  readonly view = (): View => (this.#view ??= this.render());

  protected changed(): void {
    this.#view = undefined;
    this.#listeners.forEach(listener => listener());
  }

  protected succeeded(): void {
    this.problem = null;
    this.#attempts = 0;
  }

  protected failed(problem: SaveProblem): void {
    this.problem = problem;
    if (problem !== 'retrying') return;
    this.wake(RETRY_DELAYS[Math.min(this.#attempts, RETRY_DELAYS.length - 1)]!);
    this.#attempts += 1;
  }

  protected wake(delay: number): void {
    clearTimeout(this.#timer);
    this.#timer = setTimeout(() => void this.pump(), delay);
  }

  /** Send whatever is waiting now instead of at the next planned moment. */
  readonly retry = (): void => {
    clearTimeout(this.#timer);
    void this.pump();
  };

  /** Another person is signing in: stop, and leave waiting work in storage for its owner. */
  close(): void {
    this.closed = true;
    clearTimeout(this.#timer);
  }
}

// ── Counters ───────────────────────────────────────────────────────────────

interface WaitingChange { id: string; kind: CounterKind; counter: string; delta?: number; target?: string; order: number }

export interface CounterView {
  counters: Counters | null;
  /** Server value plus every click that has not been confirmed yet. */
  values: Record<string, number>;
  canUndo: Record<string, boolean>;
  canRedo: Record<string, boolean>;
  waiting: number;
  problem: SaveProblem | null;
  rejected: string | null;
}

export interface CounterPorts {
  storage: SyncStorage;
  send(change: CounterChange): Promise<EventAnswer>;
  load(): Promise<Counters>;
  newId(): string;
}

export class CounterSync extends Sync<CounterView> {
  #counters: Counters | null = null;
  #waiting: WaitingChange[];
  #rejected: string | null = null;
  #prefix: string;
  #ports: CounterPorts;

  constructor(prefix: string, ports: CounterPorts) {
    super();
    this.#prefix = `${prefix}:count:`;
    this.#ports = ports;
    this.#waiting = storageKeys(ports.storage, this.#prefix)
      .map(key => restore<WaitingChange>(ports.storage, key))
      .filter((change): change is WaitingChange => Boolean(change?.id && change.kind && change.counter))
      .sort((a, b) => a.order - b.order);
  }

  protected render(): CounterView {
    const values: Record<string, number> = {};
    const canUndo: Record<string, boolean> = {};
    const canRedo: Record<string, boolean> = {};
    for (const item of this.#counters?.items ?? []) {
      const waiting = this.#waiting.filter(change => change.counter === item.key);
      const counted = waiting.some(change => change.kind === 'delta');
      values[item.key] = waiting.reduce((sum, change) => sum + (change.kind === 'delta' ? change.delta ?? 0 : 0), item.value);
      canUndo[item.key] = counted || item.undo !== null;
      canRedo[item.key] = !counted && (item.redo !== null || waiting.some(change => change.kind === 'undo'));
    }
    return {
      counters: this.#counters, values, canUndo, canRedo,
      waiting: this.#waiting.length, problem: this.problem, rejected: this.#rejected,
    };
  }

  /** Take the server's counters unless a newer answer has already arrived. */
  accept(counters: Counters): void {
    if (this.#counters && counters.revision < this.#counters.revision) return;
    this.#counters = counters;
    this.changed();
    if (this.#waiting.length) this.retry();
  }

  readonly count = (counter: string, delta: number): void => {
    const next = (this.view().values[counter] ?? 0) + delta;
    if (next >= 0 && next <= 999_999) this.#add({ kind: 'delta', counter, delta });
  };

  // The change to reverse is looked up when its turn comes, after earlier clicks have their answers.
  readonly undo = (counter: string): void => this.#add({ kind: 'undo', counter });
  readonly redo = (counter: string): void => this.#add({ kind: 'redo', counter });

  readonly dismiss = (): void => { this.#rejected = null; this.changed(); };

  #add(change: Omit<WaitingChange, 'id' | 'order'>): void {
    const last = this.#waiting[this.#waiting.length - 1];
    const waiting = { ...change, id: this.#ports.newId(), order: (last?.order ?? 0) + 1 };
    this.#waiting.push(waiting);
    this.#keep(waiting);
    this.#rejected = null;
    this.changed();
    // While a retry is already planned, more clicks join the queue without hammering the server.
    if (!this.problem) void this.pump();
  }

  #keep(change: WaitingChange): void { store(this.#ports.storage, this.#prefix + change.id, change); }

  #drop(change: WaitingChange): void {
    this.#waiting = this.#waiting.filter(item => item.id !== change.id);
    store(this.#ports.storage, this.#prefix + change.id, undefined);
  }

  protected async pump(): Promise<void> {
    if (this.busy || this.closed) return;
    this.busy = true;
    while (this.#waiting.length && !this.closed) {
      const change = this.#waiting[0]!;
      try {
        if (change.kind !== 'delta' && !change.target) {
          if (!this.#counters) this.#counters = await this.#ports.load();
          const target = this.#counters.items.find(item => item.key === change.counter)?.[change.kind];
          if (!target) { this.#drop(change); this.changed(); continue; }   // nothing left to reverse
          change.target = target;
          this.#keep(change);   // from here on a retry means exactly the same request
        }
        const answer = await this.#ports.send(change.kind === 'delta'
          ? { event_id: change.id, kind: 'delta', counter: change.counter, delta: change.delta ?? 0 }
          : { event_id: change.id, kind: change.kind, target_event_id: change.target! });
        this.#settle(change, answer.counters);
        this.succeeded();
      } catch (error) {
        if (this.closed) break;
        const reason = failure(error);
        if (!isFinal(reason)) { this.failed(problemOf(reason)); break; }
        this.succeeded();   // refused, but the server was reached
        this.#rejected = reason.code ?? 'rejected';
        this.#settle(change, reason.current as Counters | undefined);
      }
      this.changed();
    }
    this.busy = false;
    if (!this.closed) this.changed();
  }

  #settle(change: WaitingChange, counters?: Counters): void {
    this.#drop(change);
    if (counters && counters.revision >= (this.#counters?.revision ?? 0)) this.#counters = counters;
  }

  /** Drop stored clicks of a project that its signed-in owner has deleted. */
  discard(): void {
    this.#waiting.slice().forEach(change => this.#drop(change));
    this.changed();
  }
}

// ── Notes and reading place ────────────────────────────────────────────────

export interface DraftView<T> {
  value: T | undefined;
  state: 'saved' | 'saving' | 'conflict';
  /** The other version, while a choice is needed. */
  theirs: T | undefined;
  problem: SaveProblem | null;
  rejected: string | null;
}

export interface DraftPorts<T> {
  storage: SyncStorage;
  save(base: number, value: T): Promise<Versioned<T>>;
  /** Turns the `current` part of a conflict answer into a version. */
  read(current: unknown): Versioned<T>;
  delay: number;
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

export class DraftSync<T> extends Sync<DraftView<T>> {
  #saved: { value: T | undefined; revision: number } | null = null;
  #draft: { value: T } | null = null;
  #theirs: Versioned<T> | null = null;
  #rejected: string | null = null;
  #key: string;
  #ports: DraftPorts<T>;

  constructor(prefix: string, name: string, ports: DraftPorts<T>) {
    super();
    this.#key = `${prefix}:draft:${name}`;
    this.#ports = ports;
    const kept = restore<{ base: number; value: T }>(ports.storage, this.#key);
    if (kept && Number.isInteger(kept.base)) {
      this.#saved = { value: undefined, revision: kept.base };
      this.#draft = { value: kept.value };
    }
  }

  protected render(): DraftView<T> {
    return {
      value: this.#draft ? this.#draft.value : this.#saved?.value,
      state: this.#theirs ? 'conflict' : this.#draft ? 'saving' : 'saved',
      theirs: this.#theirs?.value, problem: this.problem, rejected: this.#rejected,
    };
  }

  /** Compare with what the server has now. Unsaved work on an older base becomes a question, not a loss. */
  accept(current: Versioned<T>): void {
    const known = this.#saved;
    const restored = known !== null && known.value === undefined;
    if (this.busy || (known && !restored && current.revision < known.revision)) return;
    if (this.#draft && same(this.#draft.value, current.value)) { this.#setDraft(null); this.#rejected = null; }
    if (this.#draft && known && current.revision !== known.revision) this.#theirs = current;
    else this.#saved = current;
    this.changed();
    if (this.#draft && !this.#theirs) this.retry();
  }

  readonly edit = (value: T): void => {
    if (same(value, this.view().value)) return;
    this.#rejected = null;
    this.#setDraft(value);
    this.changed();
    if (!this.problem) this.wake(this.#ports.delay);
  };

  /** Finish a conflict with the text the person chose, saved on top of the newer version. */
  readonly resolve = (value: T): void => {
    if (!this.#theirs) return;
    this.#saved = this.#theirs;
    this.#theirs = null;
    this.#rejected = null;
    this.#setDraft(same(value, this.#saved.value) ? null : value);
    this.changed();
    this.retry();
  };

  #setDraft(value: T | null): void {
    this.#draft = value === null ? null : { value };
    store(this.#ports.storage, this.#key, value === null ? undefined : { base: this.#saved?.revision ?? 0, value });
  }

  protected async pump(): Promise<void> {
    if (this.busy || this.closed) return;
    this.busy = true;
    while (this.#draft && this.#saved && !this.#theirs && !this.closed) {
      const { value } = this.#draft;
      this.#rejected = null;   // this attempt decides again
      try {
        this.#saved = await this.#ports.save(this.#saved.revision, value);
        // Typing continued while this was on its way: keep that text, now based on the new version.
        if (this.closed) break;
        this.#setDraft(same(this.#draft.value, value) ? null : this.#draft.value);
        this.succeeded();
      } catch (error) {
        if (this.closed) break;
        const reason = failure(error);
        if (isFinal(reason)) this.succeeded();   // refused, but the server was reached
        if (reason.code === 'stale' && reason.current) {
          const current = this.#ports.read(reason.current);
          if (same(current.value, this.#draft.value)) { this.#saved = current; this.#setDraft(null); }
          else this.#theirs = current;
        } else {
          // A refused text stays on screen and in storage until it is edited.
          if (isFinal(reason)) this.#rejected = reason.code ?? 'rejected';
          else this.failed(problemOf(reason));
          break;
        }
      }
      this.changed();
    }
    this.busy = false;
    if (!this.closed) this.changed();
  }
}

// ── One honest answer for the whole project ────────────────────────────────

export type SaveStatus =
  | { kind: 'attention'; about: 'notes' | 'place' | 'counters' }
  | { kind: 'problem'; problem: SaveProblem }
  | { kind: 'saving' }
  | { kind: 'saved' };

/** What only the person can solve comes first; "saved" needs all three to be saved. */
export function saveStatus(counters: CounterView, notes: DraftView<unknown>, place: DraftView<unknown>): SaveStatus {
  if (notes.rejected || notes.state === 'conflict') return { kind: 'attention', about: 'notes' };
  if (place.rejected || place.state === 'conflict') return { kind: 'attention', about: 'place' };
  if (counters.rejected) return { kind: 'attention', about: 'counters' };
  const problem = counters.problem ?? notes.problem ?? place.problem;
  if (problem) return { kind: 'problem', problem };
  return { kind: counters.waiting > 0 || notes.state === 'saving' || place.state === 'saving' ? 'saving' : 'saved' };
}

// ── Storage shared by all projects ─────────────────────────────────────────

export const projectPrefix = (userId: string, projectId: string) =>
  `${ROOT}:${encodeURIComponent(userId)}:${encodeURIComponent(projectId)}`;

/** Projects of this user with clicks that never got an answer. */
export function projectsWithWaitingCounts(storage: SyncStorage, userId: string): string[] {
  const prefix = `${ROOT}:${encodeURIComponent(userId)}:`;
  const ids = storageKeys(storage, prefix).map(key => key.slice(prefix.length).split(':'))
    .filter(parts => parts[1] === 'count').map(parts => decodeURIComponent(parts[0]!));
  return [...new Set(ids)];
}

/**
 * On sign-out, remove text that another person using this browser could read.
 * Waiting counter clicks hold no text and stay until their owner returns.
 */
export function forgetDrafts(storage: SyncStorage): void {
  for (const key of storageKeys(storage, `${ROOT}:`)) {
    if (key.split(':')[3] === 'draft') store(storage, key, undefined);
  }
}

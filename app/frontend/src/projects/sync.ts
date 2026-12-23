/**
 * Keeps one project's counters, notes and place in step with the server.
 *
 * A change is first stored in this browser, under its own id, and only then sent.
 * It stays stored until the server answers, so a lost answer, a reload, a closed
 * window or days without a connection can neither lose a click nor count it twice.
 * Several windows share the same stored queue. Nothing here depends on React, on
 * IndexedDB itself (see offline/store.ts) or on the device clock.
 */
import type { Counter, CounterChange, CounterKind, Counters, EventAnswer, PastChange, ReadingPlace, Records, Versioned } from './types.ts';

/** What went wrong with sending, in the terms the screen needs. */
export type SaveProblem = 'retrying' | 'signed_out' | 'not_found';
/** What went wrong with storing in this browser. */
export type StoreProblem = 'blocked' | 'full' | 'failed' | 'outdated' | 'signed_out';

export interface WaitingChange {
  id: string; kind: CounterKind; counter: string; delta?: number; target?: string; order: number;
  /** The server will not accept it as it is. Kept until the person decides. */
  refused?: string;
}

export interface DraftRow<T> {
  value: T;
  /** The server version this text was written on. Unknown after the library was restored from a backup. */
  base: number | null;
  token: string;
  window: string;
  /** Earlier states of this draft that were sent without an answer: finding one on the server is no conflict. */
  sent: T[];
  /** Another version that needs a decision. Without a revision it was written in another window. */
  theirs: { value: T; revision: number | null } | null;
  rejected: string | null;
}

/**
 * The library was restored, so its versions are counted from another point and an old number says nothing any more.
 * The text stays, and the server has to be asked whether it fits: without a base it never overwrites anything.
 */
export const withoutBase = <T>(row: DraftRow<T>): DraftRow<T> => ({ ...row, base: null, theirs: row.theirs && { ...row.theirs, revision: null } });

export interface ServerState { counters?: Counters; notes?: Versioned<string>; place?: Versioned<ReadingPlace>; records?: Records }
/** `place:<link>`: the place in a pattern added to the project (ST-160), by link, so a new link never gets an old one's. */
export type DraftName = 'notes' | 'place' | `place:${string}`;
export interface WorkMessage { topic: 'changes' | 'records' | DraftName; server?: ServerState }

/** Durable storage for one project. Every promise resolves only once the change is really stored. */
export interface WorkStore {
  readonly window: string;
  changes(): Promise<WaitingChange[]>;
  /** Stores all of them or none, in this order, and returns their places in the queue. Known ids are not added again. */
  addChanges(changes: WaitingChange[]): Promise<number[]>;
  editChange(id: string, edit: (row: WaitingChange) => WaitingChange | null, server?: ServerState): Promise<WaitingChange | null>;
  draft<T>(name: DraftName): Promise<DraftRow<T> | null>;
  /** `null` removes the draft, `undefined` leaves it as it is. Returns what is stored afterwards. */
  editDraft<T>(name: DraftName, edit: (row: DraftRow<T> | null) => DraftRow<T> | null | undefined, server?: ServerState): Promise<DraftRow<T> | null>;
  watch(listener: (message: WorkMessage) => void): () => void;
}

export interface SharedPorts {
  store: Pick<WorkStore, 'watch'>;
  newId(): string;
  /** Runs the work unless another window is already doing it; then returns false. */
  exclusive(name: string, work: () => Promise<void>): Promise<boolean>;
}

interface Failure { status?: number; code?: string; current?: unknown }

const RETRY_DELAYS = [2_000, 5_000, 15_000, 30_000];
/** After this many failures in a row, wait for a reason to try again: a connection, the person, or a new visit. */
const MAX_ATTEMPTS = 8;
const OTHER_WINDOW_DELAY = 3_000;
/** Storage failed: how long until it is tried again. This costs the server nothing. */
export const STORAGE_DELAY = 5_000;
const MAX_SENT = 8;

export const failure = (error: unknown): Failure => (error && typeof error === 'object' ? error as Failure : {});

export function problemOf({ status }: Failure): SaveProblem {
  if (status === 401 || status === 403) return 'signed_out';
  return status === 404 ? 'not_found' : 'retrying';
}

/** The server understood the request and will never accept it; sending it again is pointless. */
export const isFinal = ({ status }: Failure) => status === 400 || status === 409 || status === 422;

/**
 * Equal as JSON values: the order of an object's members does not matter (the server sorts them, a device need not),
 * the order of an array does, and a member that is undefined is absent, as JSON.stringify leaves it out.
 */
export function same(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (a === null || b === null || typeof a !== 'object' || typeof b !== 'object') return false;
  if (Array.isArray(a) || Array.isArray(b)) {
    return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((value, at) => same(value, b[at]));
  }
  const left = a as Record<string, unknown>, right = b as Record<string, unknown>;
  const keys = Object.keys(left).filter(key => left[key] !== undefined);
  return keys.length === Object.keys(right).filter(key => right[key] !== undefined).length
    && keys.every(key => Object.prototype.hasOwnProperty.call(right, key) && same(left[key], right[key]));
}

/** Shared by counters, drafts and records: one listener set, one retry timer, one stop switch. */
export abstract class Sync<View> {
  protected problem: SaveProblem | null = null;
  protected storage: StoreProblem | null = null;
  /** The last write failed. Reading may still work, which says nothing about new work. */
  protected unwritten: StoreProblem | null = null;
  protected busy = false;
  protected closed = false;
  #view: View | undefined;
  #listeners = new Set<() => void>();
  #timer: ReturnType<typeof setTimeout> | undefined;
  #attempts = 0;
  #again = false;
  #unwatch: () => void = () => undefined;
  #name: string;
  #shared: SharedPorts;
  /** Resolves when stored work has been read, or could not be. */
  ready: Promise<void> = Promise.resolve();

  constructor(name: string, shared: SharedPorts) {
    this.#name = name;
    this.#shared = shared;
  }

  protected abstract render(): View;
  protected abstract send(): Promise<void>;
  protected abstract reload(): Promise<unknown>;
  protected abstract heard(message: WorkMessage): void;
  /** The library was restored from a backup. What the server says next counts, whatever number it has. Unsent work stays. */
  abstract renew(): void;

  protected start(): void {
    this.#unwatch = this.#shared.store.watch(message => { if (!this.closed) this.heard(message); });
    this.ready = this.reload().then(() => this.changed());
  }

  readonly subscribe = (listener: () => void): (() => void) => {
    this.#listeners.add(listener);
    return () => { this.#listeners.delete(listener); };
  };

  readonly view = (): View => (this.#view ??= this.render());

  protected changed(): void {
    this.#view = undefined;
    if (!this.closed) this.#listeners.forEach(listener => listener());
  }

  protected succeeded(): void {
    this.problem = null;
    this.#attempts = 0;
  }

  protected failed(problem: SaveProblem): void {
    this.problem = problem;
    if (problem !== 'retrying') return;
    this.#attempts += 1;
    if (this.#attempts <= MAX_ATTEMPTS) this.wake(RETRY_DELAYS[Math.min(this.#attempts - 1, RETRY_DELAYS.length - 1)]!);
  }

  protected wake(delay: number): void {
    clearTimeout(this.#timer);
    this.#timer = setTimeout(() => void this.pump(), delay);
  }

  /** Storing must never stop the work, but whoever works must be able to see that it failed. */
  protected async stored<T>(work: Promise<T>): Promise<{ result: T } | null> {
    try {
      const result = await work;
      this.storage = null;
      return { result };
    } catch (error) {
      this.storage = (error as { problem?: StoreProblem }).problem ?? 'failed';
      return null;
    }
  }

  protected async wrote<T>(work: Promise<T>): Promise<{ result: T } | null> {
    const answer = await this.stored(work);
    this.unwritten = answer ? null : this.storage;
    return answer;
  }

  /** The person signed out in a window that this one did not hear. Their decision there counts for this work too. */
  protected leftElsewhere(): boolean {
    if (this.storage !== 'signed_out') return false;
    this.failed('signed_out');
    return true;
  }

  protected async pump(): Promise<void> {
    if (this.closed) return;
    if (this.busy) { this.#again = true; return; }
    this.busy = true;
    try {
      do {
        this.#again = false;
        const mine = await this.#shared.exclusive(this.#name, () => this.send());
        if (!mine && !this.closed) { this.wake(OTHER_WINDOW_DELAY); break; }
      } while (this.#again && !this.closed && !this.problem);
    } finally {
      this.busy = false;
    }
    this.changed();
  }

  /** Send whatever is waiting now instead of at the next planned moment. */
  readonly retry = (): void => {
    clearTimeout(this.#timer);
    if (!this.busy) { this.#attempts = 0; this.problem = null; }
    void this.pump();
  };

  /** Another person is signing in: stop, and leave waiting work in storage for its owner. */
  close(): void {
    this.closed = true;
    clearTimeout(this.#timer);
    this.#unwatch();
  }
}

// ── Counters ───────────────────────────────────────────────────────────────

interface Item { change: WaitingChange; stored: boolean; writing: Promise<void> }

export interface CounterView {
  counters: Counters | null;
  /** Server value plus every change that has not been confirmed yet. */
  values: Record<string, number>;
  canUndo: Record<string, boolean>;
  canRedo: Record<string, boolean>;
  waiting: number;
  /** At least one change exists only in this window. */
  unstored: boolean;
  refused: WaitingChange[];
  problem: SaveProblem | null;
  storage: StoreProblem | null;
}

export interface CounterPorts extends SharedPorts {
  store: WorkStore;
  send(change: CounterChange): Promise<EventAnswer>;
  load(): Promise<Counters>;
}

interface Projected { value: number; undo: PastChange[]; redo: PastChange[] }

/** What the counter shows once these changes are applied. A change the server already knows adds nothing. */
export function projectCounter(item: Counter, changes: WaitingChange[]): Projected {
  let { value } = item;
  const undo = [...item.history.undo];
  let redo = [...item.history.redo];
  for (const { id, kind, counter, delta = 0, target, refused } of changes) {
    if (refused || counter !== item.key) continue;
    if (kind === 'delta') {
      if ([...undo, ...redo].some(past => past.id === id)) continue;
      value += delta;
      undo.unshift({ id, delta });
      redo = [];
    } else {
      const [from, to] = kind === 'undo' ? [undo, redo] : [redo, undo];
      const index = from.findIndex(past => past.id === target);
      if (index < 0) continue;
      const past = from.splice(index, 1)[0]!;
      to.unshift(past);
      value += kind === 'undo' ? -past.delta : past.delta;
    }
  }
  return { value, undo, redo };
}

const MAX_VALUE = 999_999;
const inRange = (value: number) => value >= 0 && value <= MAX_VALUE;

export class CounterSync extends Sync<CounterView> {
  #server: Counters | null = null;
  #older = false;   // #server is from before a restore
  #items: Item[] = [];
  // What this window knows even when storage no longer accepts it.
  #settled = new Set<string>();
  #refused = new Map<string, string>();
  #ports: CounterPorts;

  constructor(prefix: string, ports: CounterPorts) {
    super(`${prefix}:counters`, ports);
    this.#ports = ports;
    this.start();
  }

  #waiting(): Item[] { return this.#items.filter(item => !item.change.refused); }

  #project(item: Counter): Projected { return projectCounter(item, this.#items.map(({ change }) => change)); }

  protected render(): CounterView {
    const values: Record<string, number> = {};
    const canUndo: Record<string, boolean> = {};
    const canRedo: Record<string, boolean> = {};
    for (const item of this.#server?.items ?? []) {
      const { value, undo, redo } = this.#project(item);
      values[item.key] = value;
      canUndo[item.key] = undo.length > 0 && inRange(value - undo[0]!.delta);
      canRedo[item.key] = redo.length > 0 && inRange(value + redo[0]!.delta);
    }
    return {
      counters: this.#server, values, canUndo, canRedo, waiting: this.#waiting().length,
      unstored: this.#items.some(item => !item.stored),
      refused: this.#items.map(item => item.change).filter(change => change.refused),
      problem: this.problem, storage: this.unwritten ?? this.storage,
    };
  }

  /** Take these counters unless newer ones have already arrived. */
  accept(counters: Counters): void {
    if (!this.#take(counters)) return;
    this.changed();
    // Stored changes may still be on their way out of storage.
    void this.ready.then(() => { if (this.#waiting().length) this.retry(); });
  }

  /** Counters from this browser's own copy: something to show and to count on, but no news. */
  restore(counters: Counters): void { if (this.#take(counters)) this.changed(); }

  #take(counters: Counters | undefined): boolean {
    if (!counters || (this.#server && !this.#older && counters.revision < this.#server.revision)) return false;
    this.#server = counters;
    this.#older = false;
    return true;
  }

  // Events keep their ids, so one that the backup already contains is recognised and the others count once.
  renew(): void { this.#older = true; this.retry(); }

  readonly count = (counter: string, delta: number): void => {
    if (inRange((this.view().values[counter] ?? 0) + delta)) this.#add({ kind: 'delta', counter, delta });
  };

  // The change to reverse is named now, so it stays the one the person saw, however late it is sent.
  readonly undo = (counter: string): void => this.#reverse('undo', counter);
  readonly redo = (counter: string): void => this.#reverse('redo', counter);

  #reverse(kind: 'undo' | 'redo', counter: string): void {
    const item = this.#server?.items.find(entry => entry.key === counter);
    const target = item && this.#project(item)[kind][0]?.id;
    if (target) this.#add({ kind, counter, target });
  }

  #add(change: Omit<WaitingChange, 'id' | 'order'>): void {
    const order = Math.max(0, ...this.#items.map(item => item.change.order)) + 1;
    const item: Item = { change: { ...change, id: this.#ports.newId(), order }, stored: false, writing: Promise.resolve() };
    this.#items.push(item);
    item.writing = this.#persist();
    this.changed();
    // While a retry is already planned, more clicks join the queue without hammering the server.
    if (!this.problem) void this.pump();
  }

  /** Stores everything that is not stored yet in one step, so an undo can never be stored without the click it names. */
  async #persist(): Promise<void> {
    const items = this.#items.filter(item => !item.stored);
    if (!items.length) return;
    const answer = await this.wrote(this.#ports.store.addChanges(items.map(item => item.change)));
    if (answer) items.forEach((item, index) => { item.stored = true; item.change.order = answer.result[index]!; });
    this.changed();
  }

  /** Read the shared queue again. Returns whether changes disappeared because another window finished them. */
  protected async reload(): Promise<boolean> {
    const answer = await this.stored(this.#ports.store.changes());
    if (!answer) return false;
    const rows = answer.result.filter(row => !this.#settled.has(row.id))
      .map(row => (this.#refused.has(row.id) ? { ...row, refused: this.#refused.get(row.id) } : row) as WaitingChange);
    const known = new Set(rows.map(row => row.id));
    const gone = this.#items.some(item => item.stored && !known.has(item.change.id));
    this.#items = [
      ...rows.map(change => ({ change, stored: true, writing: Promise.resolve() })),
      ...this.#items.filter(item => !item.stored && !known.has(item.change.id)),
    ].sort((a, b) => a.change.order - b.change.order);
    return gone;
  }

  protected heard({ topic, server }: WorkMessage): void {
    if (topic !== 'changes') return;
    void this.reload().then(gone => {
      const news = this.#take(server?.counters);
      this.changed();
      if (gone && !news && this.#server) this.#ports.load().then(counters => this.accept(counters), () => undefined);
      // The window that is sending may disappear; then this one takes over.
      if (this.#waiting().length && !this.problem && !this.busy) this.wake(OTHER_WINDOW_DELAY);
    });
  }

  protected async send(): Promise<void> {
    while (!this.closed) {
      await Promise.all(this.#items.map(item => item.writing));
      await this.#persist();   // storage may work again
      await this.reload();
      const next = this.#waiting()[0];
      if (!next || this.closed || this.leftElsewhere()) return;
      // A request whose answer gets lost can only be repeated by its id. So it has to be stored before it leaves.
      if (!next.stored) { this.wake(STORAGE_DELAY); return; }
      const { change } = next;
      try {
        if (change.kind !== 'delta' && !change.target) {
          // Queued by an earlier app version, which looked up the target when its turn came.
          const { items } = await this.#ports.load();
          const target = items.find(entry => entry.key === change.counter)?.[change.kind];
          if (!target) { await this.#settle(change); this.changed(); continue; }   // nothing left to reverse
          const aimed = await this.wrote(this.#ports.store.editChange(change.id, row => (row.target ? row : { ...row, target })));
          if (!aimed) { this.wake(STORAGE_DELAY); return; }         // a later visit might choose another target
          if (!aimed.result) continue;                              // another window finished it
          change.target = aimed.result.target;                      // from here on a retry means exactly the same request
        }
        const answer = await this.#ports.send(change.kind === 'delta'
          ? { event_id: change.id, kind: 'delta', counter: change.counter, delta: change.delta ?? 0 }
          : { event_id: change.id, kind: change.kind, target_event_id: change.target! });
        if (this.closed) return;   // a later visit repeats it, and the server recognises it
        this.succeeded();
        await this.#settle(change, answer.counters);
      } catch (error) {
        if (this.closed) return;
        const reason = failure(error);
        if (!isFinal(reason)) { this.failed(problemOf(reason)); return; }
        this.succeeded();   // refused, but the server was reached
        const refused = reason.code ?? 'rejected';
        const counters = reason.current as Counters | undefined;
        this.#refused.set(change.id, refused);
        change.refused = refused;
        this.#take(counters);
        await this.stored(this.#ports.store.editChange(change.id, row => ({ ...row, refused }), { counters }));
      }
      this.changed();
    }
  }

  async #settle(change: WaitingChange, counters?: Counters): Promise<void> {
    this.#settled.add(change.id);
    this.#items = this.#items.filter(item => item.change.id !== change.id);
    this.#take(counters);
    await this.stored(this.#ports.store.editChange(change.id, () => null, { counters }));
  }

  /** Send the refused changes once more, after whatever stood in their way has been changed. */
  readonly retryRefused = (): void => { void this.#decide(({ refused: _refused, ...row }) => row); };
  readonly dropRefused = (): void => { void this.#decide(() => null); };

  async #decide(edit: (row: WaitingChange) => WaitingChange | null): Promise<void> {
    for (const item of this.#items.filter(entry => entry.change.refused)) {
      const { id } = item.change;
      const next = edit(item.change);
      this.#refused.delete(id);
      if (next) item.change = next;
      else { this.#settled.add(id); this.#items = this.#items.filter(entry => entry !== item); }
      await this.stored(this.#ports.store.editChange(id, edit));
    }
    this.changed();
    this.retry();
  }
}

// ── Notes and reading place ────────────────────────────────────────────────

export interface DraftView<T> {
  value: T | undefined;
  state: 'saved' | 'saving' | 'conflict';
  /** The other version, while a choice is needed. */
  theirs: T | undefined;
  /** This text exists only in this window. */
  unstored: boolean;
  problem: SaveProblem | null;
  storage: StoreProblem | null;
  rejected: string | null;
}

export interface DraftPorts<T> extends SharedPorts {
  store: WorkStore;
  save(base: number | null, value: T): Promise<Versioned<T>>;
  /** Turns the `current` part of a conflict answer into a version. */
  read(current: unknown): Versioned<T>;
  /** Puts two versions into one, so that a third never has to be thrown away. */
  combine(one: T, other: T): T;
  delay: number;
}

export class DraftSync<T> extends Sync<DraftView<T>> {
  #saved: Versioned<T> | null = null;
  #draft: DraftRow<T> | null = null;
  #older = false;   // #saved is from before a restore
  #restores = 0;    // what was read or sent before the last one has a base that no longer counts
  #stored = true;
  /** The last stored draft that this window has shown. */
  #seen = '';
  #writing: Promise<void> = Promise.resolve();
  #topic: DraftName;
  #ports: DraftPorts<T>;

  constructor(prefix: string, name: DraftName, ports: DraftPorts<T>) {
    super(`${prefix}:${name}`, ports);
    this.#topic = name;
    this.#ports = ports;
    this.start();
  }

  protected render(): DraftView<T> {
    const draft = this.#draft;
    return {
      value: draft ? draft.value : this.#saved?.value,
      state: draft?.theirs ? 'conflict' : draft ? 'saving' : 'saved',
      theirs: draft?.theirs?.value, unstored: !this.#stored, problem: this.problem, storage: this.unwritten ?? this.storage,
      rejected: draft?.rejected ?? null,
    };
  }

  /** What the server has now. Whether unsaved text fits on top of it is decided by the server, when it is sent. */
  accept(current: Versioned<T>): void {
    // While something is being sent its answer is the newer news. But the first thing known is always shown.
    if ((this.busy && this.#saved && !this.#older) || !this.#take(current)) return;
    this.changed();
    void this.ready.then(() => { if (this.#draft) this.retry(); });
  }

  /** The same from this browser's own copy: something to show, but no news. */
  restore(current: Versioned<T>): void { if (this.#take(current)) this.changed(); }

  #take(current: Versioned<T> | undefined): boolean {
    if (!current || (this.#saved && !this.#older && current.revision < this.#saved.revision)) return false;
    this.#saved = current;
    this.#older = false;
    return true;
  }

  renew(): void {
    this.#older = true;
    this.#restores += 1;
    if (this.#draft) this.#draft = withoutBase(this.#draft);
    this.changed();
    this.retry();
  }

  readonly edit = (value: T): void => {
    if (same(value, this.view().value)) return;
    const draft = this.#draft;
    this.#write(value, {
      base: draft ? draft.base : this.#older ? null : this.#saved?.revision ?? 0, sent: draft?.sent ?? [], theirs: draft?.theirs ?? null,
    });
    if (!this.problem) this.wake(this.#ports.delay);
  };

  /** Finish a conflict with the text the person chose, saved on top of the newer version. */
  readonly resolve = (value: T): void => {
    const draft = this.#draft;
    if (!draft?.theirs) return;
    const { revision } = draft.theirs;
    this.#write(value, { base: revision ?? draft.base, sent: revision === null ? draft.sent : [], theirs: null });
    this.retry();
  };

  #write(value: T, rest: Pick<DraftRow<T>, 'base' | 'sent' | 'theirs'>): void {
    const draft: DraftRow<T> = { ...rest, value, token: this.#ports.newId(), window: this.#ports.store.window, rejected: null };
    this.#draft = draft;
    this.#stored = false;
    this.#writing = this.#store(draft);
    this.changed();
  }

  async #store(draft: DraftRow<T>): Promise<void> {
    const seen = this.#seen, restores = this.#restores;
    const answer = await this.wrote(this.#ports.store.editDraft<T>(this.#topic, row => {
      if (!row || row.window === draft.window || row.token === seen || same(row.value, draft.value)) return draft;
      // Another window wrote something this one has not shown yet. Keep both and ask.
      const others = [draft.theirs?.value, row.value, row.theirs?.value].filter((value): value is T => value !== undefined);
      const value = others.reduce((all, other) => (same(all, other) ? all : this.#ports.combine(all, other)));
      return { ...draft, theirs: { value, revision: draft.theirs?.revision ?? row.theirs?.revision ?? null } };
    }));
    if (answer && this.#draft?.token === draft.token) this.#show(answer.result, restores);
    this.changed();
  }

  #show(row: DraftRow<T> | null, restores: number): void {
    this.#draft = row && restores !== this.#restores ? withoutBase(row) : row;
    this.#stored = true;
    this.#seen = row?.token ?? '';
  }

  protected async reload(): Promise<void> {
    if (!this.#stored) return;   // this window's own text is on its way into storage and will meet the other one there
    const restores = this.#restores;
    const answer = await this.stored(this.#ports.store.draft<T>(this.#topic));
    if (answer && this.#stored) this.#show(answer.result, restores);
  }

  protected heard({ topic, server }: WorkMessage): void {
    if (topic !== this.#topic) return;
    // Let this window's own text arrive in storage first; then it is clear what is really there.
    void this.#writing.then(() => this.reload()).then(() => {
      // A pattern added to the project has no server state in these messages; only its own window news.
      this.#take((this.#topic === 'notes' || this.#topic === 'place' ? server?.[this.#topic] : undefined) as Versioned<T> | undefined);
      this.changed();
      if (this.#draft && !this.problem && !this.busy) this.wake(OTHER_WINDOW_DELAY);
    });
  }

  protected async send(): Promise<void> {
    while (!this.closed) {
      await this.#writing;
      if (this.#draft && !this.#stored) await (this.#writing = this.#store(this.#draft));   // storage may work again
      await this.reload();
      const draft = this.#draft, restores = this.#restores;
      if (!draft || draft.theirs || this.closed || this.leftElsewhere()) return;

      const sent = draft.sent.some(value => same(value, draft.value)) ? draft.sent
        : [...draft.sent.slice(0, MAX_SENT - 1), draft.value];
      await this.#change(row => (row.token === draft.token ? { ...row, sent } : row));
      if (this.closed) return;
      if (restores !== this.#restores) continue;   // its base is from before that
      try {
        await this.#landed(draft, await this.#ports.save(draft.base, draft.value));
      } catch (error) {
        if (this.closed) return;
        const reason = failure(error);
        if (!isFinal(reason)) { this.failed(problemOf(reason)); return; }
        this.succeeded();   // refused, but the server was reached
        if (reason.code !== 'stale' || !reason.current) {
          // A refused text stays on screen and in storage until it is edited.
          await this.#change(row => (row.token === draft.token ? { ...row, rejected: reason.code ?? 'rejected' } : row));
          return;
        }
        const current = this.#ports.read(reason.current);
        if (same(current.value, draft.value)) await this.#landed(draft, current);
        else if (sent.some(value => same(value, current.value))) {
          // The server has an earlier state of this very text; only its answer was lost.
          this.#take(current);
          await this.#change(row => ({ ...row, base: current.revision, sent: [] }));
        } else {
          this.#take(current);
          await this.#change(row => ({ ...row, theirs: {
            value: row.theirs && !same(row.theirs.value, current.value) ? this.#ports.combine(current.value, row.theirs.value) : current.value,
            revision: current.revision,
          } }), current);
        }
      }
      this.changed();
    }
  }

  /** Change the draft in this window and in storage alike. */
  async #change(edit: (row: DraftRow<T>) => DraftRow<T> | null, server?: Versioned<T>): Promise<void> {
    const restores = this.#restores;
    if (this.#draft) this.#draft = edit(this.#draft);
    const answer = await this.stored(this.#ports.store.editDraft<T>(this.#topic, row => (row ? edit(row) : undefined),
      server && { [this.#topic]: server } as ServerState));
    // Text typed in the meantime is newer than what was just read back.
    if (answer && this.#stored) this.#show(answer.result, restores);
    else if (this.#draft === null) { this.#stored = true; this.unwritten = null; }
  }

  async #landed(draft: DraftRow<T>, answer: Versioned<T>): Promise<void> {
    if (this.closed) return;   // a later visit repeats it, and the server recognises it
    this.succeeded();
    this.#take(answer);
    await this.#change(row => {
      if (row.token === draft.token && !row.theirs) return null;
      // Typing continued while this was on its way: keep that text, now based on the new version.
      const theirs = row.theirs && same(row.theirs.value, answer.value) ? { ...row.theirs, revision: answer.revision } : row.theirs;
      return { ...row, base: answer.revision, sent: [], theirs };
    }, answer);
  }
}

// ── One honest answer for the whole project ────────────────────────────────

export type SaveStatus =
  | { kind: 'unstored' }
  | { kind: 'attention'; about: 'notes' | 'place' | 'counters' | 'records' }
  | { kind: 'problem'; problem: 'signed_out' | 'not_found' }
  | { kind: 'device' }
  | { kind: 'saving' }
  | { kind: 'saved' };

type RecordPart = Pick<CounterView, 'waiting' | 'unstored' | 'problem' | 'storage'> & { decisions: unknown[]; run: { state: string } | null };

/**
 * Work that only this window holds comes first, then what only the person can solve.
 * "Saved" means on the server, and needs all of them; "device" means stored here but not sent.
 */
export function saveStatus(counters: CounterView, notes: DraftView<unknown>, place: DraftView<unknown>, records: RecordPart): SaveStatus {
  const parts = [counters, notes, place, records];
  if (parts.some(part => part.unstored && part.storage)) return { kind: 'unstored' };
  if (notes.rejected || notes.state === 'conflict') return { kind: 'attention', about: 'notes' };
  if (place.rejected || place.state === 'conflict') return { kind: 'attention', about: 'place' };
  if (counters.refused.length) return { kind: 'attention', about: 'counters' };
  if (records.decisions.length || records.run?.state === 'review') return { kind: 'attention', about: 'records' };
  if (counters.waiting === 0 && records.waiting === 0 && notes.state === 'saved' && place.state === 'saved') return { kind: 'saved' };
  const problem = parts.map(part => part.problem).find(Boolean);
  if (problem === 'signed_out' || problem === 'not_found') return { kind: 'problem', problem };
  return { kind: (problem || parts.some(part => part.storage)) && !parts.some(part => part.unstored) ? 'device' : 'saving' };
}

// ── Work left in localStorage by an earlier app version ────────────────────

const ROOT = 'stitch_project_v1';

export interface SyncStorage {
  readonly length: number;
  key(index: number): string | null;
  getItem(key: string): string | null;
  removeItem(key: string): void;
}

export interface LegacyProject {
  project: string;
  changes: { key: string; change: WaitingChange }[];
  drafts: { key: string; name: DraftName; base: number; value: unknown }[];
}
export interface Legacy {
  work: LegacyProject[];
  /** Records that this version cannot read. They are shown and left alone. */
  unreadable: { key: string; text: string }[];
}

export const projectPrefix = (userId: string, projectId: string) =>
  `${ROOT}:${encodeURIComponent(userId)}:${encodeURIComponent(projectId)}`;

function legacyChange(value: unknown, id: string): WaitingChange | null {
  const { kind, counter, delta, target, order, id: own } = (value ?? {}) as Partial<WaitingChange>;
  if (own !== id || typeof counter !== 'string' || typeof order !== 'number') return null;
  if (kind === 'delta') return Number.isInteger(delta) && delta !== 0 ? { id, kind, counter, delta, order } : null;
  if (kind !== 'undo' && kind !== 'redo') return null;
  return target === undefined || typeof target === 'string' ? { id, kind, counter, order, ...(target ? { target } : {}) } : null;
}

function legacyDraft(value: unknown, name: string): { name: DraftName; base: number; value: unknown } | null {
  const draft = (value ?? {}) as { base?: unknown; value?: unknown };
  if (!Number.isInteger(draft.base)) return null;
  const fits = name === 'notes' ? typeof draft.value === 'string'
    : name === 'place' && typeof draft.value === 'object' && draft.value !== null && typeof (draft.value as ReadingPlace).page === 'number';
  return fits ? { name: name as DraftName, base: draft.base as number, value: draft.value } : null;
}

/** Reads this person's old records without changing anything. */
export function readLegacy(storage: SyncStorage, userId: string): Legacy {
  const prefix = `${ROOT}:${encodeURIComponent(userId)}:`;
  const work = new Map<string, LegacyProject>();
  const unreadable: Legacy['unreadable'] = [];
  for (let index = 0; index < storage.length; index += 1) {
    const key = storage.key(index);
    if (!key?.startsWith(prefix)) continue;
    const [encoded = '', type, name = ''] = key.slice(prefix.length).split(':');
    if (type !== 'count' && type !== 'draft') continue;   // only a display setting
    const text = storage.getItem(key) ?? '';
    let value: unknown, project = '';
    try { value = JSON.parse(text); project = decodeURIComponent(encoded); } catch { /* unreadable */ }
    const change = project && type === 'count' ? legacyChange(value, name) : null;
    const draft = project && type === 'draft' ? legacyDraft(value, name) : null;
    if (!change && !draft) { unreadable.push({ key, text }); continue; }
    if (!work.has(project)) work.set(project, { project, changes: [], drafts: [] });
    if (change) work.get(project)!.changes.push({ key, change });
    if (draft) work.get(project)!.drafts.push({ key, ...draft });
  }
  return { work: [...work.values()], unreadable };
}

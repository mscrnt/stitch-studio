/**
 * Keeps one project's parts, reminders and working time in step with the server, and runs its timer.
 *
 * Like in sync.ts, a change is stored in this browser under its own id before it is sent, and stays until the server
 * answers. It names the fields it sets and the values they had on the screen. So when the record was changed somewhere
 * else, changes to different fields go together, and only a real contradiction is a question for the person.
 */
import { Sync, failure, isFinal, problemOf, same, STORAGE_DELAY, type SaveProblem, type SharedPorts, type StoreProblem, type WorkMessage } from './sync.ts';
import { aligned, begin, judge, jumped, justSeen, review, SEEN_EVERY, stretch, timeOf, type Moment, type Run, type RunReason } from './timer.ts';
import { ANCHOR_FIELDS, type Bookmark, type ChartPlace, type Cue, type NativePlace, type Part, type ProjectRecord, type RecordAnswer, type RecordKind, type Records, type Reminder, type Work } from './types.ts';

export type Fields = Record<string, string | number | boolean | NativePlace | ChartPlace>;

export interface RecordChange {
  id: string;
  kind: RecordKind;
  record: string;
  set: Fields;
  /** What these fields said on the screen. Empty for a new record. */
  was: Fields;
  /** All that it takes to make the record again. */
  full: Fields;
  /** 0 for a new record. Null after a restore: then nothing is known about the version that the server has. */
  base: number | null;
  order: number;
  /** The server will not accept it as it is. This change and later ones of the same record wait for the person. */
  refused?: string;
  theirs?: ProjectRecord;
}

/** What one browser has stored for one project. */
export interface RecordState { changes: RecordChange[]; run: Run | null }

export interface RecordStore {
  readonly window: string;
  records(): Promise<RecordState>;
  /** One step that nothing can come between. `undefined` leaves everything as it is. Returns what is stored afterwards. */
  editRecords(edit: (state: RecordState) => RecordState | undefined, server?: Records, quiet?: boolean): Promise<RecordState>;
  watch(listener: (message: WorkMessage) => void): () => void;
}

/** The library was restored: no version counts any more, and no clock ran through it. */
export const withoutVersions = ({ changes, run }: RecordState): RecordState => ({
  changes: changes.map(({ theirs: _theirs, refused, ...row }) => ({ ...row, base: row.base === 0 ? 0 : null, ...(refused && refused !== 'stale' && refused !== 'record_missing' ? { refused } : {}) })),
  run: run?.state === 'running' ? review(run, 'restored') : run,
});

export interface Decision {
  record: string; kind: RecordKind; reason: string;
  /** The whole record as it would be, and as it is on the server, if it is there. */
  mine: Fields; theirs: ProjectRecord | null;
}

export type Waiting<T> = T & { waiting?: boolean };

export interface RecordView {
  /** What the server has confirmed. */
  records: Records | null;
  parts: Waiting<Part>[];
  reminders: Waiting<Reminder>[];
  cues: Waiting<Cue>[];
  bookmarks: Waiting<Bookmark>[];
  work: Waiting<Work>[];
  /** Work that the server does not have yet. It is not in the total. */
  waitingSeconds: number;
  run: Run | null;
  waiting: number;
  decisions: Decision[];
  unstored: boolean;
  problem: SaveProblem | null;
  storage: StoreProblem | null;
}

export interface RecordPorts extends SharedPorts {
  store: RecordStore;
  send(change: { op_id: string; kind: RecordKind; id: string; base_version: number | null; set: Fields }): Promise<RecordAnswer>;
  load(): Promise<Records>;
  /** What the clocks show. The offset is from the last answer of the server. */
  clock(): Moment;
}

const WRITABLE: Record<RecordKind, string[]> = {
  part: ['name', 'done', 'position', 'removed'], reminder: ['note', 'due_at', 'state', 'removed'], work: ['started_at', 'ended_at', 'note', 'source', 'removed'],
  cue: ['label', 'body', 'position', 'removed', ...ANCHOR_FIELDS], bookmark: ['name', 'position', 'removed', ...ANCHOR_FIELDS],
};
const NOWHERE: Fields = { source: '', asset: '', page: 0, page_offset: 0, zoom: 1, quote: '', native: '', chart: '' };
const START: Record<RecordKind, Fields> = {
  part: { done: false, removed: false, done_at: '' }, reminder: { state: 'open', removed: false, settled_at: '' }, work: { note: '', removed: false },
  cue: { label: '', removed: false, ...NOWHERE }, bookmark: { removed: false, ...NOWHERE },
};
/** A place is one thing: when any part of it changes, all of it is sent, so a place is never half of one and half of another. */
const WHOLE: Partial<Record<RecordKind, readonly string[]>> = { cue: ANCHOR_FIELDS, bookmark: ANCHOR_FIELDS };

const pick = (from: object, names: string[]): Fields =>
  Object.fromEntries(names.filter(name => name in from).map(name => [name, (from as Fields)[name]!]));

const seconds = ({ started_at, ended_at }: Work) => (Date.parse(ended_at) - Date.parse(started_at)) / 1_000;

/** Several changes of one record as one. Their ids are used up, so it needs a new one. */
function joined(rows: RecordChange[], id: string): RecordChange {
  const [first] = rows as [RecordChange, ...RecordChange[]];
  return {
    id, kind: first.kind, record: first.record, base: first.base, order: first.order,
    set: Object.assign({}, ...rows.map(row => row.set)) as Fields,
    was: Object.assign({}, ...rows.toReversed().map(row => row.was)) as Fields,
    full: rows.at(-1)!.full,
  };
}

/** Adds a change behind the others. One that waits for a decision takes it in, because the person has seen that one and changed it. */
function append(changes: RecordChange[], next: RecordChange, newId: () => string): RecordChange[] {
  if (changes.some(row => row.id === next.id)) return changes;
  const mine = changes.filter(row => row.record === next.record);
  const order = Math.max(0, ...changes.map(row => row.order)) + 1;
  if (!mine.some(row => row.refused)) return [...changes, { ...next, order }];
  const one = settled([...mine, next], newId());
  return [...changes.filter(row => row.record !== next.record), { ...one, order }];
}

/** The person chose their own version of a record: everything they changed, on top of what the server has now. */
function settled(rows: RecordChange[], id: string): RecordChange {
  const one = joined(rows, id), refused = rows.find(row => row.refused);
  if (refused?.refused === 'record_missing') return { ...one, base: 0, was: {}, set: { ...one.full } };
  const theirs = refused?.theirs;
  if (!theirs) return one;
  const set = theirs.removed && !('removed' in one.set) ? { ...one.set, removed: false } : one.set;
  return { ...one, set, was: pick(theirs, Object.keys(set)), base: theirs.version };
}

/** Whether the server's record contradicts this change: one of its fields has a third value there. */
export function contradicts(change: RecordChange, current: ProjectRecord): boolean {
  if (current.removed && !('removed' in change.set)) return true;
  return Object.keys(change.set).some(name => {
    const there = (current as unknown as Fields)[name];
    return !same(there, change.set[name]) && !same(there, change.was[name]);
  });
}

const SORTED = {
  part: (a: Part, b: Part) => a.position - b.position,
  reminder: (a: Reminder, b: Reminder) => a.due_at.localeCompare(b.due_at),
  work: (a: Work, b: Work) => b.started_at.localeCompare(a.started_at),
  placed: (a: Cue | Bookmark, b: Cue | Bookmark) => a.position - b.position,
};

/** The records once these changes are applied. What waits for a decision is left out: until then the server's version holds. */
export function projectRecords(records: Partial<Pick<Records, 'parts' | 'reminders' | 'work' | 'cues' | 'bookmarks'>> | null, changes: RecordChange[]) {
  const held = new Set(changes.filter(row => row.refused).map(row => row.record));
  const apply = <T extends ProjectRecord>(kind: RecordKind, items: T[]): Waiting<T>[] => {
    const found = new Map<string, Waiting<T>>(items.map(item => [item.id, item]));
    for (const { kind: of, record, set, full, base } of changes) {
      if (of !== kind || held.has(record)) continue;
      const before = found.get(record) ?? { ...START[kind], ...full, id: record, version: base ?? 0 };
      found.set(record, { ...before, ...set, waiting: true } as Waiting<T>);
    }
    return [...found.values()].filter(item => !item.removed || kind === 'work');
  };
  return {
    parts: apply<Part>('part', records?.parts ?? []).sort(SORTED.part),
    reminders: apply<Reminder>('reminder', records?.reminders ?? []).sort(SORTED.reminder),
    work: apply<Work>('work', records?.work ?? []).sort(SORTED.work),
    cues: apply<Cue>('cue', records?.cues ?? []).sort(SORTED.placed),
    bookmarks: apply<Bookmark>('bookmark', records?.bookmarks ?? []).sort(SORTED.placed),
  };
}

export function decisionsOf(changes: RecordChange[]): Decision[] {
  return changes.filter(row => row.refused).map(({ record, kind, refused, theirs }) => {
    const one = joined(changes.filter(row => row.record === record), '');
    // Keeping a change of something that is removed there brings it back, so that is what `mine` says.
    return { record, kind, reason: refused!, mine: { ...START[kind], ...(theirs ? { ...pick(theirs, WRITABLE[kind]), removed: false } : one.full), ...one.set }, theirs: theirs ?? null };
  });
}

export class RecordSync extends Sync<RecordView> {
  #server: Records | null = null;
  #older = false;   // #server is from before a restore
  #state: RecordState = { changes: [], run: null };
  /** Changes that storage has not taken. */
  #loose: RecordChange[] = [];
  #writing: Promise<void> = Promise.resolve();
  #ports: RecordPorts;
  /** Since when this window has watched which run. */
  #look: { run: string; at: Moment } | null = null;
  #unheard = 0;
  #ticking: ReturnType<typeof setInterval> | undefined;

  constructor(prefix: string, ports: RecordPorts) {
    super(`${prefix}:records`, ports);
    this.#ports = ports;
    this.start();
    void this.ready.then(() => this.look());
  }

  protected render(): RecordView {
    const changes = [...this.#state.changes, ...this.#loose];
    const { parts, reminders, work, cues, bookmarks } = projectRecords(this.#server, changes);
    const known = new Set(this.#server?.work.map(item => item.id));
    const decisions = decisionsOf(changes);
    return {
      records: this.#server, parts, reminders, work, cues, bookmarks,
      waitingSeconds: work.filter(item => item.waiting && !item.removed && !known.has(item.id)).reduce((sum, item) => sum + seconds(item), 0),
      run: this.#state.run, waiting: changes.filter(row => !decisions.some(item => item.record === row.record)).length, decisions,
      unstored: this.#loose.length > 0, problem: this.problem, storage: this.unwritten ?? this.storage,
    };
  }

  // ── What the server has ──

  accept(records: Records | undefined): void {
    if (!this.#take(records)) return;
    this.changed();
    void this.ready.then(() => { if (this.view().waiting) this.retry(); });
  }

  /** The answer to something that was done directly. A kept copy and the other windows follow. */
  readonly confirmed = (records: Records): void => {
    this.accept(records);
    void this.stored(this.#ports.store.editRecords(() => undefined, records));
  };

  /** The same from this browser's own copy: something to show, but no news. */
  restore(records: Records | undefined): void { if (this.#take(records)) this.changed(); }

  #take(records: Records | undefined): boolean {
    if (!records || (this.#server && !this.#older && records.revision < this.#server.revision)) return false;
    this.#server = records;
    this.#older = false;
    return true;
  }

  renew(): void {
    this.#older = true;
    this.#loose = withoutVersions({ changes: this.#loose, run: null }).changes;
    void this.reload().then(() => this.changed());
    this.retry();
  }

  // ── Changing records ──

  add(kind: RecordKind, set: Fields): string {
    const record = this.#ports.newId();
    this.#put({ kind, record, set, was: {}, full: { ...pick(START[kind], WRITABLE[kind]), ...set }, base: 0 });
    return record;
  }

  /** `item`: the record as it is on the screen, which is what the person decided about. */
  change(kind: RecordKind, item: ProjectRecord, set: Fields): void {
    const changed = Object.fromEntries(Object.entries(set).filter(([name, value]) => !same((item as unknown as Fields)[name], value)));
    if (!Object.keys(changed).length) return;
    const whole = WHOLE[kind];
    if (whole?.some(name => name in changed)) for (const name of whole) changed[name] ??= (item as unknown as Fields)[name] ?? NOWHERE[name]!;
    this.#put({ kind, record: item.id, set: changed, was: pick(item, Object.keys(changed)), full: { ...pick(item, WRITABLE[kind]), ...changed }, base: item.version });
  }

  #put(change: Omit<RecordChange, 'id' | 'order'>): void {
    const order = Math.max(0, ...this.#state.changes.map(row => row.order), ...this.#loose.map(row => row.order)) + 1;
    this.#loose.push({ ...change, id: this.#ports.newId(), order });
    this.#writing = this.#persist();
    this.changed();
    if (!this.problem) void this.pump();
  }

  async #persist(): Promise<void> {
    const loose = [...this.#loose];
    if (!loose.length) return;
    if (await this.#edit(state => ({ ...state, changes: loose.reduce((rows, row) => append(rows, row, this.#ports.newId), state.changes) }))) {
      this.#loose = this.#loose.filter(row => !loose.includes(row));
    }
    this.changed();
  }

  async #edit(edit: (state: RecordState) => RecordState | undefined, server?: Records, quiet = false): Promise<boolean> {
    const answer = await this.wrote(this.#ports.store.editRecords(edit, server, quiet));
    if (answer) this.#state = answer.result;
    return answer !== null;
  }

  /** `mine` keeps what was changed here, on top of what the server has. `theirs` gives it up. */
  readonly decide = async (record: string, choice: 'mine' | 'theirs'): Promise<boolean> => {
    const done = await this.#edit(state => {
      const rows = state.changes.filter(row => row.record === record), rest = state.changes.filter(row => row.record !== record);
      if (!rows.some(row => row.refused)) return undefined;   // decided in another window
      return { ...state, changes: choice === 'mine' ? [...rest, settled(rows, this.#ports.newId())].sort((a, b) => a.order - b.order) : rest };
    });
    this.changed();
    if (done) this.retry();
    return done;
  };

  // ── Sending ──

  protected async reload(): Promise<void> {
    const answer = await this.stored(this.#ports.store.records());
    if (answer) this.#state = answer.result;
    this.#tick();
  }

  protected heard({ topic, server }: WorkMessage): void {
    if (topic !== 'records') return;
    void this.reload().then(() => {
      this.#take(server?.records);
      this.changed();
      if (this.view().waiting && !this.problem && !this.busy) this.wake(3_000);   // the window that is sending may disappear
    });
  }

  protected async send(): Promise<void> {
    while (!this.closed) {
      await this.#writing;
      await this.#persist();   // storage may work again
      await this.reload();
      if (this.closed || this.leftElsewhere()) return;
      const { changes } = this.#state, held = new Set(changes.filter(row => row.refused).map(row => row.record));
      const next = changes.find(row => !held.has(row.record));
      if (!next) { if (this.#loose.length) this.wake(STORAGE_DELAY); return; }
      const only = (edit: (rows: RecordChange[]) => RecordChange[]) => (state: RecordState) => (
        state.changes.some(row => row.id === next.id) ? { ...state, changes: edit(state.changes) } : undefined);
      let stored: boolean;
      try {
        const answer = await this.#ports.send({ op_id: next.id, kind: next.kind, id: next.record, base_version: next.base, set: next.set });
        if (this.closed) return;   // a later visit repeats it, and the server recognises it
        this.succeeded();
        this.#take(answer.records);
        // What was changed after this one was changed on top of it.
        stored = await this.#edit(only(rows => rows.filter(row => row.id !== next.id)
          .map(row => (row.record === next.record ? { ...row, base: answer.applied_version } : row))), answer.records);
      } catch (error) {
        if (this.closed) return;
        const reason = failure(error);
        if (!isFinal(reason)) { this.failed(problemOf(reason)); return; }
        this.succeeded();   // refused, but the server was reached
        const current = reason.code === 'stale' ? reason.current as ProjectRecord | undefined : undefined;
        if (current && !contradicts(next, current)) {
          stored = await this.#edit(only(rows => rows.map(row => (row.id === next.id ? { ...row, base: current.version } : row))));
        } else if (reason.code === 'record_missing' && next.set.removed === true) {
          stored = await this.#edit(only(rows => rows.filter(row => row.record !== next.record)));   // it is gone already
        } else {
          stored = await this.#edit(only(rows => rows.map(row => (row.id === next.id ? { ...row, refused: reason.code ?? 'rejected', theirs: current } : row))));
        }
      }
      this.changed();
      if (!stored) { this.failed('retrying'); return; }   // it will be asked again, and the server recognises it
    }
  }

  // ── The timer ──

  #tick(): void {
    const running = this.#state.run?.state === 'running' && !this.closed;
    if (running && this.#ticking === undefined) this.#ticking = setInterval(() => void this.look(), SEEN_EVERY);
    if (!running && this.#ticking !== undefined) { clearInterval(this.#ticking); this.#ticking = undefined; }
  }

  /** How long the stretch that runs now has taken. */
  elapsed(): number {
    const { run } = this.#state, now = this.#ports.clock();
    return run?.state === 'running' ? Math.max(0, timeOf(now, run) - aligned(run, now).started) : 0;
  }

  /**
   * Notes that the run was seen, or puts it up for review. If the device slept, the server's time can settle it. A connection
   * takes a moment to come back, so `patient` asks a few times. `ask`: false when there is no time for the server at all.
   */
  readonly look = async (patient = true, ask = true): Promise<void> => {
    const { run } = this.#state;
    if (run?.state !== 'running' || this.closed) return;
    let now = this.#ports.clock(), heard = false;
    const before = this.#look?.run === run.id ? this.#look.at : null;
    if (ask && before && jumped(before, now)) {
      const answer = await this.#ports.load().then(records => ({ records }), () => null);
      heard = answer !== null;
      now = this.#ports.clock();
      this.#take(answer?.records);
      this.#unheard = heard ? 0 : this.#unheard + 1;
      if (!heard && patient && this.#unheard < 3) return;
    }
    this.#unheard = 0;
    if (this.closed) return;
    const reason = judge(aligned(run, now), now, before, heard), time = timeOf(now, run);
    const done = await this.#edit(state => {
      if (state.run?.id !== run.id || state.run.state !== 'running') return undefined;
      const current = aligned(state.run, now);
      return { ...state, run: reason ? review(current, reason, time) : { ...current, seen: Math.max(current.seen, time), offset: now.offset ?? current.offset } };
    }, undefined, !reason);
    // Later looks are compared with the first one, so many small jumps count like a large one. What the server has settled is a new start.
    if (done && (!before || heard || (before.offset === null && now.offset !== null))) this.#look = { run: run.id, at: now };
    this.#tick();
    if (reason || !done) this.changed();
  };

  /** Also goes on after a pause. Another window may have started it already; then this one joins. False when it could not be stored. */
  readonly begin = async (label = ''): Promise<boolean> => {
    const now = this.#ports.clock(), run = begin(this.#ports.newId(), now, label);
    const done = await this.#edit(state => (state.run && state.run.state !== 'paused' ? undefined : { ...state, run }));
    if (done && this.#state.run?.id === run.id) this.#look = { run: run.id, at: now };
    this.#tick();
    this.changed();
    return done;
  };

  /** Ends the stretch that runs and puts it with the changes to be sent, in one step: there is never neither and never both. */
  async #finish(from: Run['state'] | ((run: Run, now: number) => boolean), next: (run: Run) => Run | null, work: (run: Run, now: number) => Fields | null, known = this.#state.run?.id): Promise<boolean> {
    const at = this.#ports.clock(), op = this.#ports.newId();
    const done = await this.#edit(state => {
      if (!state.run || state.run.id !== known) return undefined;   // another window was first
      const run = aligned(state.run, at), now = timeOf(at, run), set = work(run, now);
      if (typeof from === 'string' ? run.state !== from : !from(run, now)) return undefined;
      const full: Fields | null = set && { note: '', source: 'timer', ...set };
      return {
        run: next(run),
        changes: full ? append(state.changes, { id: op, kind: 'work', record: run.id, set: full, was: {}, full, base: 0, order: 0 }, this.#ports.newId) : state.changes,
      };
    });
    this.#tick();
    this.changed();
    if (done && !this.problem) void this.pump();
    return done;
  }

  readonly pause = async (reason: RunReason | null = null): Promise<boolean> => {
    const watched = this.#look?.run, known = this.#state.run?.id;   // the one on the screen, and not one that another window began since
    await this.look(false, reason === null);
    // When the sign-in ends, the storage stops every run of the person. It cannot know what this window saw until now.
    const runs = (run: Run, now: number) => run.state === 'running'
      || (reason === 'signed_out' && run.state === 'review' && run.reason === reason && run.id === watched && justSeen(run, now));
    return this.#finish(runs, run => ({ ...run, state: 'paused', reason }), stretch, known);
  };

  readonly stop = async (): Promise<boolean> => {
    const known = this.#state.run?.id;
    await this.look(false);
    return this.#state.run?.state === 'paused' ? this.#finish('paused', () => null, () => null, known) : this.#finish('running', () => null, stretch, known);
  };

  /** The answer to a review. `all` runs on, the others end it. `typed`: the times that the person says. */
  readonly settle = async (choice: 'all' | 'seen' | 'nothing' | { started_at: string; ended_at: string; note?: string }): Promise<boolean> => {
    if (choice === 'all') {
      const now = this.#ports.clock();
      const done = await this.#finish('review', run => ({ ...run, state: 'running', reason: null, until: 0, seen: timeOf(now, run), offset: now.offset ?? run.offset }), () => null);
      if (done && this.#state.run) this.#look = { run: this.#state.run.id, at: now };
      return done;
    }
    return this.#finish('review', () => null, run => (choice === 'nothing' ? null : choice === 'seen' ? stretch(run, run.seen) : { ...choice, source: 'typed' }));
  };

  /** The sign-in is over. What was worked until now is kept; nothing runs on for whoever comes next. */
  visitEnded(): void { if (this.#state.run && this.#look?.run === this.#state.run.id) void this.pause('signed_out'); }

  override close(): void {
    super.close();
    this.#tick();
  }
}

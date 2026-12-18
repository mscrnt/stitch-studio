import test from 'node:test';
import assert from 'node:assert/strict';
import { RecordSync, contradicts, projectRecords, withoutVersions } from './records.ts';
import { aligned, begin, canContinue, canUseSeen, iso, judge, review, stretch, timeOf } from './timer.ts';

const MINUTE = 60_000, HOUR = 60 * MINUTE;
const NOON = Date.parse('2026-12-01T12:00:00.000Z');
const fail = (status, code, current) => Object.assign(new Error(code ?? String(status)), { status, code, current });
const settle = async () => { for (let i = 0; i < 1500; i += 1) await Promise.resolve(); };
const alone = async (_name, work) => { await work(); return true; };

/** What one browser has stored for one project, shared by its windows. Behaves like offline/store.ts. */
class Browser {
  library = 1; state = { changes: [], run: null }; windows = []; broken = null; kept = null; writes = 0;

  open() {
    const store = { window: `window-${this.windows.length}`, library: this.library, listener: () => {} };
    this.windows.push(store);
    const run = async (work, message) => {
      const { library } = store;
      await null;
      if (this.broken) throw Object.assign(new Error('storage'), { problem: this.broken });
      const result = structuredClone(work(library === this.library));
      if (message) for (const other of this.windows) if (other !== store) queueMicrotask(() => other.listener(structuredClone(message)));
      return result;
    };
    return Object.assign(store, {
      records: () => run(same => (same ? this.state : withoutVersions(this.state))),
      editRecords: (edit, server, quiet) => run(same => {
        const edited = edit(structuredClone(this.state)), next = edited && !same ? withoutVersions(edited) : edited;
        if (next) { this.state = structuredClone(next); this.writes += 1; }
        if (server) this.kept = server;
        return next ?? this.state;
      }, quiet ? null : { topic: 'records', server: server && { records: server } }),
      watch: listener => { store.listener = listener; return () => { store.listener = () => {}; }; },
    });
  }

  restored() {
    this.library += 1;
    this.state = withoutVersions(this.state);
  }
}

/** Answers like app/projects/records.py: an operation counts once, and a record only changes on the version that was seen. */
class Server {
  records = new Map(); ops = new Map(); revision = 0; calls = []; lose = 0; refuse = null; loads = 0; now = null;

  state() {
    const of = kind => [...this.records.values()].filter(row => row.kind === kind && (kind === 'work' || !row.removed)).map(({ kind: _kind, ...row }) => structuredClone(row));
    return { revision: this.revision, parts: of('part'), reminders: of('reminder'), work: of('work'), cues: of('cue'), bookmarks: of('bookmark'),
      work_count: 0, worked_seconds: 0, overlap_seconds: 0, photos: [] };
  }

  put(kind, id, set) {
    const row = this.records.get(id) ?? { kind, id, version: 0, removed: false, done: false, state: 'open', note: '' };
    this.records.set(id, { ...row, ...set, version: row.version + 1 });
    this.revision += 1;
  }

  send = async change => {
    this.calls.push(structuredClone(change));
    if (this.refuse) throw this.refuse;
    const { op_id, kind, id, base_version, set } = change, content = JSON.stringify([kind, id, set]), known = this.ops.get(op_id);
    if (known && known.content !== content) throw fail(409, 'op_id_reused');
    const row = this.records.get(id);
    if (!known) {
      if (!row && base_version !== 0) throw fail(409, 'record_missing');
      const changes = !row || Object.keys(set).some(name => row[name] !== set[name]);
      if (row && changes && row.version !== base_version) throw fail(409, 'stale', (({ kind: _kind, ...rest }) => rest)(row));
      if (changes) this.put(kind, id, set);
      this.ops.set(op_id, { content, version: this.records.get(id).version });
    }
    if (this.lose > 0) { this.lose -= 1; throw fail(undefined); }   // done, but the answer never arrives
    return { replayed: Boolean(known), applied_version: this.ops.get(op_id).version, record: {}, records: this.state() };
  };
}

let ids = 0;
/** The clocks of a device. `offset` becomes known when the server is heard. */
class Device {
  wall = NOON; mono = 1_000; offset = null; ahead = 0;   // ahead: how far the server is in front of this device
  pass(ms, { asleep = false } = {}) { this.wall += ms; if (!asleep) this.mono += ms; }
  set(ms) { this.wall += ms; this.ahead -= ms; }   // somebody changes the clock
  read = () => ({ wall: this.wall, mono: this.mono, offset: this.offset });
}

function open(server, browser = new Browser(), device = new Device(), exclusive = alone) {
  const sync = new RecordSync('p1', {
    store: browser.open(), exclusive, send: server.send, newId: () => `id-${ids += 1}`, clock: device.read,
    load: async () => { server.loads += 1; if (server.refuse) throw server.refuse; device.offset = device.ahead; return server.state(); },
  });
  sync.accept(server.state());
  return sync;
}
const names = sync => sync.view().parts.map(part => part.name);
const part = (sync, name) => sync.view().parts.find(item => item.name === name);

// ── Working steps and bookmarks (ADR-026) ──

const PLACE = { source: 'text', asset: 'text-asset', page: 2, page_offset: 0.25, zoom: 1, quote: 'Round 2' };
const steps = sync => sync.view().cues.map(cue => cue.body);

test('steps go in their order, and a place always travels whole', async () => {
  const server = new Server(), sync = open(server);
  sync.add('cue', { body: 'Round 2', position: 2, ...PLACE });
  sync.add('cue', { body: 'Round 1', position: 1 });
  assert.deepEqual(steps(sync), ['Round 1', 'Round 2']);
  await settle();
  const [, first] = [...server.records.values()].sort((a, b) => a.position - b.position);
  sync.change('cue', sync.view().cues[1], { page: 3 });
  await settle();
  // Only the page differs, but the server gets the whole place, so it is never half of one place and half of another.
  // A place in the written pattern is part of the same group (ADR-031): it goes too, so the two never mix.
  assert.deepEqual(Object.keys(server.calls.at(-1).set).sort(), ['asset', 'chart', 'native', 'page', 'page_offset', 'quote', 'source', 'zoom']);
  assert.equal(server.records.get(first.id).page, 3);
  const written = { v: 1, document: 'a'.repeat(64), size: 0, node: 'row:p1r9:39', range: 0, repeats: [] };
  sync.change('cue', sync.view().cues[1], { native: written, source: '', asset: '', page: 0, quote: '' });
  await settle();
  assert.deepEqual([Object.keys(server.calls.at(-1).set).sort(), server.calls.at(-1).set.native], [['asset', 'chart', 'native', 'page', 'page_offset', 'quote', 'source', 'zoom'], written]);
  sync.change('cue', sync.view().cues[0], { body: 'Round 1: 6 sc' });
  await settle();
  assert.deepEqual(Object.keys(server.calls.at(-1).set), ['body']);
  sync.close();
});

/** A value with its members sorted, the way the server stores and answers a place (sort_keys). */
const sorted = value => (Array.isArray(value) ? value.map(sorted) : value && typeof value === 'object'
  ? Object.fromEntries(Object.keys(value).sort().map(key => [key, sorted(value[key])])) : value);

test('a place in the written pattern that the server keeps in its own order is the same place; a third place is a question', async () => {
  const place = { v: 1, document: 'a'.repeat(64), size: 1, node: 'row:p1r2:9', range: 1, repeats: [{ node: 'repeat:p1r2:14', turn: 2 }], quote: 'k2tog' };
  const third = { ...place, repeats: [{ node: 'repeat:p1r2:14', turn: 3 }] };
  assert.equal(contradicts({ set: { native: place }, was: { native: '' } }, { native: sorted(place), removed: false }), false);
  assert.equal(contradicts({ set: { native: place }, was: { native: '' } }, { native: sorted(third), removed: false }), true);
  assert.equal(contradicts({ set: { native: place }, was: { native: third } }, { native: sorted(third), removed: false }), false);
  assert.equal(contradicts({ set: { native: place }, was: { native: '' } }, { native: { ...sorted(place), repeats: [] }, removed: false }), true);

  for (const [theirs, questions] of [[place, 0], [third, 1]]) {
    const server = new Server(), here = open(server);
    here.add('cue', { body: 'Row 2', position: 1 });
    await settle();
    const [row] = server.records.values();
    server.put('cue', row.id, { native: sorted(theirs) });   // another device, answered in the server's order
    here.change('cue', here.view().cues[0], { native: place, source: '', asset: '', page: 0, quote: '' });
    await settle();
    assert.equal(here.view().decisions.length, questions, JSON.stringify(theirs));
    if (!questions) assert.deepEqual(server.records.get(row.id).native, place);
    here.close();
  }
});

test('a step changed in two places: other fields go together, the same field is a question, and removing changes nothing else', async () => {
  const server = new Server(), here = open(server);
  here.add('cue', { body: 'Row 4', position: 1 });
  await settle();
  const [row] = server.records.values();
  server.put('cue', row.id, { label: 'Sleeve' });   // another device
  here.change('cue', here.view().cues[0], { ...PLACE });
  await settle();
  assert.deepEqual([server.records.get(row.id).label, server.records.get(row.id).source, here.view().decisions.length], ['Sleeve', 'text', 0]);
  server.put('cue', row.id, { body: 'Row 5' });
  here.change('cue', here.view().cues[0], { body: 'Row 6' });
  await settle();
  assert.deepEqual(here.view().decisions.map(item => [item.kind, item.reason]), [['cue', 'stale']]);
  await here.decide(row.id, 'theirs');
  await settle();
  here.change('cue', here.view().cues[0], { removed: true });
  await settle();
  assert.deepEqual([here.view().cues.length, server.records.get(row.id).removed, server.records.get(row.id).body], [0, true, 'Row 5']);
  here.close();
});

test('bookmarks wait on the device like every record, and after a restore are sent without a version', async t => {
  t.mock.timers.enable({ apis: ['setTimeout', 'setInterval'] });
  const server = new Server(), browser = new Browser();
  server.put('bookmark', 'mark-known', { name: 'Edging', position: 2, ...PLACE });
  const sync = open(server, browser);
  await settle();
  server.refuse = fail(undefined);
  sync.add('bookmark', { name: 'Chart', position: 1, ...PLACE });
  sync.change('bookmark', sync.view().bookmarks.find(mark => mark.name === 'Edging'), { name: 'Border' });
  await settle();
  assert.deepEqual([sync.view().bookmarks.map(mark => [mark.name, mark.waiting]), browser.state.changes.length], [[['Chart', true], ['Border', true]], 2]);
  sync.close();
  // The backup is from before the other one was renamed elsewhere.
  server.records.set('mark-known', { ...server.records.get('mark-known'), name: 'Trim' });
  server.refuse = null;
  browser.restored();
  const after = open(server, browser);
  await settle();
  // New ones are made once; one written before the restore knows no version there, so a different name is a question.
  assert.equal([...server.records.values()].filter(item => item.name === 'Chart').length, 1);
  assert.deepEqual(after.view().decisions.map(item => [item.kind, item.reason]), [['bookmark', 'stale']]);
  after.close();
});

// ── Records ──

test('a change shows at once, is sent once and keeps its id when the answer is lost', async t => {
  t.mock.timers.enable({ apis: ['setTimeout', 'setInterval'] });
  const server = new Server(), sync = open(server);
  server.lose = 1;
  sync.add('part', { name: 'Body', position: 1 });
  assert.deepEqual([names(sync), part(sync, 'Body').waiting], [['Body'], true]);
  await settle();
  assert.deepEqual([sync.view().problem, sync.view().waiting], ['retrying', 1]);
  t.mock.timers.tick(2_000); await settle();
  assert.deepEqual([server.records.size, server.revision, new Set(server.calls.map(call => call.op_id)).size, sync.view().waiting], [1, 1, 1, 0]);
  assert.equal(part(sync, 'Body').waiting, undefined);
  sync.close();
});

test('changes made without a connection go out in order, each on top of the one before, also from the next visit and two windows', async t => {
  t.mock.timers.enable({ apis: ['setTimeout', 'setInterval'] });
  const server = new Server(), browser = new Browser(), first = open(server, browser);
  server.refuse = fail(undefined);
  first.add('part', { name: 'Body', position: 1 });
  first.change('part', part(first, 'Body'), { done: true });
  first.change('part', part(first, 'Body'), { done: false });
  first.change('part', part(first, 'Body'), { done: true });
  first.change('part', part(first, 'Body'), { name: 'Body, blue' });
  await settle();
  first.close();
  assert.equal(browser.state.changes.length, 5);
  server.refuse = null;
  const second = open(server, browser), third = open(server, browser);
  await settle();
  const [row] = server.records.values();
  assert.deepEqual([row.name, row.done, row.version, server.records.size, server.ops.size], ['Body, blue', true, 5, 1, 5]);
  assert.deepEqual([browser.state.changes, names(second), names(third)], [[], ['Body, blue'], ['Body, blue']]);
  second.close(); third.close();
});

test('what did not change is not sent', async () => {
  const server = new Server();
  server.put('part', 'a', { name: 'Body', position: 1, done: true });
  const sync = open(server);
  sync.change('part', part(sync, 'Body'), { done: true });
  await settle();
  assert.equal(server.calls.length, 0);
});

test('changes to different fields go together, and the same field with another value is a question', async () => {
  const server = new Server();
  server.put('part', 'a', { name: 'Body', position: 1 });
  const sync = open(server), seen = part(sync, 'Body');
  server.put('part', 'a', { done: true });   // on the phone
  sync.change('part', seen, { name: 'Torso' });
  await settle();
  assert.deepEqual([server.records.get('a').name, server.records.get('a').done, sync.view().decisions.length], ['Torso', true, 0]);

  const again = part(sync, 'Torso');
  server.put('part', 'a', { name: 'Trunk' });
  sync.change('part', again, { name: 'Belly' });
  await settle();
  const [decision] = sync.view().decisions;
  assert.deepEqual([decision.reason, decision.mine.name, decision.theirs.name, server.records.get('a').name], ['stale', 'Belly', 'Trunk', 'Trunk']);
  const { length } = server.calls;
  sync.retry(); await settle();
  assert.equal(server.calls.length, length, 'an open question is not sent again');
  await sync.decide('a', 'mine'); await settle();
  assert.deepEqual([server.records.get('a').name, sync.view().decisions, sync.view().waiting], ['Belly', [], 0]);
});

test('choosing the other version gives up every later change to that record, and only those', async () => {
  const server = new Server();
  server.put('part', 'a', { name: 'Body', position: 1 });
  const sync = open(server), seen = part(sync, 'Body');
  server.put('part', 'a', { name: 'Trunk' });
  sync.change('part', seen, { name: 'Belly' });
  sync.change('part', seen, { done: true });
  sync.add('part', { name: 'Arm', position: 2 });
  await settle();
  assert.deepEqual([server.records.get('a').done, names(sync)], [false, ['Arm']].with(1, sync.view().parts.map(item => item.name)));
  assert.equal([...server.records.values()].some(row => row.name === 'Arm'), true, 'other records do not wait for the answer');
  assert.deepEqual([sync.view().decisions[0].mine.name, sync.view().decisions[0].mine.done], ['Belly', true]);
  await sync.decide('a', 'theirs'); await settle();
  sync.accept(server.state());
  assert.deepEqual([server.records.get('a').name, server.records.get('a').done, names(sync)], ['Trunk', false, ['Trunk', 'Arm']]);
});

test('both versions stay until the decision, also over a reload', async () => {
  const server = new Server(), browser = new Browser();
  server.put('reminder', 'r', { note: 'Buy wool', due_at: iso(NOON) });
  const sync = open(server, browser), [seen] = sync.view().reminders;
  server.put('reminder', 'r', { state: 'dismissed' });
  sync.change('reminder', seen, { state: 'done' });
  await settle(); sync.close();
  const later = open(server, browser);
  await settle();
  assert.deepEqual(later.view().decisions.map(item => [item.mine.state, item.theirs.state]), [['done', 'dismissed']]);
  assert.equal(server.records.get('r').state, 'dismissed');
});

test('a record that is gone can be made again, and removing it twice is no question', async () => {
  const server = new Server();
  server.put('part', 'a', { name: 'Body', position: 1 });
  server.put('part', 'b', { name: 'Arm', position: 2 });
  const sync = open(server), [body, arm] = sync.view().parts;
  server.records.clear();
  sync.change('part', body, { done: true });
  sync.change('part', arm, { removed: true });
  await settle();
  assert.deepEqual(sync.view().decisions.map(item => [item.reason, item.mine.name, item.theirs]), [['record_missing', 'Body', null]]);
  await sync.decide('a', 'mine'); await settle();
  assert.deepEqual([...server.records.values()].map(row => [row.id, row.name, row.done]), [['a', 'Body', true]]);
});

test('removed elsewhere and changed here: the person decides, and can bring it back', async () => {
  const server = new Server();
  server.put('part', 'a', { name: 'Body', position: 1 });
  const sync = open(server), seen = part(sync, 'Body');
  server.put('part', 'a', { removed: true });
  assert.equal(contradicts({ set: { done: true }, was: { done: false } }, server.records.get('a')), true);
  sync.change('part', seen, { done: true });
  await settle();
  assert.equal(sync.view().decisions[0].theirs.removed, true);
  assert.equal(sync.view().decisions[0].mine.removed, false, 'it says what keeping it does');
  await sync.decide('a', 'mine'); await settle();
  assert.deepEqual([server.records.get('a').removed, server.records.get('a').done], [false, true]);
});

test('a refused change waits, and correcting the record takes it in under a new id', async () => {
  const server = new Server(), sync = open(server);
  server.refuse = fail(422, 'work_in_future');
  const record = sync.add('work', { started_at: iso(NOON), ended_at: iso(NOON + HOUR), source: 'typed' });
  await settle();
  const [{ reason, mine }] = sync.view().decisions;
  assert.equal(reason, 'work_in_future');
  server.refuse = null;
  sync.change('work', { id: record, version: 0, ...mine }, { ended_at: iso(NOON + MINUTE) });
  await settle();
  assert.deepEqual([server.records.get(record).ended_at, sync.view().decisions, new Set(server.calls.map(call => call.op_id)).size], [iso(NOON + MINUTE), [], 2]);
});

test('storage that refuses: the change stays on the screen, is called unstored, and is not sent until it is stored', async t => {
  t.mock.timers.enable({ apis: ['setTimeout', 'setInterval'] });
  const server = new Server(), browser = new Browser(), sync = open(server, browser);
  await settle();
  browser.broken = 'full';
  sync.add('part', { name: 'Body', position: 1 });
  await settle();
  assert.deepEqual([names(sync), sync.view().unstored, sync.view().storage, server.calls.length], [['Body'], true, 'full', 0]);
  t.mock.timers.tick(5_000); await settle();
  assert.equal(server.calls.length, 0);
  browser.broken = null;
  t.mock.timers.tick(5_000); await settle();
  assert.deepEqual([server.records.size, sync.view().unstored, sync.view().waiting, sync.view().storage], [1, false, 0, null]);

  // Stored, sent and answered, but the answer cannot be noted down: asked again now and then, and it counts once.
  const { send } = server;
  let first = true;
  server.send = async change => { const answer = await send(change); if (first) browser.broken = 'failed'; first = false; return answer; };
  const other = open(server, browser);
  other.add('part', { name: 'Arm', position: 2 });
  await settle();
  const { length } = server.calls;
  t.mock.timers.tick(1_000); await settle();
  assert.equal(server.calls.length, length);
  browser.broken = null;
  t.mock.timers.tick(5_000); await settle();
  assert.deepEqual([server.records.size, browser.state.changes], [2, []]);
  sync.close(); other.close();
});

test('after a restore the same fields go through, other ones are asked about, and new records are made once', async () => {
  const server = new Server(), browser = new Browser();
  server.put('part', 'a', { name: 'Body', position: 1 });
  server.put('part', 'b', { name: 'Arm', position: 2 });
  for (let i = 0; i < 5; i += 1) server.put('part', 'b', { position: 2 + i });
  const sync = open(server, browser);
  const [body, arm] = sync.view().parts;
  server.refuse = fail(undefined);
  sync.change('part', body, { done: true });
  sync.change('part', arm, { name: 'Left arm' });
  const made = sync.add('part', { name: 'Leg', position: 9 });
  await settle();
  // The backup is from a time when the second one had another name and fewer versions.
  server.records = new Map([['a', { ...server.records.get('a') }], ['b', { ...server.records.get('b'), name: 'Sleeve', version: 2 }]]);
  server.revision = 1; server.refuse = null;
  browser.restored(); browser.windows.forEach(window => { window.library = browser.library; });
  sync.renew(); await settle();
  assert.deepEqual([server.records.get('a').done, server.records.get('b').name, server.records.get(made).name], [true, 'Sleeve', 'Leg']);
  assert.deepEqual(sync.view().decisions.map(item => [item.mine.name, item.theirs.name]), [['Left arm', 'Sleeve']]);
  assert.equal(sync.view().records.revision < 5, true, 'the lower number of the restored library counts');
});

test('only one window sends, and the other one learns the result', async () => {
  const server = new Server(), browser = new Browser();
  const one = open(server, browser), other = open(server, browser);
  one.add('part', { name: 'Body', position: 1 });
  await settle();
  assert.deepEqual([names(other), other.view().waiting, server.records.size, browser.kept.parts.length], [['Body'], 0, 1, 1]);
});

test('what waits for an answer is not shown as if it had been done', () => {
  const records = { parts: [{ id: 'a', version: 2, name: 'Trunk', done: false, position: 1, removed: false }] };
  const change = { id: '1', kind: 'part', record: 'a', set: { name: 'Belly' }, was: { name: 'Body' }, full: {}, base: 1, order: 1 };
  assert.deepEqual(projectRecords(records, [change]).parts.map(item => [item.name, item.waiting]), [['Belly', true]]);
  assert.deepEqual(projectRecords(records, [{ ...change, refused: 'stale' }]).parts.map(item => [item.name, item.waiting]), [['Trunk', undefined]]);
});

// ── The timer ──

const at = (wall, mono = wall, offset = null) => ({ wall: NOON + wall, mono: 1_000 + mono, offset });

test('a run is only trusted when nobody can doubt it', () => {
  const run = begin('r', at(0)), far = { ...begin('r', at(0, 0, 100)) };
  const ask = (now, before, heard = false, of = run) => judge(of, now, before, heard);
  assert.equal(ask(at(15_000), at(0)), null);
  // Seen all along, however long, until it gets absurd.
  assert.equal(ask(at(11 * HOUR), at(11 * HOUR - 15_000)), null);
  assert.equal(ask(at(12 * HOUR + 1), at(12 * HOUR - 15_000)), 'long');
  // The clock went on without the window: asleep, or changed.
  assert.equal(ask(at(HOUR, 15_000), at(0)), 'clock');
  assert.equal(ask(at(-HOUR, 15_000), at(0)), 'clock');
  assert.equal(ask(at(HOUR, 15_000, 0), at(0, 0, 0), true, far), null, 'the server says that it is really that late');
  assert.equal(ask(at(HOUR, 15_000, 0), at(0, 0, 0), false, far), 'clock', 'what it said earlier says nothing about now');
  assert.equal(ask(at(HOUR, 15_000, -HOUR), at(0, 0, 0), true, far), 'clock');
  assert.equal(ask(at(HOUR, 15_000, 0), at(0), true), 'clock', 'nobody knows what the clock said before');
  // A window that was not there.
  const seen = { ...run, seen: NOON + HOUR };
  assert.equal(ask(at(HOUR + 4 * MINUTE), null, false, seen), null);
  assert.equal(ask(at(HOUR + 6 * MINUTE), null, false, seen), 'closed');
  assert.equal(ask(at(HOUR - 2 * MINUTE), null, false, seen), 'clock');
  assert.equal(ask(at(MINUTE, MINUTE, 2 * HOUR), null, false, far), 'clock');
  assert.equal(ask(at(99 * HOUR), null, false, { ...run, state: 'paused' }), null);
});

test('times are by the server when this device is wrong, also when that turns out later', () => {
  assert.equal(timeOf(at(0, 0, 3_000)), NOON);
  assert.equal(timeOf(at(0, 0, HOUR)), NOON + HOUR);
  const run = begin('r', at(0));
  assert.deepEqual([timeOf(at(MINUTE, MINUTE, HOUR), run) - aligned(run, at(0, 0, HOUR)).started], [MINUTE], 'an hour of error is no hour of work');
  assert.equal(aligned(aligned(run, at(0, 0, HOUR)), at(0, 0, 2 * HOUR)).started, NOON + HOUR);
  assert.equal(timeOf(at(0), { ...run, offset: HOUR }), NOON + HOUR, 'offline, the last thing known holds');
});

test('there is never negative, invented or endless time to confirm', () => {
  const run = { ...begin('r', at(0)), seen: NOON + HOUR };
  assert.deepEqual([canContinue(review(run, 'closed'), at(3 * HOUR)), canUseSeen(run)], [true, true]);
  assert.equal(canContinue(review(run, 'clock'), at(-HOUR)), false);
  assert.equal(canContinue(review(run, 'closed'), at(30 * HOUR)), false);
  for (const reason of ['long', 'signed_out', 'restored']) assert.equal(canContinue(review(run, reason), at(3 * HOUR)), false);
  assert.deepEqual([stretch(run, NOON + 999), stretch(run, NOON - HOUR), stretch(run, NOON + 1_000)?.ended_at], [null, null, '2026-12-01T12:00:01.000Z']);
});

function timed(t, { server = new Server(), browser = new Browser(), device = new Device() } = {}) {
  t.mock.timers.enable({ apis: ['setTimeout', 'setInterval'] });
  const pass = async (ms, how) => {
    for (let left = ms; left > 0; left -= 15_000) { device.pass(Math.min(15_000, left), how); t.mock.timers.tick(Math.min(15_000, left)); await settle(); }
  };
  return { server, browser, device, pass, window: () => open(server, browser, device) };
}
const worked = server => [...server.records.values()].map(row => [row.started_at.slice(11, 19), row.ended_at.slice(11, 19)]);

test('start, pause, go on and stop make one record for each stretch', async t => {
  const { server, browser, device, pass, window } = timed(t), sync = window();
  await settle();
  assert.equal(await sync.begin(), true);
  await pass(10 * MINUTE);
  assert.deepEqual([sync.elapsed(), sync.view().run.state, server.records.size], [10 * MINUTE, 'running', 0]);
  assert.equal(await sync.pause(), true); await settle();
  await pass(HOUR);
  assert.deepEqual([sync.elapsed(), sync.view().run.state], [0, 'paused']);
  await sync.begin(); await pass(5 * MINUTE); await sync.stop(); await settle();
  assert.deepEqual([worked(server), sync.view().run, browser.state.run], [[['12:00:00', '12:10:00'], ['13:10:00', '13:15:00']], null, null]);
  await sync.begin(); device.pass(500); await sync.stop(); await settle();
  assert.equal(server.records.size, 2, 'a slip of the finger is no work');
});

test('two windows have one timer, and stopping it in both counts once', async t => {
  const { server, pass, window } = timed(t), one = window(), other = window();
  await settle();
  await Promise.all([one.begin(), other.begin()]); await settle();
  assert.equal(one.view().run.id, other.view().run.id);
  await pass(10 * MINUTE);
  assert.equal(other.elapsed(), 10 * MINUTE);
  await Promise.all([one.stop(), other.stop()]); await settle();
  assert.deepEqual([worked(server), server.ops.size, one.view().run, other.view().run], [[['12:00:00', '12:10:00']], 1, null, null]);
});

test('a short reload goes on, a closed window asks, and each answer means what it says', async t => {
  for (const [answer, expected] of [['seen', [['12:00:00', '12:10:00']]], ['nothing', []], ['all', [['12:00:00', '14:20:00']]],
    [{ started_at: iso(NOON), ended_at: iso(NOON + HOUR) }, [['12:00:00', '13:00:00']]]]) {
    const { server, browser, device, pass, window } = timed(t);
    let sync = window();
    await settle(); await sync.begin(); await pass(9 * MINUTE); sync.close();
    device.pass(MINUTE); sync = window(); await settle();
    assert.equal(sync.view().run.state, 'running');
    sync.close();
    device.pass(2 * HOUR); sync = window(); await settle();
    assert.deepEqual([sync.view().run.state, sync.view().run.reason, sync.elapsed()], ['review', 'closed', 0]);
    await sync.stop(); await sync.begin(); await settle();
    assert.deepEqual([sync.view().run.state, server.records.size], ['review', 0], 'only an answer ends the question');
    await sync.settle(answer); await settle();
    if (answer === 'all') { await pass(10 * MINUTE); await sync.stop(); await settle(); }
    assert.deepEqual([worked(server), browser.state.run], [expected, null]);
    sync.close(); t.mock.timers.reset();
  }
});

test('a device that slept goes on when the server confirms the time, after a moment for the connection', async t => {
  const { server, device, pass, window } = timed(t), sync = window();
  device.offset = 0;
  await settle(); await sync.begin(); await pass(MINUTE);
  server.refuse = fail(undefined);
  await pass(40 * MINUTE, { asleep: true });   // many ticks in this test, one jump on a real device
  assert.equal(sync.view().run.state, 'review', 'nobody could confirm it');
  await sync.settle('all');
  server.refuse = null;
  device.pass(40 * MINUTE, { asleep: true }); t.mock.timers.tick(15_000); await settle();
  assert.deepEqual([sync.view().run.state, sync.elapsed() >= 81 * MINUTE], ['running', true]);
  server.refuse = fail(undefined);
  device.pass(40 * MINUTE, { asleep: true }); t.mock.timers.tick(15_000); await settle();
  assert.equal(sync.view().run.state, 'running', 'the connection may need a moment');
  server.refuse = null; t.mock.timers.tick(15_000); await settle();
  assert.equal(sync.view().run.state, 'running');
});

test('a changed clock is a question, forward and backward, and no time is invented', async t => {
  for (const change of [3 * HOUR, -3 * HOUR]) {
    const { server, device, pass, window } = timed(t), sync = window();
    device.offset = 0;
    await settle(); await sync.begin(); await pass(10 * MINUTE);
    device.set(change); await pass(15_000);
    assert.deepEqual([sync.view().run.state, sync.view().run.reason], ['review', 'clock']);
    assert.equal(timeOf(device.read(), sync.view().run) - sync.view().run.started, 10 * MINUTE + 15_000, 'the server knows the real time');
    await sync.settle('all'); await pass(MINUTE); await sync.stop(); await settle();
    assert.deepEqual(worked(server), [['12:00:00', '12:11:15']]);
    sync.close(); t.mock.timers.reset();
  }
});

test('the end of the sign-in pauses and keeps the work, and nothing starts again by itself', async t => {
  const { server, browser, pass, window } = timed(t), sync = window();
  await settle(); await sync.begin(); await pass(10 * MINUTE);
  server.refuse = fail(401);
  sync.visitEnded(); await settle();
  assert.deepEqual([sync.view().run.state, sync.view().run.reason, browser.state.changes.length, server.records.size], ['paused', 'signed_out', 1, 0]);
  await pass(HOUR);
  server.refuse = null; sync.retry(); await settle();
  assert.deepEqual([worked(server), sync.view().run.state], [[['12:00:00', '12:10:00']], 'paused']);
});

test('the storage may stop the run before the window hears of the end: what the window saw still counts, and no more', async t => {
  for (const [unseen, expected] of [[10_000, ['paused', 1]], [2 * HOUR, ['review', 0]]]) {
    const { server, browser, device, pass, window } = timed(t), sync = window();
    await settle(); await sync.begin(); await pass(10 * MINUTE);
    server.refuse = fail(401);
    device.pass(unseen);
    browser.state.run = review(browser.state.run, 'signed_out');
    sync.visitEnded(); await settle();
    assert.deepEqual([sync.view().run.state, browser.state.changes.length], expected);
    // A window that has not watched it leaves the question alone.
    const other = window();
    await settle(); other.visitEnded(); await settle();
    assert.equal(browser.state.changes.length, expected[1]);
    sync.close(); other.close(); t.mock.timers.reset();
  }
});

test('stopping ends the run on the screen, not one that another window began since', async t => {
  const { server, browser, device, pass, window } = timed(t), sync = window(), other = window();
  await settle(); await sync.begin(); await pass(MINUTE);
  browser.windows[0].listener = () => {};   // the news has not arrived here
  await other.stop(); await other.begin(); device.pass(5_000);
  await sync.stop(); await settle();
  assert.deepEqual([browser.state.run.state, sync.view().run.id, worked(server).length], ['running', browser.state.run.id, 1]);
  await sync.stop(); await settle();
  assert.deepEqual([browser.state.run, worked(server).length], [null, 2]);
});

test('a restored library never continues a run', async t => {
  const { browser, pass, window } = timed(t), sync = window();
  await settle(); await sync.begin(); await pass(MINUTE);
  browser.restored(); browser.windows.forEach(item => { item.library = browser.library; });
  sync.renew(); await settle();
  assert.deepEqual([sync.view().run.state, sync.view().run.reason, canContinue(sync.view().run, at(MINUTE))], ['review', 'restored', false]);
});

test('a timer that cannot be stored does not start, and one that cannot be stopped says so and runs on', async t => {
  const { server, browser, pass, window } = timed(t), sync = window();
  await settle();
  browser.broken = 'full';
  assert.deepEqual([await sync.begin(), sync.view().run], [false, null]);
  browser.broken = null;
  await sync.begin(); await pass(MINUTE);
  browser.broken = 'full';
  assert.equal(await sync.stop(), false);
  assert.deepEqual([sync.view().run.state, server.records.size], ['running', 0]);
  browser.broken = null;
  await pass(MINUTE); assert.equal(await sync.stop(), true); await settle();
  assert.deepEqual(worked(server), [['12:00:00', '12:02:00']]);
});

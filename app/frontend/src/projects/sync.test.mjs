import test from 'node:test';
import assert from 'node:assert/strict';
import { CounterSync, DraftSync, projectCounter, projectPrefix, readLegacy, same, saveStatus, withoutBase } from './sync.ts';

/** Records with nothing to do. */
const still = { waiting: 0, decisions: [], run: null, problem: null, unstored: false, storage: null };

/** What one browser has stored for one project, shared by its windows. Behaves like offline/store.ts. */
class Browser {
  library = 1; changes = new Map(); drafts = new Map(); windows = []; broken = null; readOnly = null; kept = {};
  get size() { return this.changes.size + this.drafts.size; }

  open() {
    const name = `window-${this.windows.length}`;
    const store = { window: name, library: this.library, listener: () => {} };
    this.windows.push(store);
    const run = async (work, message) => {
      const { library } = store;   // what the window knew when it asked
      await null;
      const problem = this.broken ?? (message && this.readOnly);
      if (problem) throw Object.assign(new Error('storage'), { problem });
      const result = structuredClone(work(library === this.library));
      if (message) for (const other of this.windows) if (other !== store) queueMicrotask(() => other.listener(structuredClone(message)));
      return result;
    };
    const follow = server => { Object.assign(this.kept, server); };
    return Object.assign(store, {
      changes: () => run(() => [...this.changes.values()]),
      addChanges: changes => run(() => changes.map(change => {
        if (!this.changes.has(change.id)) {
          const order = Math.max(0, ...[...this.changes.values()].map(row => row.order)) + 1;
          this.changes.set(change.id, structuredClone({ ...change, order }));
        }
        return this.changes.get(change.id).order;
      }), { topic: 'changes' }),
      editChange: (id, edit, server) => run(() => {
        const row = this.changes.get(id), next = row ? edit(structuredClone(row)) : null;
        if (next) this.changes.set(id, structuredClone(next)); else this.changes.delete(id);
        follow(server);
        return next;
      }, { topic: 'changes', server }),
      draft: key => run(same => { const row = this.drafts.get(key) ?? null; return row && !same ? withoutBase(row) : row; }),
      editDraft: (key, edit, server) => run(same => {
        const row = this.drafts.get(key) ?? null, edited = edit(structuredClone(row)), next = edited && !same ? withoutBase(edited) : edited;
        if (next === null) this.drafts.delete(key); else if (next) this.drafts.set(key, structuredClone(next));
        follow(server);
        return next === undefined ? row : next;
      }, { topic: key, server }),
      watch: listener => { store.listener = listener; return () => { store.listener = () => {}; }; },
    });
  }
}

const fail = (status, code, current) => Object.assign(new Error(code ?? String(status)), { status, code, current });
const settle = async () => { for (let i = 0; i < 1500; i += 1) await Promise.resolve(); };
const alone = async (_name, work) => { await work(); return true; };

/** Counts like the real service: one row per event id, undo and redo by reference. */
class Server {
  value = 0; revision = 0; seen = new Map(); applied = []; undone = []; calls = []; lose = 0; refuse = null; gate = null;

  state() {
    return { revision: this.revision, items: [{
      key: 'row', label: '', value: this.value, undo: this.applied.at(-1)?.id ?? null, redo: this.undone.at(-1)?.id ?? null,
      history: { undo: this.applied.toReversed(), redo: this.undone.toReversed() },
    }] };
  }

  send = async change => {
    this.calls.push(change);
    if (this.gate) await this.gate;
    if (this.refuse) throw this.refuse;
    if (!this.seen.has(change.event_id)) {
      if (change.kind === 'delta') {
        if (this.value + change.delta < 0) throw fail(409, 'out_of_range', this.state());
        this.value += change.delta;
        this.applied.push({ id: change.event_id, delta: change.delta });
        this.undone = [];
      } else {
        const [from, to, sign] = change.kind === 'undo' ? [this.applied, this.undone, -1] : [this.undone, this.applied, 1];
        if (from.at(-1)?.id !== change.target_event_id) throw fail(409, `not_${change.kind}able`, this.state());
        const item = from.pop();
        to.push(item);
        this.value += sign * item.delta;
      }
      this.seen.set(change.event_id, true);
      this.revision += 1;
    }
    if (this.lose > 0) { this.lose -= 1; throw fail(undefined); }   // counted, but the answer never arrives
    return { replayed: false, applied_revision: this.revision, counters: this.state() };
  };
}

let ids = 0;
const prefix = projectPrefix('ana', 'p1');
function counters(server, browser = new Browser(), start = true, exclusive = alone) {
  const sync = new CounterSync(prefix, {
    store: browser.open(), exclusive, send: server.send, load: async () => server.state(), newId: () => `event-${ids += 1}`,
  });
  if (start) sync.accept(server.state());
  return sync;
}

test('rapid clicks show at once and each is sent exactly once, in order', async () => {
  const server = new Server(), sync = counters(server);
  for (let i = 0; i < 25; i += 1) sync.count('row', 1);
  sync.count('row', -5);
  assert.equal(sync.view().values.row, 20);
  assert.equal(sync.view().waiting, 26);
  await settle(); await settle(); await settle();
  assert.equal(server.value, 20);
  assert.equal(server.calls.length, 26);
  assert.deepEqual([sync.view().values.row, sync.view().waiting], [20, 0]);
});

test('a lost answer is retried with the same id and counts once', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const server = new Server(), sync = counters(server);
  server.lose = 2;
  sync.count('row', 1);
  await settle();
  assert.deepEqual([sync.view().problem, sync.view().waiting, sync.view().values.row], ['retrying', 1, 1]);
  sync.count('row', 1);   // clicking on does not bypass the planned retry
  assert.equal(server.calls.length, 1);
  t.mock.timers.tick(2_000); await settle();
  assert.equal(sync.view().problem, 'retrying');
  t.mock.timers.tick(5_000); await settle();
  assert.deepEqual([server.value, sync.view().values.row, sync.view().waiting, sync.view().problem], [2, 2, 0, null]);
  assert.equal(new Set(server.calls.map(call => call.event_id)).size, 2);
  sync.close();
});

test('clicks survive a reload and are finished by the next visit, even from two windows', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const server = new Server(), browser = new Browser(), first = counters(server, browser);
  server.lose = 1;   // the first click is counted, its answer is lost
  first.count('row', 1); first.count('row', 1); first.undo('row');
  await settle();
  first.close();
  assert.equal(browser.size, 3);
  const second = counters(server, browser, false), third = counters(server, browser, false);
  second.accept(server.state()); third.accept(server.state());
  await settle(); await settle();
  assert.deepEqual([server.value, server.revision], [1, 3]);
  assert.deepEqual([second.view().waiting, third.view().waiting, browser.size], [0, 0, 0]);
  assert.deepEqual([second.view().values.row, third.view().values.row], [1, 1]);
  second.close(); third.close();
});

test('every click is stored before it is sent', async () => {
  const server = new Server(), browser = new Browser(), sync = counters(server, browser);
  const { send } = server;
  server.send = null;
  sync.close();
  const order = [];
  const watched = new CounterSync(prefix, {
    store: browser.open(), exclusive: alone, load: async () => server.state(), newId: () => `event-${ids += 1}`,
    send: change => { order.push(browser.changes.has(change.event_id)); return send(change); },
  });
  watched.accept(server.state());
  watched.count('row', 1); watched.count('row', 1); watched.undo('row');
  await settle();
  assert.deepEqual(order, [true, true, true]);
});

test('without a connection undo and redo work on earlier and on new clicks, through a reload', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const server = new Server(), browser = new Browser(), before = counters(server, browser);
  before.count('row', 3); before.count('row', 4);
  await settle();
  before.close();
  server.refuse = fail(undefined);
  const offline = counters(server, browser, false);
  offline.restore(server.state());
  offline.undo('row'); offline.undo('row');
  assert.deepEqual([offline.view().values.row, offline.view().canUndo.row], [0, false]);
  offline.redo('row');
  offline.count('row', 10);
  assert.deepEqual([offline.view().values.row, offline.view().canRedo.row], [13, false]);
  offline.undo('row'); offline.redo('row');
  await settle();
  offline.close();
  const again = counters(server, browser, false);
  await again.ready;
  again.restore(server.state());
  assert.deepEqual([again.view().values.row, again.view().waiting], [13, 6]);
  server.refuse = null;
  again.retry();
  await settle();
  assert.deepEqual([server.value, again.view().values.row, again.view().waiting, browser.size], [13, 13, 0, 0]);
  assert.equal(server.seen.size, 8);
});

test('a click the server already knows is not shown twice', async () => {
  const server = new Server(), browser = new Browser(), sync = counters(server, browser);
  server.lose = 99;
  sync.count('row', 5); sync.undo('row'); sync.redo('row');
  await settle();
  sync.close();
  const { items: [item] } = server.state();
  assert.equal(item.value, 5);
  const [first, undo, redo] = [...browser.changes.values()];
  assert.equal(projectCounter(item, [first, undo, redo]).value, 5);
  assert.equal(projectCounter({ ...item, value: 0, history: { undo: [], redo: [{ id: first.id, delta: 5 }] } }, [first, undo]).value, 0);
});

test('two windows show one queue and send it once', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const server = new Server(), browser = new Browser();
  let held = false;
  const exclusive = async (_name, work) => { if (held) return false; held = true; try { await work(); } finally { held = false; } return true; };
  const one = counters(server, browser, true, exclusive), two = counters(server, browser, true, exclusive);
  one.count('row', 1); two.count('row', 10); one.count('row', 100);
  await settle();
  t.mock.timers.tick(3_000); await settle();
  assert.deepEqual([server.value, server.seen.size, server.calls.length], [111, 3, 3]);
  assert.deepEqual([one.view().values.row, two.view().values.row, browser.size], [111, 111, 0]);
  two.undo('row');
  await settle();
  assert.deepEqual([one.view().values.row, two.view().values.row], [server.value, server.value]);
  one.close(); two.close();
});

test('a queue from an earlier version, without undo targets, keeps its order and ids', async () => {
  const server = new Server(), browser = new Browser();
  await browser.open().addChanges([
    { id: 'old-click-1', kind: 'delta', counter: 'row', delta: 4, order: 1 },
    { id: 'old-undo-01', kind: 'undo', counter: 'row', order: 2 },
    { id: 'old-redo-01', kind: 'redo', counter: 'row', order: 3 },
    { id: 'old-redo-02', kind: 'redo', counter: 'row', order: 4 },   // nothing left to redo
  ]);
  const sync = counters(server, browser);
  await settle();
  assert.deepEqual(server.calls.map(call => call.event_id), ['old-click-1', 'old-undo-01', 'old-redo-01']);
  assert.deepEqual([server.value, sync.view().waiting, browser.size], [4, 0, 0]);
});

test('undo and redo wait for earlier clicks and then name the right change', async () => {
  const server = new Server(), sync = counters(server);
  sync.count('row', 3); sync.count('row', 4); sync.undo('row'); sync.undo('row'); sync.redo('row');
  assert.equal(sync.view().canUndo.row, true);
  await settle();
  assert.equal(server.value, 3);
  assert.deepEqual([sync.view().values.row, sync.view().canRedo.row], [3, true]);
  sync.undo('row'); sync.undo('row');   // only one change is left to undo
  await settle();
  assert.deepEqual([server.value, sync.view().canUndo.row, sync.view().waiting], [0, false, 0]);
});

test('a refused click is kept for a decision and does not block the next one', async () => {
  const server = new Server(), browser = new Browser(), sync = counters(server, browser);
  sync.count('row', 2);
  await settle();
  server.value = 0; server.revision += 1;   // another device took the stitches off
  sync.count('row', -2);
  sync.count('row', 1);
  await settle();
  assert.deepEqual([sync.view().refused.map(change => [change.delta, change.refused]), sync.view().values.row], [[[-2, 'out_of_range']], 1]);
  sync.close();
  const again = counters(server, browser);
  await settle();
  assert.deepEqual([again.view().refused.length, again.view().waiting, again.view().values.row], [1, 0, 1]);
  again.count('row', 5);
  await settle();
  again.retryRefused();
  await settle();
  assert.deepEqual([server.value, again.view().refused.length, browser.size], [4, 0, 0]);
  again.count('row', -5);   // below zero is stopped before it is sent
  assert.equal(again.view().waiting, 0);
  server.value = 0;
  again.accept({ ...server.state(), revision: server.revision });
  server.refuse = fail(409, 'project_ended');
  again.count('row', 1);
  await settle();
  assert.equal(again.view().refused.length, 1);
  again.dropRefused();
  await settle();
  assert.deepEqual([again.view().refused.length, browser.size], [0, 0]);
});

test('an older answer never replaces a newer one', async () => {
  const server = new Server(), sync = counters(server), old = server.state();
  sync.count('row', 1);
  await settle();
  sync.accept(old);
  assert.equal(sync.view().values.row, 1);
});

test('signing out keeps clicks for their owner and stops sending', async () => {
  const server = new Server(), browser = new Browser(), sync = counters(server, browser);
  server.refuse = fail(401, 'http_401');
  sync.count('row', 1);
  await settle();
  assert.equal(sync.view().problem, 'signed_out');
  sync.close();
  server.refuse = null;
  sync.retry();
  await settle();
  assert.equal(server.value, 0);
  const back = counters(server, browser);
  await settle();
  assert.deepEqual([server.value, back.view().values.row], [1, 1]);
});

test('closing while a request is on its way keeps the click', async () => {
  const server = new Server(), browser = new Browser(), sync = counters(server, browser);
  let open;
  server.gate = new Promise(resolve => { open = resolve; });
  server.refuse = fail(404, 'project_not_found');   // the next person's session cannot see the project
  sync.count('row', 1);
  sync.close();
  open();
  await settle();
  assert.equal(browser.size, 1);
});

// ── notes ──

class Notes {
  body = 'start'; revision = 1; calls = []; failure = null; gate = null;
  save = async (base, body) => {
    this.calls.push([base, body]);
    if (this.gate) await this.gate;
    if (this.failure) throw this.failure;
    if (base !== this.revision) throw fail(409, 'stale', this.current());
    this.body = body; this.revision += 1;
    return this.current();
  };
  current() { return { value: this.body, revision: this.revision }; }
}
function notes(server, browser = new Browser(), start = true, exclusive = alone) {
  const sync = new DraftSync(prefix, 'notes', {
    store: browser.open(), exclusive, save: server.save, read: current => current, newId: () => `text-${ids += 1}`,
    combine: (one, other) => `${one}\n\n${other}`, delay: 800,
  });
  if (start) sync.accept(server.current());
  return sync;
}

test('typing is saved after a pause, and text typed during a save follows it', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const server = new Notes(), sync = notes(server);
  sync.edit('a'); sync.edit('ab');
  assert.equal(server.calls.length, 0);
  let open;
  server.gate = new Promise(resolve => { open = resolve; });
  t.mock.timers.tick(800); await settle();
  sync.edit('abc');
  open(); await settle();
  assert.deepEqual(server.calls, [[1, 'ab'], [2, 'abc']]);
  assert.deepEqual([server.body, sync.view().value, sync.view().state], ['abc', 'abc', 'saved']);
});

test('a conflict keeps both versions until the person chooses', async () => {
  for (const [choice, expected] of [['mine', 'mine'], ['theirs', 'theirs'], ['both', 'both']]) {
    const server = new Notes(), sync = notes(server);
    await settle();
    server.body = 'theirs'; server.revision = 5;
    sync.edit('mine'); sync.retry();
    await settle();
    assert.deepEqual([sync.view().state, sync.view().value, sync.view().theirs], ['conflict', 'mine', 'theirs']);
    sync.retry();
    await settle();
    assert.equal(server.calls.length, 1, 'nothing is sent while the question is open');
    sync.resolve(choice);
    await settle();
    assert.deepEqual([server.body, sync.view().value, sync.view().state], [expected, expected, 'saved']);
  }
});

test('an unsaved draft returns after a reload and is checked against the server', async () => {
  const server = new Notes(), browser = new Browser(), first = notes(server, browser);
  server.failure = fail(undefined);
  first.edit('draft'); first.retry();
  await settle();
  assert.equal(first.view().problem, 'retrying');
  first.close();
  server.failure = null;
  const again = notes(server, browser);
  await settle();
  assert.deepEqual([server.body, again.view().state, browser.size], ['draft', 'saved', 0]);

  server.failure = fail(undefined);
  again.edit('second draft'); again.retry();
  await settle();
  again.close();
  server.failure = null; server.body = 'from the tablet'; server.revision += 1;
  const third = notes(server, browser);
  await settle();
  assert.deepEqual([third.view().state, third.view().value, third.view().theirs], ['conflict', 'second draft', 'from the tablet']);
});

test('a save whose answer was lost is recognised as saved', async () => {
  const server = new Notes(), sync = notes(server);
  await settle();
  sync.edit('same');
  server.body = 'same'; server.revision = 2;
  sync.retry();
  await settle();
  assert.deepEqual([sync.view().state, sync.view().theirs], ['saved', undefined]);
});

test('refused text stays visible and stored', async () => {
  const server = new Notes(), browser = new Browser(), sync = notes(server, browser);
  server.failure = fail(400, 'invalid_request');
  sync.edit('too long'); sync.retry();
  await settle();
  assert.deepEqual([sync.view().rejected, sync.view().value, browser.size], ['invalid_request', 'too long', 1]);
});

test('a refusal ends when the next attempt is accepted, or when the server already has the text', async () => {
  const server = new Notes(), sync = notes(server);
  server.failure = fail(400, 'invalid_request');
  sync.edit('refused'); sync.retry();
  await settle();
  server.failure = null;
  sync.retry();
  await settle();
  assert.deepEqual([sync.view().state, sync.view().rejected, server.body], ['saved', null, 'refused']);
});

test('an answer after a lost connection ends the connection problem, even when it is a refusal', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  for (const answer of ['refused', 'conflict', 'already saved']) {
    const server = new Notes(), sync = notes(server);
    server.failure = fail(undefined);
    sync.edit('mine'); sync.retry();
    await settle();
    assert.equal(sync.view().problem, 'retrying');
    server.failure = answer === 'refused' ? fail(400, 'invalid_request') : null;
    if (answer !== 'refused') { server.body = answer === 'conflict' ? 'theirs' : 'mine'; server.revision += 1; }
    t.mock.timers.tick(60_000); await settle();
    const { problem, rejected, state } = sync.view();
    assert.deepEqual([problem, rejected, state], {
      refused: [null, 'invalid_request', 'saving'], conflict: [null, null, 'conflict'], 'already saved': [null, null, 'saved'],
    }[answer]);
    if (answer !== 'refused') continue;
    server.failure = null;
    sync.edit('shorter');
    t.mock.timers.tick(800); await settle();
    assert.equal(server.body, 'shorter', 'later typing is still sent');
  }
  const server = new Server(), sync = counters(server);
  server.refuse = fail(undefined);
  sync.count('row', 1);
  await settle();
  server.refuse = fail(409, 'project_ended');
  t.mock.timers.tick(60_000); await settle();
  assert.deepEqual([sync.view().problem, sync.view().refused[0].refused, sync.view().waiting], [null, 'project_ended', 0]);
});

test('an answer that was lost before more typing is not mistaken for another device', async () => {
  const server = new Notes(), browser = new Browser(), sync = notes(server, browser);
  const { save } = server;
  await settle();
  sync.close();
  const losing = new DraftSync(prefix, 'notes', {
    store: browser.open(), exclusive: alone, read: current => current, newId: () => `text-${ids += 1}`, combine: () => 'both', delay: 800,
    save: async (base, body) => { await save(base, body); throw fail(undefined); },
  });
  losing.accept(server.current());
  await settle();
  losing.edit('first'); losing.retry();
  await settle();
  assert.equal(server.body, 'first');
  losing.edit('first and second');
  await settle();
  losing.close();
  const again = notes(server, browser);
  await settle();
  assert.deepEqual([server.body, again.view().state, browser.size], ['first and second', 'saved', 0]);
});

test('a conflict found offline or online survives a reload without asking the server again', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const server = new Notes(), browser = new Browser(), first = notes(server, browser);
  await settle();
  server.body = 'theirs'; server.revision = 5;
  first.edit('mine'); first.retry();
  await settle();
  first.close();
  server.failure = fail(undefined);
  const again = notes(server, browser, false);
  await again.ready;
  assert.deepEqual([again.view().state, again.view().value, again.view().theirs], ['conflict', 'mine', 'theirs']);
  again.edit('mine, longer');   // writing on does not lose the question
  again.resolve('mine, longer');
  await settle();
  assert.deepEqual([again.view().state, again.view().problem], ['saving', 'retrying']);
  server.failure = null;
  again.retry();
  await settle();
  assert.deepEqual([server.body, again.view().state, browser.size], ['mine, longer', 'saved', 0]);
  again.close();
});

test('two windows share one text; truly different texts become a question', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const server = new Notes(), browser = new Browser();
  const one = notes(server, browser), two = notes(server, browser);
  await settle();
  one.edit('from one');
  await settle();
  assert.equal(two.view().value, 'from one');
  two.edit('from one and two');
  await settle();
  assert.deepEqual([one.view().value, one.view().state], ['from one and two', 'saving']);
  t.mock.timers.tick(3_000); await settle();
  assert.deepEqual([server.body, one.view().state, two.view().state, browser.size], ['from one and two', 'saved', 'saved', 0]);

  one.edit('A'); two.edit('B');   // neither has seen the other
  await settle();
  for (const window of [one, two]) {
    assert.equal(window.view().state, 'conflict');
    assert.deepEqual([window.view().value, window.view().theirs].sort(), ['A', 'B']);
  }
  t.mock.timers.tick(60_000); await settle();
  assert.equal(server.body, 'from one and two', 'nothing is sent while the question is open');
  one.resolve('A\n\nB');
  await settle();
  assert.deepEqual([server.body, one.view().state, two.view().state, two.view().value], ['A\n\nB', 'saved', 'saved', 'A\n\nB']);
  one.close(); two.close();
});

test('a copy from this browser is shown but never treated as news', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const server = new Notes(), browser = new Browser(), old = server.current(), first = notes(server, browser);
  first.edit('newer'); first.retry();
  await settle();
  server.failure = fail(undefined);
  first.edit('newest');
  await settle();
  first.restore(old);
  first.close();
  const again = notes(server, browser, false);
  await again.ready;
  again.restore(old);
  assert.deepEqual([again.view().value, again.view().state, again.view().theirs], ['newest', 'saving', undefined]);
  server.failure = null;
  again.retry();
  await settle();
  assert.deepEqual([server.body, again.view().state], ['newest', 'saved']);
  again.close();
});

// ── a reading place, which holds a place in the written pattern (ADR-031) ──

/** A value with its members sorted, the way the server stores and answers a place (sort_keys). */
const sorted = value => (Array.isArray(value) ? value.map(sorted) : value && typeof value === 'object'
  ? Object.fromEntries(Object.keys(value).sort().map(key => [key, sorted(value[key])])) : value);
/** A reading place in the order this device builds one. */
const placeAt = (range, repeats = []) => ({
  source: '', page: 0, page_offset: 0, scroll_y: 0, zoom: 1, section: '', cue: '',
  native: { v: 1, document: 'a'.repeat(64), size: 0, node: 'row:p1r7:40', range, repeats, view: 'native' },
});

/** Keeps and answers the place in the server's order, as app/projects/service.py does. */
class Positions extends Notes {
  body = sorted(placeAt(0));
  save = async (base, body) => {
    this.calls.push([base, body]);
    if (this.failure) throw this.failure;
    if (base !== this.revision) throw fail(409, 'stale', this.current());
    this.body = sorted(body); this.revision += 1;
    return this.current();
  };
  current() { return { value: structuredClone(this.body), revision: this.revision }; }
}
function positions(server, browser = new Browser(), save = server.save) {
  const sync = new DraftSync(prefix, 'place', {
    store: browser.open(), exclusive: alone, save, read: current => current, newId: () => `place-${ids += 1}`, combine: one => one, delay: 800,
  });
  sync.accept(server.current());
  return sync;
}

test('a place is the same whatever the order of its members, never when its repeats are in another order', () => {
  const place = placeAt(1, [{ node: 'repeat:p1r7:43', turn: 1 }, { node: 'repeat:p1r7:44', turn: 0 }]);
  assert(same(place, JSON.parse(JSON.stringify(place))));
  assert(same(place, sorted(place)) && same(sorted(place), place));
  assert(!same(place, { ...place, native: { ...place.native, repeats: place.native.repeats.toReversed() } }));
  assert(!same(place, { ...place, native: { ...place.native, size: 1 } }));
  assert(!same(place, { ...place, native: '' }));
  assert(same({ a: 1, b: undefined }, { a: 1 }), 'a member that is undefined is absent, as in JSON');
  assert(!same({ a: null }, {}));
  assert(!same([1, 2], { 0: 1, 1: 2 }));
  assert(!same('1', 1));
  assert(!same([placeAt(1)], [placeAt(2)]));
});

test('an answer about a place that was lost is recognised in the server order, and a newer move still follows', async () => {
  const server = new Positions(), browser = new Browser();
  let lose = 1;
  const sync = positions(server, browser, async (base, body) => {
    const answer = await server.save(base, body);
    if (lose > 0) { lose -= 1; throw fail(undefined); }   // saved, but the answer never arrives
    return answer;
  });
  await settle();
  const earlier = placeAt(1), newer = placeAt(1, [{ node: 'repeat:p1r7:43', turn: 2 }]);
  sync.edit(earlier); sync.retry();
  await settle();
  assert.deepEqual([server.body, sync.view().problem], [sorted(earlier), 'retrying']);
  sync.edit(newer); sync.retry();
  await settle();
  // The server says it has another version: it is this window's own earlier place, in its order. Not a question.
  assert.deepEqual(server.calls.map(([base]) => base), [1, 1, 2]);
  assert.deepEqual([sync.view().state, sync.view().theirs, server.body, browser.size], ['saved', undefined, sorted(newer), 0]);
  sync.close();
});

test('a place kept without its base asks nothing when the server has the same place, and asks when it has another', async () => {
  for (const [there, state] of [[placeAt(3), 'saved'], [placeAt(4), 'conflict']]) {
    const server = new Positions(), browser = new Browser(), first = positions(server, browser);
    await settle();
    server.failure = fail(undefined);
    first.edit(placeAt(3)); first.retry();
    await settle();
    first.close();
    for (const [key, row] of browser.drafts) browser.drafts.set(key, withoutBase(row));   // as after a restore
    server.failure = null; server.body = sorted(there); server.revision = 9;
    const again = positions(server, browser);
    await settle();
    assert.deepEqual([again.view().state, again.view().theirs === undefined], [state, state === 'saved'], JSON.stringify(there.native));
    again.close();
  }
});

test('two windows on one place agree in either order, and two different places are a question', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const server = new Positions(), browser = new Browser(), one = positions(server, browser), two = positions(server, browser);
  await settle();
  one.edit(placeAt(2));
  await settle();
  assert(same(two.view().value, placeAt(2)));
  t.mock.timers.tick(3_000); await settle();
  two.accept(server.current());   // the server's order
  await settle();
  // Each window may send it (this harness does not make them take turns); the second hears its own place back, in the server order.
  assert.deepEqual([one.view().state, two.view().state, browser.size, server.body], ['saved', 'saved', 0, sorted(placeAt(2))]);
  one.edit(placeAt(5)); two.edit(placeAt(6));
  await settle();
  assert.deepEqual([one.view().state, two.view().state], ['conflict', 'conflict']);
  one.close(); two.close();
});

// ── a library that was restored from a backup ──

/**
 * A server whose library can go back to what it was, under another name and with the old numbers, and a window that
 * names the library it knows with every request, as projects/api.ts does.
 */
class Library {
  name = 1; counters = new Server(); notes = new Notes(); browser = new Browser(); windows = [];
  constructor() {
    const save = this.notes.save;
    this.notes.save = async (base, body) => {   // as the server does: the same text is never a conflict, and no base fits nothing
      if (body !== this.notes.body) return save(base, body);
      this.notes.calls.push([base, body]);
      return this.notes.current();
    };
  }
  backup() { const { value, revision, seen, applied, undone } = this.counters; return structuredClone([{ value, revision, seen, applied, undone }, { body: this.notes.body, revision: this.notes.revision }]); }
  restore(backup) { const [counters, text] = structuredClone(backup); Object.assign(this.counters, counters); Object.assign(this.notes, text); this.name += 1; }
  open() {
    const here = { name: this.name };
    const named = work => async (...args) => {
      const asked = here.name;
      if (asked !== this.name) throw fail(0, 'library_restored');
      let answer, error;
      try { answer = await work(...args); } catch (reason) { error = reason; }
      await this.slow;   // the server is done, and its answer is on the way
      if (asked !== here.name) throw fail(0, 'library_restored');
      if (error) throw error;
      return answer;
    };
    const { counters: count, notes: text } = this;
    const sync = {
      counters: counters({ send: named(count.send), state: () => count.state() }, this.browser),
      notes: notes({ save: named(text.save), current: () => text.current() }, this.browser),
    };
    this.windows.push(() => { here.name = this.name; sync.counters.renew(); sync.notes.renew(); });
    return sync;
  }
  /** What offline/store.ts does once it knows: first what is stored, then every window in one step. */
  noticed() {
    this.browser.library = this.name;
    for (const [key, row] of this.browser.drafts) this.browser.drafts.set(key, withoutBase(row));
    this.browser.windows.forEach(store => { store.library = this.name; });
    this.windows.forEach(renew => renew());
  }
}

test('however often the same backup is restored, its counts are shown and only unsent clicks are added', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const library = new Library(), { counters: sync } = library.open(), server = library.counters;
  sync.count('row', 5); await settle();
  const backup = library.backup(), { event_id: known } = server.calls[0];
  for (let round = 0; round < 3; round += 1) {
    for (let i = 0; i < 20; i += 1) sync.count('row', 1);
    for (let i = 0; i < 5; i += 1) await settle();
    assert.deepEqual([sync.view().values.row, sync.view().waiting, sync.view().counters.revision > 20], [25 + (round && 1), 0, true], 'ahead of the backup');
    sync.undo('row'); library.counters.refuse = fail(undefined); await settle();
    server.refuse = null;
    library.restore(backup);
    sync.count('row', 1);
    t.mock.timers.tick(2_000); await settle();
    assert.deepEqual([sync.view().values.row, server.value, sync.view().problem], [25 + (round && 1), 5, 'retrying'], 'refused before anything happened');
    library.noticed(); await settle(); await settle();
    assert.deepEqual([sync.view().values.row, server.value, sync.view().waiting], [6, 6, 0]);
    assert.deepEqual(sync.view().refused.map(change => [change.kind, change.refused]), [['undo', 'not_undoable']], 'the click it names is not in the backup');
    sync.dropRefused(); await settle();
    assert.equal(sync.view().canUndo.row, true);
    sync.accept({ ...server.state(), revision: 0, items: [] });
    assert.equal(sync.view().values.row, 6, 'within one library an older number is still older');
    sync.undo('row'); await settle(); sync.redo('row'); await settle();
    assert.deepEqual([server.value, sync.view().values.row], [6, 6]);
  }
  // Counted before the backup, and only its answer was lost.
  library.restore(backup);
  library.browser.changes.set(known, { id: known, kind: 'delta', counter: 'row', delta: 5, order: 1 });
  library.noticed(); sync.close();
  const { counters: next } = library.open();
  await settle(); await settle();
  assert.deepEqual([server.value, next.view().values.row, library.browser.size, server.calls.at(-1).event_id], [5, 5, 0, known]);
});

test('an answer of the library before never wins, however late it arrives', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const library = new Library(), sync = library.open(), server = library.counters;
  const backup = library.backup();
  for (let i = 0; i < 5; i += 1) { sync.counters.count('row', 1); await settle(); }
  let open;
  library.slow = new Promise(resolve => { open = resolve; });
  sync.counters.count('row', 1); sync.notes.edit('typed'); sync.notes.retry();
  await settle();
  assert.deepEqual([server.value, library.notes.body], [6, 'typed']);
  library.restore(backup); library.notes.body = 'restored';   // it counted and saved, and then the backup came
  library.noticed();
  open(); library.slow = null;
  await settle();
  t.mock.timers.tick(2_000); await settle(); await settle();
  assert.deepEqual([sync.counters.view().values.row, server.value, server.revision], [1, 1, 1]);
  assert.deepEqual([sync.notes.view().state, sync.notes.view().theirs, sync.notes.view().value, library.notes.body], ['conflict', 'restored', 'typed', 'restored']);
});

test('text from before a restore is never saved over another, even if the numbers are the same', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  for (const when of ['before', 'between', 'unstored', 'reload']) {
    const library = new Library(), { notes: server, browser } = library;
    let sync = library.open().notes;
    const backup = library.backup();
    for (const text of ['one', 'two']) { sync.edit(text); sync.retry(); await settle(); }
    assert.equal(sync.view().state, 'saved');
    backup[1] = { body: 'in the backup', revision: server.revision };   // the same number, other words
    if (when === 'unstored') browser.broken = 'full';
    if (when !== 'between') { server.failure = fail(undefined); sync.edit('mine'); sync.retry(); await settle(); server.failure = null; }
    library.restore(backup);
    if (when === 'reload') { sync.close(); library.windows.length = 0; library.noticed(); sync = library.open().notes; } else library.noticed();
    if (when === 'between') { sync.edit('mine'); sync.retry(); }   // the old text is still on screen
    browser.broken = null;
    await settle(); t.mock.timers.tick(5_000); await settle();
    const { state, value, theirs } = sync.view();
    assert.deepEqual([state, value, theirs, server.body], ['conflict', 'mine', 'in the backup', 'in the backup'], when);
    library.restore(backup); library.noticed();   // and once more, while the question is open
    await settle();
    assert.deepEqual([sync.view().state, sync.view().theirs], ['conflict', 'in the backup']);
    sync.resolve('mine'); await settle();
    assert.equal(sync.view().state, 'conflict', 'the version in the question was of the library before, so it is asked again');
    sync.resolve('both'); await settle();
    assert.deepEqual([sync.view().state, server.body, server.revision], ['saved', 'both', backup[1].revision + 1], when);
  }
});

test('at whatever moment of a save the library changes, the restored text stays until the person decides', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  let sent = 0;
  for (let moment = 0; moment < 120; moment += 1) {
    const library = new Library(), { notes: server } = library, { notes: sync } = library.open();
    await settle();
    const backup = library.backup();
    backup[1] = { body: 'in the backup', revision: server.revision };
    sync.edit('mine'); sync.retry();
    for (let i = 0; i < moment; i += 1) await Promise.resolve();
    sent += server.body === 'mine' ? 1 : 0;
    library.restore(backup); library.noticed();
    await settle(); t.mock.timers.tick(5_000); await settle();
    assert.equal(server.body, 'in the backup', `after ${moment} steps`);
    const { state, value, theirs } = sync.view();
    assert(state === 'saved' || (state === 'conflict' && value === 'mine' && theirs === 'in the backup'), `after ${moment} steps: ${state}`);
  }
  assert(sent > 0 && sent < 120, 'some of them before and some after it was sent');
});

test('after a restore there is no question about text that is the same or was not touched', async () => {
  const library = new Library(), { notes: sync } = library.open(), { notes: server } = library;
  const backup = library.backup();
  for (const text of ['one', 'two', 'three']) { sync.edit(text); sync.retry(); await settle(); }
  library.restore(backup); library.noticed(); sync.accept(server.current()); await settle();
  assert.deepEqual([sync.view().state, sync.view().value], ['saved', 'start']);
  sync.edit('next'); sync.retry(); await settle();   // on top of the restored version, with its number
  assert.deepEqual(server.calls.at(-1), [1, 'next']);
  library.restore(backup); sync.edit('start'); sync.retry(); await settle(); library.noticed(); await settle();
  assert.deepEqual([sync.view().state, sync.view().value, server.body], ['saved', 'start', 'start']);
});

test('the project is saved only when counters, notes, place and records all are, and stored work is not called sent', () => {
  const counts = { waiting: 0, problem: null, refused: [], unstored: false, storage: null };
  const draft = { state: 'saved', problem: null, rejected: null, unstored: false, storage: null };
  const status = (c = {}, n = {}, p = {}, r = {}) => {
    const result = saveStatus({ ...counts, ...c }, { ...draft, ...n }, { ...draft, ...p }, { ...still, ...r });
    return result.about ?? result.problem ?? result.kind;
  };
  assert.equal(status(), 'saved');
  for (const busy of [[{ waiting: 1 }], [{}, { state: 'saving' }], [{}, {}, { state: 'saving' }], [{}, {}, {}, { waiting: 1 }]]) assert.equal(status(...busy), 'saving');
  const lost = { state: 'saving', problem: 'retrying' };
  for (const waiting of [[{ waiting: 1, problem: 'retrying' }], [{}, lost], [{}, {}, lost], [{}, {}, {}, { waiting: 1, problem: 'retrying' }]]) assert.equal(status(...waiting), 'device');
  assert.equal(status({ waiting: 1 }, { ...lost, unstored: true }), 'saving', 'not yet stored is not "on this device"');
  assert.equal(status({ waiting: 1, problem: 'signed_out' }), 'signed_out');
  assert.equal(status({}, {}, { state: 'saving', problem: 'not_found' }), 'not_found');
  // What needs a decision is never hidden behind work in progress or a lost connection.
  assert.equal(status({ waiting: 3 }, { state: 'saving', rejected: 'x' }, lost), 'notes');
  assert.equal(status({ waiting: 3 }, { state: 'conflict' }, lost), 'notes');
  assert.equal(status({ waiting: 3 }, lost, { state: 'saving', rejected: 'x' }), 'place');
  assert.equal(status({ waiting: 3 }, lost, { state: 'conflict' }), 'place');
  assert.equal(status({ waiting: 3, refused: [{}] }, lost, lost), 'counters');
  assert.equal(status({ waiting: 3 }, lost, {}, { decisions: [{}] }), 'records');
  assert.equal(status({}, {}, {}, { run: { state: 'review' } }), 'records');
  assert.equal(status({}, {}, {}, { run: { state: 'running' } }), 'saved', 'a running timer is shown by itself');
  // Work that only this window holds is the most urgent of all.
  for (const part of [0, 1, 2, 3]) {
    const parts = [{ refused: [{}] }, { state: 'conflict' }, { state: 'conflict' }, { decisions: [{}] }];
    parts[part] = { ...parts[part], unstored: true, storage: 'full' };
    assert.equal(status(...parts), 'unstored');
  }
});

test('when storage fails the work goes on, is never called stored, and is stored once storage returns', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const quiet = { state: 'saved', problem: null, rejected: null, unstored: false, storage: null };
  const counts = { waiting: 0, problem: null, refused: [], unstored: false, storage: null };
  const server = new Server(), browser = new Browser(), sync = counters(server, browser);
  const text = new Notes(), draft = notes(text, browser);
  await settle();
  sync.count('row', 1); draft.edit('safe');
  server.refuse = text.failure = fail(undefined);
  await settle();
  const safe = browser.size;
  browser.broken = 'full';
  sync.count('row', 1); draft.edit('not stored');
  await settle();
  assert.equal(sync.view().values.row, 2);
  assert.equal(saveStatus(sync.view(), quiet, quiet, still).kind, 'unstored');
  assert.equal(saveStatus(counts, draft.view(), quiet, still).kind, 'unstored');
  assert.equal(browser.size, safe, 'what was stored before is still there');
  browser.broken = null;
  t.mock.timers.tick(2_000); await settle();
  assert.equal(saveStatus(sync.view(), quiet, quiet, still).kind, 'device');
  assert.equal(saveStatus(counts, draft.view(), quiet, still).kind, 'device');
  assert.deepEqual([browser.changes.size, browser.drafts.get('notes').value], [2, 'not stored']);
  browser.broken = 'blocked';   // what is already stored still reaches the server, once
  server.refuse = text.failure = null;
  t.mock.timers.tick(60_000); await settle();
  assert.deepEqual([server.value, text.body, sync.view().waiting, draft.view().state], [2, 'not stored', 0, 'saved']);
  server.refuse = fail(409, 'project_ended');
  sync.count('row', 1);
  await settle();
  assert.equal(server.calls.length < 20, true, 'a refusal that cannot be stored is not sent again and again');
  browser.broken = null; server.refuse = null;
  sync.close(); draft.close();
  const again = counters(server, browser);
  await settle();
  assert.deepEqual([server.value, browser.changes.size], [2, 0], 'leftovers are recognised as already counted');
  again.close();
});

for (const how of ['broken', 'readOnly']) {
  test(`a click that cannot be stored is not sent, and goes out under one id once it can be (${how})`, async t => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const quiet = { state: 'saved', problem: null, rejected: null, unstored: false, storage: null };
    const server = new Server(), browser = new Browser(), sync = counters(server, browser);
    await settle();
    browser[how] = 'full';
    sync.count('row', 2); sync.count('row', 3); sync.undo('row');
    await settle();
    t.mock.timers.tick(60_000); await settle();
    sync.retry(); await settle();
    assert.equal(server.calls.length, 0, 'the server was reachable all the time');
    assert.deepEqual([sync.view().values.row, sync.view().waiting, saveStatus(sync.view(), quiet, quiet, still).kind], [2, 3, 'unstored']);

    browser[how] = null;
    server.lose = 1;   // counted, but the answer is lost and the window is gone
    t.mock.timers.tick(5_000); await settle();
    const [first] = server.calls;
    assert.equal(server.calls.length, 1);
    sync.close();
    assert.equal(browser.changes.size, 3, 'stored before it left');
    const again = counters(server, browser);
    await settle();
    assert.deepEqual(server.calls[1], first, 'the same request');
    assert.deepEqual([server.value, server.revision, again.view().waiting, browser.size], [2, 3, 0, 0]);
    again.close();
  });
}

test('an undo from an earlier version is sent only after its target is stored', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const server = new Server(), browser = new Browser();
  const before = counters(server, browser);
  before.count('row', 1); before.count('row', 2);
  await settle();
  before.close();
  server.calls = [];
  await browser.open().addChanges([{ id: 'old-undo-01', kind: 'undo', counter: 'row', order: 1 }]);
  browser.readOnly = 'full';
  const sync = counters(server, browser);
  await settle();
  t.mock.timers.tick(20_000); await settle();
  assert.equal(server.calls.length, 0);
  browser.readOnly = null;
  server.lose = 1;
  t.mock.timers.tick(5_000); await settle();
  const { target } = browser.changes.get('old-undo-01');
  assert.deepEqual(server.calls, [{ event_id: 'old-undo-01', kind: 'undo', target_event_id: target }]);
  sync.close();
  const again = counters(server, browser);   // by now another click would be the one to undo
  await settle();
  assert.deepEqual(server.calls[1], server.calls[0]);
  assert.deepEqual([server.value, browser.size], [1, 0]);
  again.close();
});

test('a stored click is not held up by a later one that cannot be stored', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const server = new Server(), browser = new Browser(), sync = counters(server, browser);
  server.refuse = fail(503);
  sync.count('row', 1);
  await settle();
  browser.readOnly = 'full';
  sync.count('row', 5);
  server.refuse = null;
  t.mock.timers.tick(2_000); await settle();
  assert.deepEqual([server.value, sync.view().values.row, sync.view().unstored], [1, 6, true]);
  sync.close();
});

test('what the server has is shown although stored work is being sent at that moment', async () => {
  const server = new Notes(), browser = new Browser();
  server.body = 'from the server';
  let free;
  const sync = notes(server, browser, false, async (_name, work) => { await new Promise(resolve => { free = resolve; }); await work(); return true; });
  sync.retry();   // what happens on opening the app, when an earlier visit left something behind
  await settle();
  sync.accept(server.current());
  assert.equal(sync.view().value, 'from the server');
  free();
  await settle();
  assert.deepEqual([sync.view().value, sync.view().state, server.calls.length], ['from the server', 'saved', 0]);
});

test('a window that missed the sign-out sends nothing more', async () => {
  const server = new Server(), browser = new Browser(), sync = counters(server, browser);
  const text = new Notes(), draft = notes(text, browser);
  server.refuse = text.failure = fail(503);
  sync.count('row', 1); draft.edit('given up elsewhere');
  await settle();
  const calls = server.calls.length;
  browser.broken = 'signed_out'; server.refuse = text.failure = null;
  sync.retry(); draft.retry();
  await settle();
  assert.deepEqual([server.calls.length, server.value, text.body], [calls, 0, 'start']);
  assert.equal(sync.view().problem, 'signed_out');
  sync.close(); draft.close();
});

test('retries stop after a while and start again with a reason', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const server = new Server(), sync = counters(server);
  server.refuse = fail(503);
  sync.count('row', 1);
  for (let i = 0; i < 30; i += 1) { await settle(); t.mock.timers.tick(30_000); }
  assert.equal(server.calls.length, 9);
  assert.deepEqual([sync.view().problem, sync.view().waiting], ['retrying', 1]);
  server.refuse = null;
  sync.retry();
  await settle();
  assert.deepEqual([server.value, sync.view().waiting], [1, 0]);
});

test('old records are read with their ids, and damaged ones are reported, not removed', () => {
  const records = new Map([
    ['unrelated', 'x'],
    ['stitch_project_v1:ben:p1:count:abcdefgh', JSON.stringify({ id: 'abcdefgh', kind: 'delta', counter: 'row', delta: 1, order: 1 })],
    ['stitch_project_v1:ana:p1:dock', 'round'],
    ['stitch_project_v1:ana:p1:count:event-aa', JSON.stringify({ id: 'event-aa', kind: 'delta', counter: 'row', delta: 2, order: 1 })],
    ['stitch_project_v1:ana:p1:count:event-bb', JSON.stringify({ id: 'event-bb', kind: 'undo', counter: 'row', target: 'event-aa', order: 2 })],
    ['stitch_project_v1:ana:p%2F2:draft:notes', JSON.stringify({ base: 3, value: 'old text' })],
    ['stitch_project_v1:ana:p1:count:event-cc', '{"id":"event-cc","kind"'],
    ['stitch_project_v1:ana:p1:count:event-dd', JSON.stringify({ id: 'other', kind: 'delta', counter: 'row', delta: 1, order: 1 })],
    ['stitch_project_v1:ana:p1:draft:place', JSON.stringify({ base: 3, value: 'not a place' })],
    ['stitch_project_v1:ana:p1:draft:future', JSON.stringify({ base: 3, value: 'x' })],
  ]);
  const before = new Map(records);
  const storage = { get length() { return records.size; }, key: index => [...records.keys()][index] ?? null, getItem: key => records.get(key) ?? null, removeItem() { throw new Error('must not remove'); } };
  const { work, unreadable } = readLegacy(storage, 'ana');
  assert.deepEqual(work.map(item => [item.project, item.changes.map(entry => [entry.change.id, entry.change.target]), item.drafts.map(entry => entry.value)]), [
    ['p1', [['event-aa', undefined], ['event-bb', 'event-aa']], []], ['p/2', [], ['old text']],
  ]);
  assert.deepEqual(unreadable.map(item => item.key.split(':').slice(3).join(':')), ['count:event-cc', 'count:event-dd', 'draft:place', 'draft:future']);
  assert.deepEqual(records, before);
});

/** ST-160: the place in a pattern added to the project, as projects/api.ts linkPlace keeps it: by link. */
function linkPlace(server, link, browser) {
  const sync = new DraftSync(prefix, `place:${link}`, {
    store: browser.open(), exclusive: alone, save: server.save, read: current => current, newId: () => `place-${ids += 1}`, combine: one => one, delay: 800,
  });
  sync.accept(server.current());
  return sync;
}

test('the place in an added pattern is its own, never the project\'s, and a link added again starts without the old one', async () => {
  const own = new Positions(), added = new Positions(), browser = new Browser(), project = positions(own, browser), link = linkPlace(added, 'l1', browser);
  await settle();
  link.edit(placeAt(5)); link.retry();
  await settle();
  assert.deepEqual([added.body, own.calls.length, project.view().state, link.view().state], [sorted(placeAt(5)), 0, 'saved', 'saved']);
  assert.deepEqual(Object.keys(browser.kept), ['place:l1'], 'what the server confirmed is told as the link\'s, not as the project place');
  // Unsent when the pattern is taken out: the next link of the same pattern is another link, and gets none of it.
  added.failure = fail(undefined);
  link.edit(placeAt(6)); link.retry();
  await settle();
  link.close();
  assert(browser.drafts.has('place:l1'));
  const again = new Positions(), next = linkPlace(again, 'l2', browser);
  await settle();
  assert.deepEqual([again.calls.length, next.view().state, own.calls.length], [0, 'saved', 0]);
  next.close(); project.close();
});

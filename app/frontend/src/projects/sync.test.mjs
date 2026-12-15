import test from 'node:test';
import assert from 'node:assert/strict';
import { CounterSync, DraftSync, forgetDrafts, projectPrefix, projectsWithWaitingCounts, saveStatus } from './sync.ts';

class Storage {
  #map = new Map();
  get length() { return this.#map.size; }
  key(index) { return [...this.#map.keys()][index] ?? null; }
  getItem(key) { return this.#map.get(key) ?? null; }
  setItem(key, value) { this.#map.set(key, value); }
  removeItem(key) { this.#map.delete(key); }
}

const fail = (status, code, current) => Object.assign(new Error(code ?? String(status)), { status, code, current });
const settle = async () => { for (let i = 0; i < 40; i += 1) await Promise.resolve(); };

/** Counts like the real service: one row per event id, undo and redo by reference. */
class Server {
  value = 0; revision = 0; seen = new Map(); applied = []; undone = []; calls = []; lose = 0; refuse = null; gate = null;

  state() {
    return { revision: this.revision, items: [{
      key: 'row', label: '', value: this.value, undo: this.applied.at(-1)?.id ?? null, redo: this.undone.at(-1)?.id ?? null,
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
        assert.equal(from.at(-1)?.id, change.target_event_id);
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
function counters(server, storage = new Storage(), start = true) {
  const sync = new CounterSync(prefix, { storage, send: server.send, load: async () => server.state(), newId: () => `event-${ids += 1}` });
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
  const server = new Server(), storage = new Storage(), first = counters(server, storage);
  server.lose = 1;   // the first click is counted, its answer is lost
  first.count('row', 1); first.count('row', 1); first.undo('row');
  await settle();
  first.close();
  assert.deepEqual(projectsWithWaitingCounts(storage, 'ana'), ['p1']);
  assert.deepEqual(projectsWithWaitingCounts(storage, 'ben'), []);
  const second = counters(server, storage, false), third = counters(server, storage, false);
  second.accept(server.state()); third.accept(server.state());
  await settle(); await settle();
  assert.equal(server.value, 1);
  assert.deepEqual([second.view().waiting, storage.length], [0, 0]);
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

test('a refused click is dropped, explained and does not block the next one', async () => {
  const server = new Server(), sync = counters(server);
  sync.count('row', 2);
  await settle();
  server.value = 0; server.revision += 1;   // another window took the stitches off
  sync.count('row', -2);
  await settle();
  assert.deepEqual([sync.view().rejected, sync.view().values.row, sync.view().waiting], ['out_of_range', 0, 0]);
  sync.count('row', 1);
  await settle();
  assert.deepEqual([sync.view().rejected, sync.view().values.row], [null, 1]);
  sync.count('row', -5);   // below zero is stopped before it is sent
  assert.equal(sync.view().waiting, 0);
});

test('an older answer never replaces a newer one', async () => {
  const server = new Server(), sync = counters(server), old = server.state();
  sync.count('row', 1);
  await settle();
  sync.accept(old);
  assert.equal(sync.view().values.row, 1);
});

test('signing out keeps clicks for their owner and stops sending', async () => {
  const server = new Server(), storage = new Storage(), sync = counters(server, storage);
  server.refuse = fail(401, 'http_401');
  sync.count('row', 1);
  await settle();
  assert.equal(sync.view().problem, 'signed_out');
  sync.close();
  server.refuse = null;
  sync.retry();
  await settle();
  assert.equal(server.value, 0);
  const back = counters(server, storage);
  await settle();
  assert.deepEqual([server.value, back.view().values.row], [1, 1]);
});

test('closing while a request is on its way keeps the click', async () => {
  const server = new Server(), storage = new Storage(), sync = counters(server, storage);
  let open;
  server.gate = new Promise(resolve => { open = resolve; });
  server.refuse = fail(404, 'project_not_found');   // the next person's session cannot see the project
  sync.count('row', 1);
  sync.close();
  open();
  await settle();
  assert.equal(storage.length, 1);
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
function notes(server, storage = new Storage(), start = true) {
  const sync = new DraftSync(prefix, 'notes', { storage, save: server.save, read: current => current, delay: 800 });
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
  const server = new Notes(), storage = new Storage(), first = notes(server, storage);
  server.failure = fail(undefined);
  first.edit('draft'); first.retry();
  await settle();
  assert.equal(first.view().problem, 'retrying');
  first.close();
  server.failure = null;
  const again = notes(server, storage);
  await settle();
  assert.deepEqual([server.body, again.view().state, storage.length], ['draft', 'saved', 0]);

  server.failure = fail(undefined);
  again.edit('second draft'); again.retry();
  await settle();
  again.close();
  server.failure = null; server.body = 'from the tablet'; server.revision += 1;
  const third = notes(server, storage);
  assert.deepEqual([third.view().state, third.view().value, third.view().theirs], ['conflict', 'second draft', 'from the tablet']);
});

test('a save whose answer was lost is recognised as saved', async () => {
  const server = new Notes(), sync = notes(server);
  sync.edit('same');
  server.body = 'same'; server.revision = 2;
  sync.retry();
  await settle();
  assert.deepEqual([sync.view().state, sync.view().theirs], ['saved', undefined]);
});

test('refused text stays visible and stored', async () => {
  const server = new Notes(), storage = new Storage(), sync = notes(server, storage);
  server.failure = fail(400, 'invalid_request');
  sync.edit('too long'); sync.retry();
  await settle();
  assert.deepEqual([sync.view().rejected, sync.view().value, storage.length], ['invalid_request', 'too long', 1]);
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
  assert.deepEqual([sync.view().problem, sync.view().rejected, sync.view().waiting], [null, 'project_ended', 0]);
});

test('the project is saved only when counters, notes and place all are', () => {
  const counts = { waiting: 0, problem: null, rejected: null }, draft = { state: 'saved', problem: null, rejected: null };
  const status = (c = {}, n = {}, p = {}) => {
    const result = saveStatus({ ...counts, ...c }, { ...draft, ...n }, { ...draft, ...p });
    return result.about ?? result.problem ?? result.kind;
  };
  assert.equal(status(), 'saved');
  for (const busy of [[{ waiting: 1 }], [{}, { state: 'saving' }], [{}, {}, { state: 'saving' }]]) assert.equal(status(...busy), 'saving');
  for (const lost of [[{ problem: 'retrying' }], [{}, { problem: 'retrying' }], [{}, {}, { problem: 'retrying' }]]) assert.equal(status(...lost), 'retrying');
  // What needs a decision is never hidden behind work in progress or a lost connection.
  const noise = { state: 'saving', problem: 'retrying' };
  assert.equal(status({ waiting: 3 }, { state: 'saving', rejected: 'x' }, noise), 'notes');
  assert.equal(status({ waiting: 3 }, { state: 'conflict' }, noise), 'notes');
  assert.equal(status({ waiting: 3 }, noise, { state: 'saving', rejected: 'x' }), 'place');
  assert.equal(status({ waiting: 3 }, noise, { state: 'conflict' }), 'place');
  assert.equal(status({ waiting: 3, rejected: 'x' }, noise, noise), 'counters');
});

test('signing out removes drafts from the browser but not waiting clicks', async () => {
  const storage = new Storage();
  storage.setItem('unrelated', 'x');
  const draft = notes(new Notes(), storage);
  draft.edit('private');
  const server = new Server();
  server.refuse = fail(undefined);
  const clicks = counters(server, storage);
  clicks.count('row', 1);
  await settle();
  forgetDrafts(storage);
  const left = Array.from({ length: storage.length }, (_, index) => storage.key(index));
  assert.equal(left.length, 2);
  assert.ok(left.includes('unrelated') && left.some(key => key.includes(':count:')));
  draft.close(); clicks.close();
});

test('storage that refuses everything does not stop the work', async () => {
  const broken = { get length() { throw new Error('blocked'); }, key() {}, getItem() { throw new Error('blocked'); }, setItem() { throw new Error('full'); }, removeItem() { throw new Error('blocked'); } };
  const server = new Server(), sync = counters(server, broken);
  sync.count('row', 1);
  await settle();
  assert.equal(server.value, 1);
  forgetDrafts(broken);
});

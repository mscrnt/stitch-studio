import assert from 'node:assert/strict';
import test from 'node:test';
import { covers, AT_ONCE, MOST_BYTES, MOST_KEPT, MOST_TRIES, PAUSE } from './covers.ts';

/** An invented server: every request waits until the test answers it. */
function server() {
  const asked = [];
  const ask = (path, signal) => new Promise((resolve, reject) => {
    const entry = { path, signal, answer: (size = 1000, type = 'image/jpeg') => resolve({ size, type }), fail: () => reject(new Error('refused')),
      busy: () => reject(Object.assign(new Error('busy'), { status: 429, code: 'ravelry_busy' })) };
    signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
    asked.push(entry);
  });
  return { asked, ask };
}
const tick = () => new Promise(resolve => setTimeout(resolve, 0));
function holder(log, key) {
  return { shown: url => log.push(['shown', key, url]), failed: () => log.push(['failed', key]), dropped: () => log.push(['dropped', key]) };
}
function made() {
  let n = 0;
  const live = new Set();
  return { live, make: () => { const url = `blob:cover-${++n}`; live.add(url); return url; }, revoke: url => { assert.ok(live.delete(url), `revoked once: ${url}`); } };
}

test('ST-167: at most two covers are on their way; the rest wait their turn', async () => {
  const { asked, ask } = server();
  const urls = made();
  const log = [];
  const store = covers(ask, urls);
  for (const key of ['a', 'b', 'c', 'd']) store.want(key, `/covers/${key}`, holder(log, key));
  assert.equal(AT_ONCE, 2);
  assert.deepEqual(asked.map(one => one.path), ['/covers/a', '/covers/b']);
  assert.deepEqual(store.stats(), { kept: 0, bytes: 0, running: 2, waiting: 2 });
  asked[0].answer();
  await tick();
  assert.deepEqual(asked.map(one => one.path), ['/covers/a', '/covers/b', '/covers/c'], 'one came, the next goes');
  assert.deepEqual(log, [['shown', 'a', 'blob:cover-1']]);
  store.want('a', '/covers/a', holder(log, 'a'));
  assert.equal(asked.length, 3, 'a cover that is here is not asked again');
});

test('ST-167: a card that leaves before its turn is never asked for, and one on its way is stopped', async () => {
  const { asked, ask } = server();
  const log = [];
  const store = covers(ask, made());
  for (const key of ['a', 'b', 'c']) store.want(key, `/covers/${key}`, holder(log, key));
  store.near('c', false);
  store.near('a', false);
  assert.equal(asked[0].signal.aborted, true, 'its request is stopped');
  await tick();
  assert.deepEqual(asked.map(one => one.path), ['/covers/a', '/covers/b'], 'c lost its turn and a stopped: nothing else asked');
  asked[1].answer();
  await tick();
  assert.deepEqual(log, [['shown', 'b', 'blob:cover-1']], 'nothing shown for a stopped request');
  store.want('a', '/covers/a', holder(log, 'a'));
  assert.equal(asked.length, 3, 'coming back asks again');
});

test('ST-167: a long scroll keeps at most twelve pictures, lets the furthest go first, and a card asks again on return', async () => {
  const { asked, ask } = server();
  const urls = made();
  const log = [];
  const store = covers(ask, urls);
  for (let n = 0; n < 40; n += 1) {   // the reader scrolls down: each card comes near, its cover comes, it goes past
    const key = `k${n}`;
    store.want(key, `/covers/${key}`, holder(log, key));
    asked.at(-1).answer(100_000);
    await tick();
    store.near(key, false);
    assert.ok(store.stats().kept <= MOST_KEPT, `kept ${store.stats().kept} after ${n + 1}`);
  }
  assert.equal(MOST_KEPT, 12);
  assert.equal(store.stats().kept, 12);
  assert.equal(urls.live.size, 12, 'every picture let go was revoked');
  assert.deepEqual(log.filter(([what]) => what === 'dropped').map(([, key]) => key).slice(0, 3), ['k0', 'k1', 'k2'], 'the furthest go first');
  const before = asked.length;
  store.want('k0', '/covers/k0', holder(log, 'k0'));
  assert.equal(asked.length, before + 1, 'k0 was let go: it is asked again on return');
  store.want('k39', '/covers/k39', holder(log, 'k39'));
  assert.equal(asked.length, before + 1, 'k39 is still here');
});

test('ST-167: the bytes stay within the budget, and pictures on the screen are never let go', async () => {
  const { asked, ask } = server();
  const urls = made();
  const log = [];
  const store = covers(ask, urls);
  const big = 10 * 1024 * 1024;
  for (const key of ['a', 'b', 'c']) {
    store.want(key, `/covers/${key}`, holder(log, key));
    asked.at(-1).answer(big);
    await tick();
    store.near(key, false);
  }
  assert.ok(store.stats().bytes <= MOST_BYTES, String(store.stats().bytes));
  assert.deepEqual(log.filter(([what]) => what === 'dropped'), [['dropped', 'a']]);
});

/** Answers whatever is on its way, one at a time, and checks the budget after each. */
async function answerAll(seen, store, size, most) {
  while (seen.asked.some(one => !one.done && !one.signal.aborted)) {
    const one = seen.asked.find(entry => !entry.done && !entry.signal.aborted);
    one.done = true;
    one.answer(size);
    await tick();
    const now = store.stats();
    assert.ok(now.kept <= most.kept && now.bytes <= most.bytes, JSON.stringify(now));
  }
}

test('ST-167: the budget holds when every card is near the screen, and the rest come as cards go away', async () => {
  const log = [];
  // More cards near the screen (with the margin around it) than the count allows.
  const seen = server();
  const urls = made();
  const store = covers(seen.ask, urls);
  for (let n = 0; n < 14; n += 1) store.want(`v${n}`, `/covers/v${n}`, holder(log, `v${n}`));
  await answerAll(seen, store, 1000, { kept: MOST_KEPT, bytes: MOST_BYTES });
  assert.deepEqual(store.stats(), { kept: 12, bytes: 12_000, running: 0, waiting: 2 }, 'twelve kept, two wait for room');
  assert.equal(seen.asked.length, 12, 'never more asked than the count has room for');
  assert.equal(log.filter(([what]) => what === 'dropped').length, 0, 'no picture near the screen is taken from its card');
  store.near('v0', false);   // one goes away: its picture is let go for the next
  await answerAll(seen, store, 1000, { kept: MOST_KEPT, bytes: MOST_BYTES });
  assert.deepEqual(store.stats(), { kept: 12, bytes: 12_000, running: 0, waiting: 1 });
  assert.deepEqual(log.filter(([what]) => what === 'dropped'), [['dropped', 'v0']]);
  // Codex's case: six near cards, room for two pictures and four bytes, three bytes each.
  const tight = server();
  const small = made();
  const store2 = covers(tight.ask, { ...small, mostKept: 2, mostBytes: 4 });
  const log2 = [];
  for (let n = 0; n < 6; n += 1) store2.want(`w${n}`, `/covers/w${n}`, holder(log2, `w${n}`));
  await answerAll(tight, store2, 3, { kept: 2, bytes: 4 });
  assert.deepEqual(store2.stats(), { kept: 1, bytes: 3, running: 0, waiting: 5 }, 'the second did not fit: it waits');
  assert.equal(small.live.size, 1, 'only the kept picture has a URL');
  assert.deepEqual(log2.map(([what, key]) => `${what} ${key}`), ['shown w0'], 'the card on the screen keeps its picture');
  store2.near('w0', false);
  await answerAll(tight, store2, 3, { kept: 2, bytes: 4 });
  assert.deepEqual(store2.stats(), { kept: 1, bytes: 3, running: 0, waiting: 4 });
  assert.deepEqual(log2.map(([what, key]) => `${what} ${key}`), ['shown w0', 'dropped w0', 'shown w1'], 'w1 is asked again once w0 went');
  assert.equal(tight.asked.length, 4, 'a card going away lets w1 come and w2 be tried once, and no more');
  await tick();
  assert.equal(tight.asked.length, 4, 'nothing more is asked while the near cards fill the budget');
  store2.leave('w1');
  await answerAll(tight, store2, 3, { kept: 2, bytes: 4 });
  assert.equal(store2.stats().kept, 1);
  assert.equal(tight.asked.length, 6);
  assert.equal(small.live.size, 1);
});

test('ST-167: reset stops and forgets everything, and a late answer is thrown away', async () => {
  const { asked, ask } = server();
  const urls = made();
  const log = [];
  const store = covers(ask, urls);
  store.want('a', '/covers/a', holder(log, 'a'));
  asked[0].answer();
  await tick();
  store.want('b', '/covers/b', holder(log, 'b'));
  store.want('c', '/covers/c', holder(log, 'c'));
  const late = asked[1];
  store.reset();
  assert.equal(late.signal.aborted, true);
  assert.equal(urls.live.size, 0, 'revoked');
  assert.deepEqual(store.stats(), { kept: 0, bytes: 0, running: 0, waiting: 0 });
  late.answer();
  await tick();
  assert.equal(log.filter(([what, key]) => what === 'shown' && key !== 'a').length, 0, 'nothing of the old list is shown');
  assert.equal(urls.live.size, 0);
});

test('ST-167: a cover that cannot be had, or is not a picture, fails once and is not asked again by itself', async () => {
  const { asked, ask } = server();
  const log = [];
  const store = covers(ask, made());
  store.want('a', '/covers/a', holder(log, 'a'));
  store.want('b', '/covers/b', holder(log, 'b'));
  asked[0].fail();
  asked[1].answer(100, 'image/svg+xml');
  await tick();
  await tick();
  assert.deepEqual(log, [['failed', 'a'], ['failed', 'b']]);
  assert.equal(asked.length, 2, 'no retry storm');
  store.near('a', false);
  store.want('a', '/covers/a', holder(log, 'a'));
  assert.equal(asked.length, 2, 'coming near again does not ask again');
  assert.deepEqual(log.at(-1), ['failed', 'a']);
  store.reset();
  store.want('a', '/covers/a', holder(log, 'a'));
  assert.equal(asked.length, 3, 'a new list may ask again');
});

test('ST-167, ST-197: when the server is busy the line waits a moment and that cover is asked again first, five times in all', async () => {
  const { asked, ask } = server();
  const log = [];
  const pauses = [];
  const store = covers(ask, { ...made(), later: (then, ms) => pauses.push({ then, ms }) });
  const paths = () => asked.map(one => one.path);
  store.want('a', '/covers/a', holder(log, 'a'));
  store.want('b', '/covers/b', holder(log, 'b'));
  store.want('c', '/covers/c', holder(log, 'c'));
  asked[0].busy();
  await tick();
  assert.deepEqual(paths(), ['/covers/a', '/covers/b'], 'nothing behind it is asked meanwhile');
  assert.deepEqual(pauses.map(one => one.ms), [PAUSE]);
  assert.deepEqual(log, [], 'not failed: it waits');
  assert.equal(store.stats().waiting, 2);
  asked[1].answer();
  await tick();
  assert.equal(asked.length, 2, 'not even when a place comes free');
  pauses.shift().then();
  await tick();
  assert.deepEqual(paths().slice(2), ['/covers/a', '/covers/c'], 'after the pause it first, then the one behind it');
  asked[3].answer();
  assert.equal(MOST_TRIES, 5);
  let current = asked[2];
  for (let tried = 2; tried < MOST_TRIES; tried += 1) {
    current.busy();
    await tick();
    assert.equal(pauses.length, 1, `busy ${tried} times: a pause`);
    pauses.shift().then();
    await tick();
    current = asked.at(-1);
    assert.equal(current.path, '/covers/a', 'asked again first');
  }
  current.busy();
  await tick();
  assert.deepEqual(pauses, [], 'the fifth time it fails');
  assert.deepEqual(log.filter(([what]) => what === 'failed'), [['failed', 'a']]);
  const before = asked.length;
  store.want('a', '/covers/a', holder(log, 'a'));
  assert.equal(asked.length, before, 'not asked again by itself');
  // A pause that ends after a reset changes nothing, and a reset ends the pause.
  store.reset();
  store.want('d', '/covers/d', holder(log, 'd'));
  asked.at(-1).busy();
  await tick();
  store.reset();
  store.want('e', '/covers/e', holder(log, 'e'));
  assert.equal(asked.at(-1).path, '/covers/e', 'a reset ends the pause');
  pauses.shift().then();
  await tick();
  assert.equal(asked.at(-1).path, '/covers/e');
});

test('ST-197: two covers the server was busy for each wait their own pause, longer each time, and none behind goes first', async () => {
  const { asked, ask } = server();
  const log = [];
  const pauses = [];
  const store = covers(ask, { ...made(), later: (then, ms) => pauses.push({ then, ms }) });
  for (const key of ['a', 'b', 'c']) store.want(key, `/covers/${key}`, holder(log, key));
  asked[0].busy();
  await tick();
  asked[1].busy();
  await tick();
  assert.deepEqual(pauses.map(one => one.ms), [PAUSE, PAUSE]);
  pauses[1].then();
  await tick();
  assert.equal(asked.length, 2, 'b waited its pause, but a, before it, still waits: nothing goes first');
  pauses[0].then();
  await tick();
  assert.deepEqual(asked.slice(2).map(one => one.path), ['/covers/a', '/covers/b'], 'then in their order');
  asked[2].busy();
  await tick();
  assert.equal(pauses.at(-1).ms, 2 * PAUSE, 'the second time a waits longer');
  asked[3].answer();
  await tick();
  assert.equal(asked.length, 4, 'c waits behind a');
  pauses.at(-1).then();
  await tick();
  assert.deepEqual(asked.slice(4).map(one => one.path), ['/covers/a', '/covers/c']);
});

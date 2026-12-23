import assert from 'node:assert/strict';
import test from 'node:test';
import { endless, waitOf } from './endless.ts';

/** Timers by hand: `flush` runs what is due, in order. */
function clock() {
  const due = [];
  return {
    later: (run, ms) => { const item = { run, ms }; due.push(item); return item; },
    cancel: item => { const at = due.indexOf(item); if (at >= 0) due.splice(at, 1); },
    due,
    async flush() { while (due.length) { due.shift().run(); await settle(); } },
  };
}
const settle = () => new Promise(resolve => setImmediate(resolve));

/** A feed of `pages` pages behind one cursor that moves on each page that came. */
function source(name, pages, { fail = [] } = {}) {
  const calls = [];
  let at = 1;
  let running = 0;
  let most = 0;
  return {
    calls,
    get most() { return most; },
    steps: () => (at < pages ? [{ key: `${name}:${at}`, run: async () => {
      const page = at;
      calls.push(page); running += 1; most = Math.max(most, running);
      await settle();
      running -= 1;
      if (fail.includes(calls.length)) return false;
      at = page + 1;
      return true;
    } }] : []),
  };
}

test('ST-165: the end of the feed in view loads the next page, one request per cursor at a time', async () => {
  const feed = source('native', 10);
  const time = clock();
  const loader = endless({ later: time.later, cancel: time.cancel });
  loader.offer(feed.steps());
  loader.visible(true);
  loader.visible(true);   // seen again while it loads: no second request
  loader.ask();           // Show more pressed meanwhile: still none
  assert.equal(loader.state(), 'loading');
  await settle(); await settle();
  assert.deepEqual(feed.calls, [1]);
  assert.equal(feed.most, 1);
});

test('ST-165: an end that stays in view stops after three pages by themselves, and the reader carries on', async () => {
  const feed = source('native', 10);
  const time = clock();
  const loader = endless({ later: time.later, cancel: time.cancel });
  loader.offer(feed.steps());
  loader.visible(true);
  for (let round = 0; round < 6; round += 1) {
    await settle(); await settle();
    loader.offer(feed.steps());   // the page draws what came
    await time.flush();
  }
  assert.deepEqual(feed.calls, [1, 2, 3], 'no unbounded loop while the end stays on the screen');
  assert.equal(loader.state(), 'paused');
  loader.scrolled();   // the reader reads on
  await settle(); await settle();
  assert.deepEqual(feed.calls, [1, 2, 3, 4]);
  loader.offer(feed.steps());
  loader.ask();        // or presses Show more
  await settle(); await settle();
  assert.deepEqual(feed.calls, [1, 2, 3, 4, 5]);
});

test('ST-165: a step that came is never asked again, though the page offers it again', async () => {
  let runs = 0;
  const stuck = { key: 'friends:2', run: async () => { runs += 1; return true; } };
  const time = clock();
  const loader = endless({ later: time.later, cancel: time.cancel });
  loader.offer([stuck]);
  loader.ask();
  await settle(); await settle();
  loader.offer([stuck]);   // a cursor that did not move
  loader.ask();
  loader.visible(true);
  await time.flush();
  assert.equal(runs, 1);
  assert.equal(loader.state(), 'idle');
});

test('ST-165: an empty page goes on to the next, a bounded number of times', async () => {
  // Ravelry friends' pages 1 to 5 hold nothing this app shows; each still came, so the cursor moves on.
  const feed = source('friends', 6);
  const time = clock();
  const loader = endless({ auto: 3, later: time.later, cancel: time.cancel });
  loader.offer(feed.steps());
  loader.visible(true);
  for (let round = 0; round < 6; round += 1) { await settle(); await settle(); loader.offer(feed.steps()); await time.flush(); }
  assert.equal(feed.calls.length, 3);
  assert.equal(loader.state(), 'paused');
});

test('ST-165: a failed page is asked once more by itself, after the wait, then waits for Try now', async () => {
  const feed = source('native', 5, { fail: [1, 2] });
  const time = clock();
  const loader = endless({ wait: 3000, later: time.later, cancel: time.cancel });
  loader.offer(feed.steps());
  loader.visible(true);
  await settle(); await settle();
  assert.equal(loader.state(), 'waiting');
  assert.equal(time.due[0].ms, 3000);
  await time.flush();
  assert.equal(loader.state(), 'failed');
  assert.deepEqual(feed.calls, [1, 1]);
  loader.visible(true);   // in view again: no request while it waits for the reader
  await settle();
  assert.deepEqual(feed.calls, [1, 1]);
  loader.ask();           // Try now
  await settle(); await settle();
  assert.deepEqual(feed.calls, [1, 1, 1]);
  assert.equal(loader.state(), 'idle');
});

test('ST-165: the server asking us to wait makes the wait longer, never shorter', async () => {
  assert.equal(waitOf({ detail: { retry_after: 20 } }), 20);
  assert.equal(waitOf({ detail: { retry_after: 'soon' } }), 0);
  assert.equal(waitOf({ detail: { retry_after: 9999 } }), 9999, 'a long break is kept as the server said it');
  assert.equal(waitOf(null), 0);
  const time = clock();
  const loader = endless({ wait: 3000, later: time.later, cancel: time.cancel });
  loader.offer([{ key: 'friends:2', run: async () => { throw { detail: { retry_after: 20 } }; } }]);
  loader.ask();
  await settle(); await settle();
  assert.equal(time.due[0].ms, 20000);
  loader.offer([{ key: 'friends:2', run: async () => { throw { detail: { retry_after: 1 } }; } }]);
  loader.reset();
  loader.ask();
  await settle(); await settle();
  assert.equal(time.due.at(-1).ms, 3000);
});

test('ST-165: a break longer than five minutes is not run as a timer: Try now waits for the reader', async () => {
  let runs = 0;
  const time = clock();
  const loader = endless({ wait: 3000, later: time.later, cancel: time.cancel });
  loader.offer([{ key: 'friends:2', run: async () => { runs += 1; throw { detail: { retry_after: 3600 } }; } }]);
  loader.visible(true);
  await settle(); await settle();
  assert.equal(loader.state(), 'failed');
  assert.equal(time.due.length, 0, 'nothing asks again earlier than the server said, nor in an hour by itself');
  loader.visible(true);
  await time.flush();
  assert.equal(runs, 1);
  loader.ask();   // the reader's own choice
  await settle(); await settle();
  assert.equal(runs, 2);
});

test('ST-165: another view, order or account forgets the old pages, and a late answer changes nothing', async () => {
  let finish;
  const slow = { key: 'native:a', run: () => new Promise(resolve => { finish = resolve; }) };
  const states = [];
  const time = clock();
  const loader = endless({ later: time.later, cancel: time.cancel, onState: state => states.push(state) });
  loader.offer([slow]);
  loader.ask();
  assert.equal(loader.state(), 'loading');
  loader.reset();   // the reader chose Following meanwhile
  assert.equal(loader.state(), 'idle');
  finish(true);     // the old answer comes late, before the new view offers the same cursor name
  await settle(); await settle();
  assert.equal(loader.state(), 'idle');
  let fresh = 0;
  loader.offer([{ key: 'native:a', run: async () => { fresh += 1; return true; } }]);
  loader.ask();     // the same cursor name in the new view is still asked: it is a new list
  await settle(); await settle();
  assert.equal(fresh, 1, 'the old answer marked nothing as done in the new list');
  let failing;
  loader.reset();
  loader.offer([{ key: 'native:c', run: () => new Promise((_, refuse) => { failing = refuse; }) }]);
  loader.ask();
  loader.reset();   // and an old refusal that comes late starts no retry in the new list
  failing({ detail: { retry_after: 5 } });
  await settle(); await settle();
  assert.equal(time.due.length, 0);
  assert.equal(loader.state(), 'idle');
  loader.stop();    // leaving the page: nothing more is asked
  loader.offer([{ key: 'native:b', run: async () => { fresh += 1; return true; } }]);
  loader.ask(); loader.visible(true);
  await time.flush();
  assert.equal(fresh, 1);
});

test('ST-165: with nothing more to load the end is quiet', () => {
  const loader = endless();
  loader.offer([]);
  loader.visible(true);
  loader.ask();
  assert.equal(loader.state(), 'idle');
});

test('ST-165 R1: pages that each fail once and then come on their retry still stop after three without the reader', async () => {
  // Every page fails on its first request and comes on the automatic retry: the retry is not the reader asking.
  const calls = [];
  let at = 1;
  const tried = new Set();
  const steps = () => (at < 20 ? [{ key: `native:${at}`, run: async () => {
    const page = at;
    calls.push(page);
    await settle();
    if (!tried.has(page)) { tried.add(page); return false; }
    at = page + 1;
    return true;
  } }] : []);
  const time = clock();
  const loader = endless({ auto: 3, wait: 3000, later: time.later, cancel: time.cancel });
  loader.offer(steps());
  loader.visible(true);
  for (let round = 0; round < 12; round += 1) {
    await settle(); await settle();
    loader.offer(steps());   // the page draws what came
    await time.flush();
  }
  assert.deepEqual(calls, [1, 1, 2, 2, 3, 3], 'three pages in six requests, then the reader decides: ' + JSON.stringify(calls));
  assert.equal(loader.state(), 'paused');
  loader.ask();   // Show more: the reader's own choice starts the budget again
  await settle(); await settle();
  assert.deepEqual(calls.slice(6), [4]);
});

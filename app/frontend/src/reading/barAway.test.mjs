// The reader's bar goes away on a real read down and comes back on a small push up, never on a pixel of jitter.
import assert from 'node:assert/strict';
import test from 'node:test';
import { nextAway } from './barAway.ts';

const walk = (positions, away = false, seen = { last: positions[0], turn: positions[0] }) => {
  const states = [];
  for (const at of positions.slice(1)) ({ seen, away } = nextAway(seen, at, away)) && states.push(away);
  return states;
};

test('reading down a whole push sends the bar away, and a small push up brings it back', () => {
  assert.deepEqual(walk([0, 30, 60, 90, 140]), [false, false, true, true]);
  assert.deepEqual(walk([400, 470, 480, 460, 440]), [false, true, true, false]);
});

test('a little jitter changes nothing', () => {
  assert.deepEqual(walk([300, 310, 305, 312, 306], true), [true, true, true, true]);
  assert.deepEqual(walk([300, 290, 295, 288, 293], false), [false, false, false, false]);
});

test('the top of the pattern always shows the bar', () => {
  assert.deepEqual(walk([500, 600, 4], true), [true, false]);
});

import assert from 'node:assert/strict';
import test from 'node:test';
import { friendsAnswered, friendsHaveMore, KINDS } from './friendsAnswer.ts';

const activity = (id, extra = {}) => ({
  id, kind: 'queued_pattern', at: '2026-12-20T10:00:00Z', title: `Invented ${id}`,
  friend: { id: 9, username: 'invented-friend', url: 'https://www.ravelry.com/people/invented-friend' }, ...extra,
});

test('ST-164: friends activity keeps only the closed shape the server sends', () => {
  const answer = friendsAnswered({ enabled: true, page: 2, pages: 3, unavailable: '', activities: [
    activity(1),
    activity(2, { kind: 'sent_a_message' }),
    activity(3, { at: null }),
    activity(4, { friend: { id: 1, username: 'x', url: 'https://elsewhere.example/people/x' } }),
    activity(5, { friend: null }),
    { ...activity(6), id: '6' },
    null,
    ...KINDS.map((kind, at) => activity(10 + at, { kind })),
  ] });
  assert.deepEqual(answer.activities.map(item => item.id), [1, 10, 11, 12, 13, 14]);
  assert.deepEqual([answer.enabled, answer.page, answer.pages, answer.unavailable], [true, 2, 3, '']);
});

test('an answer of another shape shows nothing, and says why only with a code', () => {
  for (const answer of [null, undefined, {}, { activities: 'many' }]) {
    assert.deepEqual(friendsAnswered(answer), { enabled: false, activities: [], page: 1, pages: 0, unavailable: '' });
  }
  assert.equal(friendsAnswered({ enabled: true, activities: [], unavailable: 'ravelry_reconnect' }).unavailable, 'ravelry_reconnect');
  assert.equal(friendsAnswered({ enabled: true, activities: [], unavailable: 7 }).unavailable, '');
});

test('ST-164 R2: a page with nothing to show still leads to the next one', () => {
  const empty = friendsAnswered({ enabled: true, page: 1, pages: 2, unavailable: '', activities: [activity(1, { kind: 'sent_a_message' })] });
  assert.deepEqual(empty.activities, []);
  assert.equal(friendsHaveMore(empty), true);
  assert.equal(friendsHaveMore(friendsAnswered({ enabled: true, page: 2, pages: 2, activities: [] })), false);
  assert.equal(friendsHaveMore(friendsAnswered(null)), false);
});

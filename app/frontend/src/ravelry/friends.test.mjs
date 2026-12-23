import assert from 'node:assert/strict';
import test from 'node:test';
import { friendsAgain, friendsAnswered, friendsHaveMore, friendsPaged, KINDS } from './friendsAnswer.ts';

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

test('ST-165: a later page that met trouble keeps the cards and its cursor, and is asked again with Ravelry\'s break', () => {
  const first = friendsAnswered({ enabled: true, page: 1, pages: 3, unavailable: '', activities: [activity(1)] });
  const trouble = friendsAnswered({ enabled: true, activities: [], unavailable: 'ravelry_rate_limited', retry_after: 40 });
  assert.equal(trouble.retryAfter, 40);
  assert.equal(friendsAgain(trouble, 2), true);
  const kept = friendsPaged(first, trouble, 2);
  assert.equal(kept.again, true);
  assert.equal(kept.found, first, 'the cards and page 1 of 3 stay, so page 2 is still the next one');
  assert.equal(friendsHaveMore(kept.found), true);
  const came = friendsPaged(kept.found, friendsAnswered({ enabled: true, page: 2, pages: 3, unavailable: '', activities: [activity(1), activity(2)] }), 2);
  assert.equal(came.again, false);
  assert.deepEqual(came.found.activities.map(item => item.id), [1, 2]);
  assert.equal(came.found.page, 2);
  assert.equal(friendsAgain(friendsAnswered({ enabled: true, activities: [], unavailable: 'ravelry_unavailable' }), 2), true);
});

test('ST-165: a connection to make again, or another connection, ends the list and keeps none of it', () => {
  const first = friendsAnswered({ enabled: true, page: 1, pages: 3, unavailable: '', activities: [activity(1)] });
  for (const code of ['ravelry_reconnect', 'ravelry_connection_changed']) {
    const ended = friendsPaged(first, friendsAnswered({ enabled: true, activities: [], unavailable: code }), 2);
    assert.equal(ended.again, false, 'no endless retry of a reconnect');
    assert.deepEqual(ended.found.activities, []);
    assert.equal(ended.found.unavailable, code);
    assert.equal(friendsHaveMore(ended.found), false);
  }
  const page1 = friendsPaged(first, friendsAnswered({ enabled: true, activities: [], unavailable: 'ravelry_unavailable' }), 1);
  assert.equal(page1.again, false, 'the first page says it quietly, as before');
});

test('ST-167: a later page answered "not connected" clears the old activities; trouble of the moment keeps them', () => {
  const first = friendsAnswered({ enabled: true, page: 1, pages: 3, unavailable: '', activities: [activity(1)] });
  const off = friendsPaged(first, friendsAnswered({ enabled: false, activities: [], unavailable: '' }), 2);
  assert.deepEqual(off.found.activities, [], 'no activity outlives the disconnection');
  assert.equal(off.found.enabled, false);
  assert.equal(off.again, false, 'not asked again by itself');
  assert.equal(friendsHaveMore(off.found), false);
  assert.equal(friendsAgain(friendsAnswered({ enabled: false, activities: [], unavailable: '' }), 2), false);
  const transient = friendsPaged(first, friendsAnswered({ enabled: true, activities: [], unavailable: 'ravelry_unavailable' }), 2);
  assert.deepEqual(transient.found.activities.map(item => item.id), [1], 'trouble of the moment keeps the cards');
  assert.equal(transient.again, true);
  const empty = friendsPaged(first, friendsAnswered({ enabled: true, page: 2, pages: 3, unavailable: '', activities: [] }), 2);
  assert.deepEqual(empty.found.activities.map(item => item.id), [1], 'a valid empty page keeps what came and goes on');
  assert.equal(friendsHaveMore(empty.found), true);
});

test('ST-167: a later page of the friends\' activity through another connection starts the list again', () => {
  const first = friendsAnswered({ enabled: true, activities: [activity(1)], page: 1, pages: 3, unavailable: '', connection: 'account:aaaaaaaaaaaaaaaaaaaa' });
  assert.equal(first.connection, 'account:aaaaaaaaaaaaaaaaaaaa');
  const same = friendsPaged(first, friendsAnswered({ enabled: true, activities: [activity(2)], page: 2, pages: 3, unavailable: '', connection: 'account:aaaaaaaaaaaaaaaaaaaa' }), 2);
  assert.deepEqual(same.found.activities.map(item => item.id), [1, 2]);
  const other = friendsPaged(first, friendsAnswered({ enabled: true, activities: [activity(3)], page: 2, pages: 3, unavailable: '', connection: 'account:bbbbbbbbbbbbbbbbbbbb' }), 2);
  assert.deepEqual([other.found.activities, other.again, other.restart], [[], false, true]);
  assert.equal(friendsAnswered({ enabled: true, activities: [], connection: 'zz' }).connection, undefined);
});

test('ST-167 R1: trouble of a known new source clears the friends\' activity; of the same source keeps it; unknown is no change', () => {
  const first = friendsAnswered({ enabled: true, activities: [activity(1)], page: 1, pages: 3, unavailable: '', connection: 'account:aaaaaaaaaaaaaaaaaaaa' });
  const trouble = (connection) => friendsAnswered({ enabled: true, activities: [], unavailable: 'ravelry_rate_limited', retry_after: 40, ...(connection ? { connection } : {}) });
  const same = friendsPaged(first, trouble('account:aaaaaaaaaaaaaaaaaaaa'), 2);
  assert.deepEqual([same.found.activities.map(item => item.id), same.again, same.restart], [[1], true, undefined]);
  const moved = friendsPaged(first, trouble('account:bbbbbbbbbbbbbbbbbbbb'), 2);
  assert.deepEqual([moved.found.activities, moved.again, moved.restart], [[], false, true]);
  const unknown = friendsPaged(first, trouble(), 2);
  assert.deepEqual([unknown.found.activities.map(item => item.id), unknown.again, unknown.restart], [[1], true, undefined]);
  assert.equal(friendsAgain(trouble('account:aaaaaaaaaaaaaaaaaaaa'), 2), true, 'asked again, with Ravelry\'s break');
  const off = friendsPaged(first, friendsAnswered({ enabled: false, activities: [], unavailable: '' }), 2);
  assert.deepEqual([off.found.activities, off.restart], [[], undefined]);
});

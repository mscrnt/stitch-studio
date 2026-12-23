import test from 'node:test';
import assert from 'node:assert/strict';
import { favoritesAnswered, favoritesHaveMore, favoritesPaged, NO_FAVORITES, savedOn } from './favoritesAnswer.ts';

const pattern = (id, more = {}) => ({ id, name: `Invented favourite ${id}`, url: `https://www.ravelry.com/patterns/library/invented-${id}`,
  credit: 'Invented designer', free: null, craft: 'knitting', published: null, saved: '2026-12-01T15:00:00+00:00', ...more });

test('only patterns of the shape the server sends are shown, once each', () => {
  const found = favoritesAnswered({ enabled: true, page: 1, pages: 2, total: 30, unavailable: '', items: [
    pattern(1), pattern(1), pattern(2, { saved: 'not a time', free: 'yes' }), { id: 3, name: 'x', url: 'https://example.com/x' },
    { id: '4', name: 'x', url: 'https://www.ravelry.com/patterns/library/x' }, null, pattern(5, { name: '' }), pattern(6, { secret: 'kept' })] });
  assert.deepEqual(found.items.map(item => item.id), [1, 2, 6]);
  assert.equal(found.items[1].saved, null, 'no usable time is no time');
  assert.equal(found.items[1].free, null);
  assert.ok(!('secret' in found.items[2]), 'only the known fields cross');
  assert.deepEqual([found.page, found.pages, found.total, found.enabled], [1, 2, 30, true]);
  assert.deepEqual(favoritesAnswered(null), { ...NO_FAVORITES, page: 1, pages: 0, total: 0 });
  assert.equal(favoritesAnswered({ enabled: true, items: [], unavailable: 'ravelry_rate_limited', retry_after: 40 }).retryAfter, 40);
});

test('a later page adds to the list, trouble of the moment keeps it and asks again, a changed connection ends it', () => {
  const first = favoritesAnswered({ enabled: true, page: 1, pages: 3, items: [pattern(1), pattern(2)] });
  assert.deepEqual(favoritesPaged(NO_FAVORITES, first, 1), { found: first, again: false });
  const second = favoritesAnswered({ enabled: true, page: 2, pages: 3, items: [pattern(2), pattern(3)] });
  const grown = favoritesPaged(first, second, 2);
  assert.deepEqual(grown.found.items.map(item => item.id), [1, 2, 3]);
  assert.equal(grown.again, false);
  assert.ok(favoritesHaveMore(grown.found));
  for (const code of ['ravelry_rate_limited', 'ravelry_unavailable']) {
    const busy = favoritesPaged(grown.found, favoritesAnswered({ enabled: true, items: [], unavailable: code }), 3);
    assert.equal(busy.again, true, code);
    assert.equal(busy.found, grown.found, 'the patterns shown and the cursor stay');
  }
  for (const code of ['ravelry_reconnect', 'ravelry_connection_changed']) {
    const ended = favoritesPaged(grown.found, favoritesAnswered({ enabled: true, items: [], unavailable: code }), 3);
    assert.equal(ended.again, false, code);
    assert.deepEqual(ended.found.items, [], 'nothing that came through the old connection stays');
  }
  assert.equal(favoritesHaveMore({ page: 3, pages: 3 }), false);
});

test('the day it was saved is said in the reader\'s language, and nothing when unknown', () => {
  assert.match(savedOn('2026-12-01T15:00:00+00:00', 'en'), /2026/);
  assert.equal(savedOn(null, 'en'), '');
});

test('a page whose every entry was left out is still a page: the list goes on from it', () => {
  const empty = favoritesAnswered({ enabled: true, page: 1, pages: 3, total: 5, items: [{ id: 9, type: 'yarn' }] });
  assert.deepEqual(empty.items, []);
  assert.ok(favoritesHaveMore(empty), 'the next page stays reachable');
  const next = favoritesPaged(empty, favoritesAnswered({ enabled: true, page: 2, pages: 3, items: [] }), 2);
  assert.deepEqual([next.found.page, next.again], [2, false], 'an empty later page moves the cursor on');
  assert.ok(favoritesHaveMore(next.found));
});

test('ST-166 R1: a later page answered "not connected" clears the list, so the way to connect shows', () => {
  const shown = favoritesAnswered({ enabled: true, page: 1, pages: 3, total: 5, items: [pattern(1)] });
  const off = favoritesAnswered({ enabled: false, items: [], unavailable: '' });   // the connection went before the request
  const after = favoritesPaged(shown, off, 2);
  assert.equal(after.again, false, 'not trouble of the moment: nothing to ask again');
  assert.deepEqual([after.found.enabled, after.found.items, favoritesHaveMore(after.found)], [false, [], false], 'no cards and no More');
  // Controls: trouble of the moment keeps the cards, the cursor and Ravelry's break; a valid empty page moves on.
  const busy = favoritesPaged(shown, favoritesAnswered({ enabled: true, items: [], unavailable: 'ravelry_rate_limited', retry_after: 40 }), 2);
  assert.deepEqual([busy.again, busy.found], [true, shown]);
  const empty = favoritesPaged(shown, favoritesAnswered({ enabled: true, page: 2, pages: 3, items: [] }), 2);
  assert.deepEqual([empty.again, empty.found.page, empty.found.items.map(item => item.id)], [false, 2, [1]]);
});

test('ST-167: a later page of favourites through another connection starts the list again', () => {
  const first = favoritesAnswered({ enabled: true, items: [pattern(1)], page: 1, pages: 3, unavailable: '', connection: 'account:aaaaaaaaaaaaaaaaaaaa' });
  const same = favoritesPaged(first, favoritesAnswered({ enabled: true, items: [pattern(2)], page: 2, pages: 3, unavailable: '', connection: 'account:aaaaaaaaaaaaaaaaaaaa' }), 2);
  assert.deepEqual(same.found.items.map(item => item.id), [1, 2]);
  const other = favoritesPaged(first, favoritesAnswered({ enabled: true, items: [pattern(3)], page: 2, pages: 3, unavailable: '', connection: 'account:bbbbbbbbbbbbbbbbbbbb' }), 2);
  assert.deepEqual([other.found.items, other.again, other.restart], [[], false, true]);
});

test('ST-167 R1: trouble of a known new source clears the favourites; of the same source keeps them; unknown is no change', () => {
  const first = favoritesAnswered({ enabled: true, items: [pattern(1)], page: 1, pages: 3, unavailable: '', connection: 'account:aaaaaaaaaaaaaaaaaaaa' });
  const trouble = (connection) => favoritesAnswered({ enabled: true, items: [], unavailable: 'ravelry_unavailable', ...(connection ? { connection } : {}) });
  const same = favoritesPaged(first, trouble('account:aaaaaaaaaaaaaaaaaaaa'), 2);
  assert.deepEqual([same.found.items.map(item => item.id), same.again, same.restart], [[1], true, undefined]);
  const moved = favoritesPaged(first, trouble('account:bbbbbbbbbbbbbbbbbbbb'), 2);
  assert.deepEqual([moved.found.items, moved.again, moved.restart], [[], false, true]);
  const unknown = favoritesPaged(first, trouble(), 2);
  assert.deepEqual([unknown.found.items.map(item => item.id), unknown.again, unknown.restart], [[1], true, undefined]);
  const empty = favoritesPaged(first, favoritesAnswered({ enabled: true, items: [], page: 2, pages: 3, unavailable: '', connection: 'account:aaaaaaaaaaaaaaaaaaaa' }), 2);
  assert.deepEqual([empty.found.items.map(item => item.id), empty.found.page, empty.again], [[1], 2, false]);
});

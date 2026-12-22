// How Ravelry patterns take their place beside native Stitch Studio content: by the day Ravelry published them,
// and never by anything else.
import assert from 'node:assert/strict';
import test from 'node:test';
import { answered, dated, day, newestFirst, undated } from './discovery.ts';

const pattern = (id, published) => ({ id, name: `Invented ${id}`, credit: 'Invented designer', url: `https://www.ravelry.com/patterns/library/invented-${id}`, free: null, craft: 'crochet', published });

test('Latest holds both sources, newest first, with a day standing under the posts of that day', () => {
  const own = [{ at: '2026-12-22T09:30:00Z', key: 'post-today' }, { at: '2026-12-01T12:00:00Z', key: 'post-older' }];
  const found = [pattern(1, '2026-12-22'), pattern(2, '2026-12-10'), pattern(3, '2025-01-05')];
  const order = newestFirst([...own, ...dated(found).map(item => ({ at: item.published, key: `ravelry:${item.id}` }))]).map(entry => entry.key);
  assert.deepEqual(order, ['post-today', 'ravelry:1', 'ravelry:2', 'post-older', 'ravelry:3']);
});

test('two entries of one moment keep a steady order', () => {
  const entries = [{ at: '2026-12-22', key: 'b' }, { at: '2026-12-22', key: 'a' }];
  assert.deepEqual(newestFirst(entries).map(entry => entry.key), ['b', 'a']);
  assert.deepEqual(newestFirst([...entries].reverse()).map(entry => entry.key), ['b', 'a']);
  assert.deepEqual(entries.map(entry => entry.key), ['b', 'a'], 'the list it was given is left as it was');
});

test('a pattern without a day is a suggestion, never dated activity', () => {
  const found = [pattern(1, '2024-05-01'), pattern(2, null), pattern(3, '')];
  assert.deepEqual(dated(found).map(item => item.id), [1]);
  assert.deepEqual(undated(found).map(item => item.id), [2, 3]);
});

test('a day is read as that day, wherever one is', () => {
  assert.equal(day('2024-05-01', 'en'), 'May 1, 2024');
  assert.equal(day('2024-05-01', 'de'), '01.05.2024');
  assert.equal(day('not a day', 'en'), 'not a day');
});

test('an answer of another shape shows nothing', () => {
  assert.deepEqual(answered(undefined), { enabled: false, items: [], unavailable: '' });
  assert.deepEqual(answered({ enabled: true, items: 'all of them' }), { enabled: true, items: [], unavailable: '' });
  assert.deepEqual(answered({ enabled: true, items: [pattern(1, null), { id: 'x' }, null], unavailable: 7 }).items.map(item => item.id), [1]);
});


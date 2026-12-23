// How Ravelry patterns take their place beside native Stitch Studio content: by the day Ravelry published them,
// and never by anything else.
import assert from 'node:assert/strict';
import test from 'node:test';
import { answered, craftOf, dated, day, keepsCraft, listedPrice, mostFavourited, narrowed, newestFirst, undated } from './discovery.ts';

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


// ST-158: one narrowing for every list of a page, applied to what is already there.
test('a chosen craft keeps only what is known to be that craft, and All keeps everything', () => {
  const found = [{ ...pattern(1, null), craft: 'knitting' }, pattern(2, null), { ...pattern(3, null), craft: '' }, { ...pattern(4, null), craft: 'weaving' }];
  assert.deepEqual(narrowed(found, { craft: 'crochet' }).map(item => item.id), [2]);
  assert.deepEqual(narrowed(found, { craft: 'knitting' }).map(item => item.id), [1]);
  assert.deepEqual(narrowed(found, { craft: '' }).map(item => item.id), [1, 2, 3, 4], 'All');
  assert.deepEqual(narrowed(found, { craft: '', unknownToRavelry: true }), [], 'a choice Ravelry cannot be known to match');
  assert.deepEqual(narrowed(found, { craft: '', words: 'INVENTED 3' }).map(item => item.id), [3], 'words, as Community searches its own');
  assert.equal(keepsCraft(undefined, 'crochet'), false, 'a post of unknown craft is not shown as matching');
  assert.equal(keepsCraft(undefined, ''), true);
  assert.equal(craftOf('Crochet'), '', 'only the words this app knows');
});

test('a listed price is shown only when it is known for certain, in its own currency', () => {
  assert.equal(listedPrice({ free: false, price: '5.00', currency: 'USD' }, 'en'), '$5.00');
  assert.equal(listedPrice({ free: null, price: '5.00', currency: 'EUR' }, 'de'), '5,00 €');
  for (const item of [{ free: true, price: '5.00', currency: 'USD' }, { free: false, price: '0.00', currency: 'USD' },
    { free: false, price: null, currency: 'USD' }, { free: false, price: '5.00', currency: null }, { free: false },
    { free: false, price: '5', currency: 'USD' }, { free: false, price: '5.00', currency: 'usd' }, { free: false, price: 5, currency: 'USD' },
    { free: false, price: '5.00', currency: 'ZZZ' }]) assert.equal(listedPrice(item, 'en'), '', JSON.stringify(item));
  assert.equal(listedPrice({ free: false, price: '5.00', currency: 'ZZZ' }, 'en'), '', 'a code Intl does not take is unknown');
});

test('an answer from before prices, or from a kept entry without them, shows no price', () => {
  const older = answered({ enabled: true, items: [{ ...pattern(1, null), free: false }], unavailable: '' });
  assert.equal(older.items[0].price, undefined);
  assert.equal(listedPrice(older.items[0], 'en'), '');
});

test('ST-164: the most favourited are the counted ones, most first, five at most', () => {
  const items = [7, null, 40, 3, undefined, 40, 0, 12, 9, -1, 2.5].map((favorites, at) => ({ ...pattern(at + 1, null), favorites }));
  assert.deepEqual(mostFavourited(items).map(item => [item.id, item.favorites]), [[3, 40], [6, 40], [8, 12], [9, 9], [1, 7]]);
  assert.deepEqual(mostFavourited(items, 2).map(item => item.id), [3, 6]);
  // Without counts there is nothing to rank.
  assert.deepEqual(mostFavourited([pattern(1, null), { ...pattern(2, null), favorites: null }]), []);
});

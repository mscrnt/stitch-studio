// How Ravelry patterns take their place beside native Stitch Studio content: by the day Ravelry published them,
// and never by anything else.
import assert from 'node:assert/strict';
import test from 'node:test';
import { answered, coverOf, coverPath, craftOf, dated, day, discoveryPaged, keepsCraft, listed, listedPrice, mostFavourited, narrowed, newestFirst, throughApp, undated } from './discovery.ts';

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

const found167 = (id, extra = {}) => ({ id, name: `Invented ${id}`, credit: 'Invented designer', url: `https://www.ravelry.com/patterns/library/p${id}`,
  free: null, craft: 'crochet', published: null, ...extra });

test('ST-167: a cover keeps only its closed shape, and its shape stays within what a card shows', () => {
  const found = answered({ enabled: true, unavailable: '', next: '2.2', items: [
    found167(1, { cover: { id: 10, credit: 'Invented photographer', ratio: 0.2, from: 'crochet', page: 1, url: 'https://images4-a.ravelrycache.com/x.jpg' } }),
    found167(2, { cover: { id: 20, credit: 5, ratio: Infinity, from: 'knitting', page: 3 } }),
    found167(3, { cover: { id: 30, from: 'yarns', page: 1 } }), found167(4, { cover: { id: 0, from: 'crochet', page: 1 } }),
    found167(5, { cover: { id: 50, from: 'crochet', page: 1001 } })] });
  assert.deepEqual(found.items[0].cover, { id: 10, credit: 'Invented photographer', ratio: 0.8, from: 'crochet', page: 1 }, 'no address, ever');
  assert.deepEqual(found.items[1].cover, { id: 20, credit: '', ratio: null, from: 'knitting', page: 3 });
  assert.deepEqual(found.items.slice(2).map(item => 'cover' in item), [false, false, false]);
  assert.equal(found.next, '2.2');
  assert.equal(coverPath(found.items[0].cover, 1), '/integrations/ravelry/covers/crochet/1/1/10');
  assert.equal(coverOf({ id: 1, from: 'friends', page: 1, ratio: 3 }).ratio, 1.91);
  assert.equal(answered({ enabled: true, items: [], unavailable: '', next: '../x' }).next, null, 'a cursor of another shape ends the list');
  assert.equal('next' in answered({ enabled: true, items: [], unavailable: 'ravelry_unavailable' }), false);
});

test('ST-167: later pages of discovery: a seed in trouble keeps its page, nothing-came keeps the cursor, an empty page goes on', () => {
  const first = answered({ enabled: true, unavailable: '', next: '2.2', items: [found167(1), found167(2)] });
  // One seed in trouble: the other's cards come, the failed seed's page stays in the cursor.
  const partial = discoveryPaged(first, answered({ enabled: true, unavailable: '', next: '2.3', items: [found167(2), found167(21)] }), '2.2');
  assert.deepEqual(partial.found.items.map(item => item.id), [1, 2, 21], 'no card twice');
  assert.equal(partial.again, false);
  assert.equal(partial.found.next, '2.3');
  // Both in trouble: nothing came, so the cards and the cursor stay, and Ravelry's break is passed on.
  const failed = discoveryPaged(partial.found, answered({ enabled: true, unavailable: 'ravelry_rate_limited', retry_after: 30, items: [] }), '2.3');
  assert.equal(failed.again, true);
  assert.deepEqual((failed.found.items.map(item => item.id)), [1, 2, 21]);
  assert.equal((failed.found.next), '2.3');
  assert.equal(failed.found.retryAfter, 30);
  // Recovered, then a valid page whose rows all projected out still goes on, then the end.
  const empty = discoveryPaged(failed.found, answered({ enabled: true, unavailable: '', next: '3.4', items: [] }), '2.3');
  assert.equal((empty.again), false);
  assert.equal(empty.found.next, '3.4');
  assert.equal(empty.found.items.length, 3);
  const end = discoveryPaged(empty.found, answered({ enabled: true, unavailable: '', next: null, items: [found167(31)] }), '3.4');
  assert.equal(end.found.next, null);
  assert.equal(end.found.items.length, 4);
});

test('ST-167: Ravelry off, or a connection to make again or that changed, keeps nothing of the remote list', () => {
  const first = answered({ enabled: true, unavailable: '', next: '2.2', items: [found167(1, { cover: { id: 10, from: 'crochet', page: 1 } })] });
  for (const answer of [{ enabled: false, items: [], unavailable: '' }, { enabled: true, items: [], unavailable: 'ravelry_reconnect' },
    { enabled: true, items: [], unavailable: 'ravelry_connection_changed' }]) {
    const ended = discoveryPaged(first, answered(answer), '2.2');
    assert.deepEqual(ended.found.items, [], JSON.stringify(answer));
    assert.equal(ended.again, false);
    assert.equal(ended.found.next ?? null, null);
  }
  assert.deepEqual(discoveryPaged(first, answered({ enabled: true, items: [found167(9)], unavailable: '', next: null })).found.items.map(item => item.id), [9],
    'a first page starts the list anew');
});

test('ST-167: a later page through another connection is never added to the list; the list starts again', () => {
  assert.equal(answered({ enabled: true, items: [], next: '2.2', connection: 'account:aaaaaaaaaaaaaaaaaaaa' }).connection, 'account:aaaaaaaaaaaaaaaaaaaa');
  assert.equal(answered({ enabled: true, items: [], next: '2.2', connection: 'app:cccccccccccccccccccc' }).connection, 'app:cccccccccccccccccccc');
  for (const odd of ['account:12', 'account:AAAAAAAAAAAAAAAAAAAA', 'app', 'user-7', 7, null]) assert.equal('connection' in answered({ enabled: true, items: [], connection: odd }), false, String(odd));
  const first = answered({ enabled: true, items: [found167(1)], next: '2.2', connection: 'account:aaaaaaaaaaaaaaaaaaaa' });
  const same = discoveryPaged(first, answered({ enabled: true, items: [found167(2)], next: '3.3', connection: 'account:aaaaaaaaaaaaaaaaaaaa' }), '2.2');
  assert.deepEqual([same.found.items.map(item => item.id), same.restart], [[1, 2], undefined]);
  const other = discoveryPaged(first, answered({ enabled: true, items: [found167(3)], next: '3.3', connection: 'account:bbbbbbbbbbbbbbbbbbbb' }), '2.2');
  assert.deepEqual([other.found.items, other.again, other.restart], [[], false, true], 'nothing of either: the first page again');
  const app = discoveryPaged(first, answered({ enabled: true, items: [found167(3)], next: '3.3', connection: 'app:cccccccccccccccccccc' }), '2.2');
  assert.equal(app.restart, true, 'the read-only app in place of her own connection');
  const trouble = discoveryPaged(first, answered({ enabled: true, items: [], unavailable: 'ravelry_unavailable' }), '2.2');
  assert.deepEqual([trouble.found.items.map(item => item.id), trouble.again, trouble.restart], [[1], true, undefined], 'trouble keeps the cursor as before');
  const cover = { id: 10, credit: '', ratio: 1, from: 'crochet', page: 1 };
  assert.deepEqual(listed([found167(1, { cover })], 4, 'account:aaaaaaaaaaaaaaaaaaaa')[0].cover, { ...cover, list: 4, via: 'account:aaaaaaaaaaaaaaaaaaaa' }, 'a cover knows its list and connection');
});

test('ST-167 R1: trouble of the same source keeps the list; trouble of a known new source clears it first; an unknown source is no change', () => {
  const first = answered({ enabled: true, items: [found167(1)], next: '2.2', connection: 'account:aaaaaaaaaaaaaaaaaaaa' });
  for (const [code, wait] of [['ravelry_rate_limited', 42], ['ravelry_unavailable', undefined]]) {
    const same = discoveryPaged(first, answered({ enabled: true, items: [], unavailable: code, retry_after: wait, connection: 'account:aaaaaaaaaaaaaaaaaaaa' }), '2.2');
    assert.deepEqual([same.found.items.map(item => item.id), same.found.next, same.found.retryAfter, same.again, same.restart], [[1], '2.2', wait, true, undefined], code);
    const moved = discoveryPaged(first, answered({ enabled: true, items: [], unavailable: code, retry_after: wait, connection: 'account:bbbbbbbbbbbbbbbbbbbb' }), '2.2');
    assert.deepEqual([moved.found.items, moved.found.next, moved.again, moved.restart], [[], undefined, false, true], `${code} of another source`);
    const unknown = discoveryPaged(first, answered({ enabled: true, items: [], unavailable: code }), '2.2');
    assert.deepEqual([unknown.found.items.map(item => item.id), unknown.again, unknown.restart], [[1], true, undefined], `${code}, source not said`);
  }
  const empty = discoveryPaged(first, answered({ enabled: true, items: [], next: '3.3', connection: 'account:aaaaaaaaaaaaaaaaaaaa' }), '2.2');
  assert.deepEqual([empty.found.items.map(item => item.id), empty.found.next, empty.again], [[1], '3.3', false], 'a valid empty page goes on');
  const off = discoveryPaged(first, answered({ enabled: false, items: [], unavailable: '' }), '2.2');
  assert.deepEqual([off.found.items, off.found.enabled, off.restart], [[], false, undefined], 'off keeps nothing');
  const app = answered({ enabled: true, items: [found167(1)], next: '2.2', connection: 'app:cccccccccccccccccccc' });
  assert.equal(discoveryPaged(app, answered({ enabled: true, items: [found167(2)], next: '3.3', connection: 'app:dddddddddddddddddddd' }), '2.2').restart, true, 'new settings of the read-only app');
});

test('ST-198: only a list that came through the read-only app is told to connect for pictures', () => {
  assert.equal(throughApp({ connection: `app:${'a'.repeat(20)}` }), true);
  for (const connection of [`account:${'a'.repeat(20)}`, undefined, '', 'app:short', `app:${'A'.repeat(20)}`])
    assert.equal(throughApp({ connection }), false, String(connection));
});

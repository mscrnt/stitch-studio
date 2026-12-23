import assert from 'node:assert/strict';
import test from 'node:test';
import { patternAnswered } from './patternAnswer.ts';

const invented = (extra = {}) => ({
  source: 'account',
  pattern: {
    id: 41, name: 'Invented Cowl', url: 'https://www.ravelry.com/patterns/library/invented-cowl', credit: 'Invented Designer',
    craft: 'knitting', published: '2026-11-02', free: false, price: '6.00', currency: 'USD', weight: 'DK', gauge: '22',
    row_gauge: '30', gauge_divisor: 4, gauge_pattern: 'stockinette', yardage: 250, yardage_max: 300, sizes: 'S, M, L',
    favorites: 12, description: ['First paragraph.', 'Second paragraph.'], ...extra,
  },
});

test('ST-165: the details of the very pattern asked for, in the shape the server sends', () => {
  const found = patternAnswered(invented(), 41);
  assert.equal(found.source, 'account');
  assert.equal(found.pattern.name, 'Invented Cowl');
  assert.equal(found.pattern.gauge_divisor, 4);
  assert.deepEqual(found.pattern.description, ['First paragraph.', 'Second paragraph.']);
});

test('ST-165: another pattern, an address off Ravelry or no pattern at all is no answer', () => {
  assert.equal(patternAnswered(invented(), 42), null);
  assert.equal(patternAnswered(invented({ url: 'https://example.invalid/patterns/library/x' }), 41), null);
  assert.equal(patternAnswered(invented({ url: 'javascript:alert(1)' }), 41), null);
  assert.equal(patternAnswered(null, 41), null);
  assert.equal(patternAnswered({ pattern: 'text' }, 41), null);
});

test('ST-165: facts of the wrong kind are left out, never shown as something else', () => {
  const found = patternAnswered(invented({ craft: 'weaving', published: 'soon', price: '6 dollars', currency: 'usd', gauge_divisor: 3,
    yardage: -5, favorites: 1.5, free: 'yes', description: ['Kept', 7, '', { html: '<b>no</b>' }] }), 41).pattern;
  assert.equal(found.craft, '');
  assert.equal(found.published, null);
  assert.equal(found.price, null);
  assert.equal(found.currency, null);
  assert.equal(found.gauge_divisor, null);
  assert.equal(found.yardage, null);
  assert.equal(found.favorites, null);
  assert.equal(found.free, null);
  assert.deepEqual(found.description, ['Kept']);
});

test('ST-165: without the member\'s own connection the answer is the app\'s, and carries no description it was not given', () => {
  const found = patternAnswered({ source: 'app', pattern: { ...invented().pattern, description: undefined } }, 41);
  assert.equal(found.source, 'app');
  assert.deepEqual(found.pattern.description, []);
  assert.equal(patternAnswered({ source: 'anything', pattern: invented().pattern }, 41).source, 'app');
});

test('ST-165: photos are numbers and credits only, at most six, and only with the member\'s own connection', () => {
  const photos = [{ id: 9, credit: 'Invented photographer', url: 'https://images4-a.ravelrycache.com/9.jpg' }, { id: 9, credit: 'again' },
    { id: 'x' }, { id: 1.5 }, { id: 0 }, null, ...[1, 2, 3, 4, 5, 6, 7].map(id => ({ id, credit: 7 }))];
  const found = patternAnswered(invented({ photos }), 41).pattern.photos;
  assert.deepEqual(found, [{ id: 9, credit: 'Invented photographer' }, ...[1, 2, 3, 4, 5].map(id => ({ id, credit: '' }))]);
  assert.ok(!JSON.stringify(found).includes('ravelrycache'), 'no address is kept, even one the server should not have sent');
  assert.deepEqual(patternAnswered({ source: 'app', pattern: { ...invented().pattern, photos } }, 41).pattern.photos, []);
  assert.deepEqual(patternAnswered(invented({ photos: 'many' }), 41).pattern.photos, []);
});

import assert from 'node:assert/strict';
import test from 'node:test';
import {
  bindingOf, boxValid, confirmRows, freshId, inkOn, keyFor, operationName, parseRepeatTimes, repeatTimes, runsOf, sameReview, sizesFrom, toPage, toShown,
  withBinding, withCell, withColourPair, withRepeat, withRow, withTyped, withoutRepeat,
} from './chartModel.ts';

const review = (patch = {}) => ({
  grid: null, construction: null, craft: null, terminology: null, title: '', title_ref: null, sizes: { set: [], applies: 'all' },
  typed: [], legend: [], distinct: [], merge: [], rows: [], repeats: [], counts: [], cells: [], notes: '', outdated: 0, ...patch,
});
const observed = [
  { id: 'o1', kind: 'fill', rgb: [200, 30, 30], text: null, cells: 3, spread: 0 },
  { id: 'o2', kind: 'fill', rgb: [250, 250, 250], text: null, cells: 1, spread: 0 },
  { id: 'o3', kind: 'glyph', rgb: null, text: '/', cells: 0, spread: 0 },
];

test('repeat counts keep size labels, zero and unknown distinct', () => {
  assert.equal(repeatTimes({ count: 0 }, [], 'unknown'), '0');
  assert.equal(repeatTimes({ unknown: 'unstated' }, [], 'unknown'), 'unknown');
  assert.equal(repeatTimes({ per_size: [0, null, 3] }, ['S', 'M', 'L'], 'unknown'), 'S: 0, M: unknown, L: 3');
  assert.deepEqual(parseRepeatTimes('0, ?, 3', ['S', 'M', 'L']), { per_size: [0, null, 3] });
  for (const value of ['', '2,,3', '-1', '1.5', '10001']) assert.equal(parseRepeatTimes(value, []), null, value);
});
const doc = (patch = {}) => ({
  detection: { observed, texts: [{ id: 't1', text: 'Red', box: [0, 0, 1, 1] }], grid: { columns: 4, rows: 2 } },
  derived: { cells: [['o1', 'o1', 'o2', 'o1'], ['o2', 'o2', 'o2', 'o2']], counts: [], corrections: [] },
  review: review(patch),
});

test('free ids skip the ones taken', () => {
  assert.equal(freshId('l', []), 'l1');
  assert.equal(freshId('l', [{ id: 'l1' }, { id: 'l3' }]), 'l2');
});

test('binding an observation moves it, drops empty entries and keeps side meanings only for symbols', () => {
  let next = withBinding(review(), 'o1', { kind: 'colour', label: 't1', key: 'A', rs: 'k', ws: 'p' });
  assert.deepEqual(next.legend, [{ kind: 'colour', label: 't1', key: 'A', rs: null, ws: null, id: 'l1', observed: ['o1'] }]);
  next = withBinding(next, 'o1', { kind: 'symbol', label: null, key: '/', rs: 'k2tog', ws: null });
  assert.equal(next.legend.length, 1);
  assert.equal(bindingOf(next, 'o1').rs, 'k2tog');
  assert.deepEqual(withBinding(next, 'o1', null).legend, []);
});

test('typed words are added with their own id and trimmed', () => {
  const [next, id] = withTyped(review({ typed: [{ id: 'y1', text: 'a', box: [0, 0, 1, 1] }] }), '  Main colour ', [1, 2, 3, 4]);
  assert.equal(id, 'y2');
  assert.deepEqual(next.typed.at(-1), { id: 'y2', text: 'Main colour', box: [1, 2, 3, 4] });
});

test('rows confirmed flat alternate sides from the bottom; rounds are all right side', () => {
  const flat = confirmRows(review(), 3, 'rs', 'flat');
  assert.equal(flat.construction, 'flat');
  assert.deepEqual(flat.rows.map(r => [r.row, r.printed, r.side, r.direction, r.basis]), [
    [1, 3, 'rs', 'right_to_left', 'confirmed'], [2, 2, 'ws', 'left_to_right', 'confirmed'], [3, 1, 'rs', 'right_to_left', 'confirmed'],
  ]);
  assert.deepEqual(confirmRows(review(), 2, 'ws', 'flat').rows.map(r => r.side), ['rs', 'ws']);
  assert.deepEqual(confirmRows(review(), 3, 'ws', 'round').rows.map(r => r.side), ['rs', 'rs', 'rs']);
  const changed = withRow(flat, { ...flat.rows[1], side: 'rs', direction: 'right_to_left' });
  assert.deepEqual(changed.rows.map(r => r.row), [1, 2, 3]);
  assert.equal(changed.rows[1].side, 'rs');
});

test('rows read as runs, in the worked direction once known', () => {
  const bound = withBinding(review(), 'o1', { kind: 'colour', label: 't1', key: 'A', rs: null, ws: null });
  const drawn = { ...doc(), review: bound };
  assert.deepEqual(runsOf(drawn, 1).map(r => [r.count, r.key, r.label]), [[2, 'A', 'Red'], [1, '?', ''], [1, 'A', 'Red']]);
  const worked = { ...drawn, review: confirmRows(bound, 2, 'rs', 'flat') };
  assert.equal(worked.review.rows[0].direction, 'left_to_right');
  assert.deepEqual(runsOf(worked, 1).map(r => r.count), [2, 1, 1]);
  const backwards = { ...drawn, review: withRow(bound, { row: 1, printed: 2, side: 'rs', direction: 'right_to_left', basis: 'confirmed', text: null }) };
  assert.deepEqual(runsOf(backwards, 1).map(r => r.count), [1, 1, 2]);
  assert.deepEqual(runsOf(drawn, 3), []);
});

test('a corrected cell replaces an earlier correction, keeps order and can be taken back', () => {
  let next = withCell(review(), 2, 1, { observed: 'o1', note: ' smudge ' });
  next = withCell(next, 1, 3, { observed: 'o1', note: 'blot' });
  next = withCell(next, 2, 1, { observed: 'o2', note: 'checked' });
  assert.deepEqual(next.cells, [{ row: 1, column: 3, observed: 'o1', note: 'blot' }, { row: 2, column: 1, observed: 'o2', note: 'checked' }]);
  assert.deepEqual(withCell(next, 1, 3, null).cells.map(c => c.row), [2]);
});

test('repeats get ids and order; removing one frees what was inside it', () => {
  let next = withRepeat(review(), { axis: 'horizontal', columns: [1, 4], rows: [1, 2], times: { count: 2 }, within: null, text: null });
  next = withRepeat(next, { axis: 'horizontal', columns: [1, 2], rows: [1, 1], times: { unknown: 'unstated' }, within: 'r1', text: null });
  assert.deepEqual(next.repeats.map(r => [r.id, r.order, r.within]), [['r1', 1, null], ['r2', 2, 'r1']]);
  const left = withoutRepeat(next, 'r1');
  assert.deepEqual(left.repeats.map(r => [r.id, r.within]), [['r2', null]]);
  assert.equal(withRepeat(left, { axis: 'vertical', columns: [1, 4], rows: [1, 1], times: { per_size: [0, 1] }, within: null, text: null }).repeats.at(-1).order, 3);
});

test('near colours are told apart or merged, never both, and a merged colour is unbound', () => {
  const bound = withBinding(review(), 'o2', { kind: 'background', label: null, key: '.', rs: null, ws: null });
  const distinct = withColourPair(bound, ['o2', 'o1'], 'distinct');
  assert.deepEqual(distinct.distinct, [['o1', 'o2']]);
  const merged = withColourPair(distinct, ['o1', 'o2'], 'merge');
  assert.deepEqual(merged.distinct, []);
  assert.deepEqual(merged.merge, [{ from: 'o2', into: 'o1' }]);
  assert.equal(bindingOf(merged, 'o2'), undefined);
  assert.deepEqual(withColourPair(merged, ['o1', 'o2'], 'distinct').merge, []);
  assert.ok(sameReview(merged, structuredClone(merged)));
  assert.ok(!sameReview(merged, distinct));
});

test('sizes keep the typed order without repeats or blanks', () => {
  assert.deepEqual(sizesFrom(' S, M ,, L, M '), ['S', 'M', 'L']);
  assert.deepEqual(sizesFrom(''), []);
  assert.equal(sizesFrom(Array.from({ length: 20 }, (_, i) => `s${i}`).join(',')).length, 12);
});

test('a drawn rectangle maps to the page and back, any corner first, kept inside it', () => {
  const shown = { width: 300, height: 400 }, frame = { width: 600, height: 800 };
  assert.deepEqual(toPage([150, 200, 30, 40], shown, frame), [60, 80, 300, 400]);
  assert.deepEqual(toPage([-10, -5, 400, 500], shown, frame), [0, 0, 600, 800]);
  assert.deepEqual(toShown([60, 80, 300, 400], shown, frame), [30, 40, 150, 200]);
  assert.ok(boxValid([0, 0, 600, 800], frame));
  assert.ok(!boxValid([0, 0, 3, 800], frame));
  assert.ok(!boxValid([0, 0, 601, 800], frame));
  assert.ok(!boxValid(null, frame));
});

test('terms are shown as the chart names them, never converted', () => {
  assert.equal(operationName('short', 'us'), 'sc');
  assert.equal(operationName('short', 'uk'), 'dc');
  assert.equal(operationName('tall', 'uk'), 'tr');
  assert.equal(operationName('k2tog', 'not_applicable'), 'k2tog');
  assert.equal(inkOn([255, 255, 255]), '#111');
  assert.equal(inkOn([0, 0, 0]), '#fff');
});

test('a legend key starts as the symbol, or as a letter in the order colours were read', () => {
  assert.equal(keyFor(observed[2], 2), '/');
  assert.equal(keyFor(observed[0], 0), 'A');
  assert.equal(keyFor(observed[1], 25), 'Z');
  assert.equal(keyFor(observed[1], 26), 'C27');
  assert.equal(keyFor({ ...observed[2], text: 'longer than eight' }, 0).length, 8);
});

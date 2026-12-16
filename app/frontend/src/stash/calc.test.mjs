import assert from 'node:assert/strict';
import test from 'node:test';
import {
  area, fromCm, q, resize, shape, shorten, stitchesFor, toCm, toNumber, typed, typedCount, whole, yarnForArea, yarnForSquares,
} from './calc.ts';

const near = (value, wanted, margin = 1e-6) => assert.ok(Math.abs(toNumber(value) - wanted) < margin, `${toNumber(value)} is not ${wanted}`);

test('typed numbers are taken exactly or not at all', () => {
  assert.deepEqual(typed('0.1'), q(1, 10));
  assert.deepEqual(typed(' 2,50 '), q(5, 2));
  for (const text of ['', '0', '0.000', '-1', '+1', '1e3', '1.2345', '1.', '.5', 'NaN', 'Infinity', '1 000', '1,000.5', '12345678', '٣'])
    assert.equal(typed(text), null, text);
  assert.equal(typedCount('120'), 120);
  for (const text of ['0', '-3', '1.5', '10001', '', 'x']) assert.equal(typedCount(text), null, text);
});

test('inches and centimetres convert exactly, both ways', () => {
  assert.deepEqual(toCm(q(4), 'in'), q(1016, 100));
  assert.deepEqual(fromCm(toCm(q(7, 3), 'in'), 'in'), q(7, 3));
  assert.deepEqual(toCm(q(4), 'cm'), q(4));
});

test('rounding goes the way it says', () => {
  assert.deepEqual(['nearest', 'up', 'down'].map(way => whole(q(5, 2), way)), [3, 3, 2]);
  assert.deepEqual(['nearest', 'up', 'down'].map(way => whole(q(7, 3), way)), [2, 3, 2]);
  assert.deepEqual(['nearest', 'up', 'down'].map(way => whole(q(4), way)), [4, 4, 4]);
});

test('stitches for a size, from a measured swatch', () => {
  // 18 stitches over 10 cm, 50 cm wanted.
  assert.deepEqual(stitchesFor(q(50), q(18), q(10), 'nearest'), { exact: q(90), count: 90, size: q(50) });
  // A swatch that was not 10 cm: 15 stitches over 8.5 cm, 42 cm wanted = 74.1176…
  const fit = stitchesFor(q(42), q(15), q(85, 10), 'up');
  assert.deepEqual(fit.exact, q(1260, 17));
  assert.equal(fit.count, 75);
  assert.deepEqual(fit.size, q(425, 10));
  // Multiple of 6 plus 2: 86 (14 repeats) is 47.8 cm, 92 is 51.1 cm.
  assert.equal(stitchesFor(q(50), q(18), q(10), 'down', 6, 2).count, 86);
  assert.equal(stitchesFor(q(50), q(18), q(10), 'nearest', 6, 2).count, 92);
  assert.equal(stitchesFor(q(50), q(18), q(10), 'up', 6, 2).count, 92);
  // 20 inches at 18 stitches over 4 inches, also when the swatch was measured in centimetres.
  assert.equal(stitchesFor(toCm(q(20), 'in'), q(18), toCm(q(4), 'in'), 'nearest').count, 90);
  assert.equal(stitchesFor(q(1, 10), q(18), q(10), 'down').count, 1);   // never nothing
});

test('a pattern count at another gauge', () => {
  assert.deepEqual(resize(120, q(20), q(18), 'nearest'), { exact: q(108), count: 108 });
  assert.equal(resize(100, q(22), q(19), 'up').count, 87);     // 86.36…
  assert.equal(resize(100, q(22), q(19), 'nearest').count, 86);
});

/** Work the printed instructions stitch by stitch, knowing only what an increase and a decrease are. */
function work(result) {
  let [used, made] = [result.tail, result.tail];
  for (const { stretches, times } of shorten(result.plain))
    for (let round = 0; round < times; round += 1)
      for (const stretch of stretches)
        for (let turn = 0; turn < stretch.times; turn += 1) {
          used += stretch.plain + (result.kind === 'increase' ? 1 : 2);
          made += stretch.plain + (result.kind === 'increase' ? 2 : 1);
        }
  return [used, made];
}

test('every possible shaping uses and makes exactly the stitches it promises, evenly', () => {
  let checked = 0;
  for (let start = 1; start <= 60; start += 1) {
    for (let target = 1; target <= 125; target += 1) {
      for (const worked of ['round', 'row']) {
        const result = shape(start, target, worked);
        if (target === start) { assert.deepEqual(result, { problem: 'same' }); continue; }
        if (target > 2 * start) { assert.deepEqual(result, { problem: 'too_many_increases', nearest: 2 * start }); continue; }
        if (target < start / 2) { assert.deepEqual(result, { problem: 'too_many_decreases', nearest: Math.ceil(start / 2) }); continue; }
        assert.deepEqual(work(result), [start, target], `${start} to ${target}, ${worked}`);
        const gaps = worked === 'round' ? result.plain : [result.plain[0] + result.tail, ...result.plain.slice(1)];
        assert.ok(Math.max(...gaps) - Math.min(...gaps) <= 1, `${start} to ${target} is uneven: ${gaps}`);
        assert.ok(result.plain.every(value => value >= 0) && result.tail >= 0);
        if (worked === 'row') assert.ok(Math.abs(result.plain[0] - result.tail) <= 1);
        checked += 1;
      }
    }
  }
  assert.ok(checked > 5000);
});

test('familiar rounds read the familiar way', () => {
  assert.deepEqual(shorten(shape(18, 24, 'round').plain), [{ stretches: [{ plain: 2, times: 1 }], times: 6 }]);   // (2 sc, inc) × 6
  assert.deepEqual(shorten(shape(6, 12, 'round').plain), [{ stretches: [{ plain: 0, times: 1 }], times: 6 }]);    // inc × 6
  assert.deepEqual(shorten(shape(24, 18, 'round').plain), [{ stretches: [{ plain: 2, times: 1 }], times: 6 }]);   // (2 sc, dec) × 6
  assert.deepEqual(shorten(shape(100, 80, 'round').plain), [{ stretches: [{ plain: 3, times: 1 }], times: 20 }]); // not "work 5, decrease"
  assert.deepEqual(shorten(shape(22, 26, 'round').plain), [{ stretches: [{ plain: 4, times: 1 }, { plain: 5, times: 1 }], times: 2 }]);
});

test('areas match the textbook formulas', () => {
  near(area({ shape: 'blanket', width: q(100), height: q(150) }), 15000);
  const around = q(30);
  const radius = 30 / (2 * Math.PI);
  near(area({ shape: 'sphere', around }), 4 * Math.PI * radius ** 2);
  near(area({ shape: 'tube', around, height: q(12), ends: 0 }), 360);
  near(area({ shape: 'tube', around, height: q(12), ends: 2 }), 360 + 2 * Math.PI * radius ** 2);
  near(area({ shape: 'cone', around, height: q(12), ends: 0 }), Math.PI * radius * Math.hypot(radius, 12), 1e-4);
  near(area({ shape: 'cone', around, height: q(12), ends: 1 }), Math.PI * radius * Math.hypot(radius, 12) + Math.PI * radius ** 2, 1e-4);
  near(area({ shape: 'hat', around: q(56), height: q(22) }), 56 * (22 - 56 / (2 * Math.PI)) + 56 ** 2 / (4 * Math.PI));
  near(area({ shape: 'hat', around: q(56), height: q(5) }), 56 ** 2 / (4 * Math.PI));   // lower than its own crown
});

test('yarn estimates round up and count skeins', () => {
  // A 10 × 10 cm swatch of 4.2 g, a 100 × 150 cm blanket, 10 % more: 693 g, 14 skeins of 50 g.
  const blanket = yarnForArea(q(15000), q(100), q(42, 10), 10, q(50));
  assert.deepEqual([blanket.exact, blanket.amount, blanket.skeins], [q(693), 693, 14]);
  assert.equal(yarnForArea(q(15000), q(100), q(42, 10), 0).amount, 630);
  assert.equal(yarnForArea(q(15001), q(100), q(42, 10), 0).amount, 631);
  assert.equal(yarnForArea(q(1), q(1), q(1), 0).skeins, null);
  // 48 squares of 12.5 g are exactly 600 g; with 15 % for joining 690 g, 7 skeins of 100 g.
  assert.deepEqual([yarnForSquares(48, q(125, 10), 0, q(100)).skeins, yarnForSquares(48, q(125, 10), 15, q(100)).amount], [6, 690]);
});

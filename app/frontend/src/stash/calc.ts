/**
 * The calculators. Pure functions on exact fractions: nothing here talks to the server or changes stock.
 * Every result that is rounded says which way, and every estimate lists what it assumes.
 */

export interface Q { n: bigint; d: bigint }   // always reduced, d > 0

const gcd = (a: bigint, b: bigint): bigint => (b ? gcd(b, a % b) : a < 0n ? -a : a);
export function q(n: bigint | number, d: bigint | number = 1n): Q {
  let [top, bottom] = [BigInt(n), BigInt(d)];
  if (!bottom) throw new RangeError('division by zero');
  if (bottom < 0n) [top, bottom] = [-top, -bottom];
  const common = gcd(top, bottom) || 1n;
  return { n: top / common, d: bottom / common };
}
export const add = (a: Q, b: Q) => q(a.n * b.d + b.n * a.d, a.d * b.d);
export const mul = (...all: Q[]) => all.reduce((a, b) => q(a.n * b.n, a.d * b.d));
export const div = (a: Q, b: Q) => q(a.n * b.d, a.d * b.n);
export const less = (a: Q, b: Q) => a.n * b.d < b.n * a.d;

export type Rounding = 'nearest' | 'up' | 'down';
export function whole(a: Q, rounding: Rounding = 'nearest'): number {   // for values that are not negative
  if (rounding === 'nearest') return Number((2n * a.n + a.d) / (2n * a.d));
  return Number(rounding === 'down' ? a.n / a.d : (a.n + a.d - 1n) / a.d);
}
export const toNumber = (a: Q) => Number(a.n) / Number(a.d);

/** What a person typed, with a decimal point or comma. Null when it is not a plain positive number. */
export function typed(text: string, decimals = 3): Q | null {
  const match = /^(\d{1,7})(?:[.,](\d+))?$/.exec(text.trim());
  if (!match || (match[2]?.length ?? 0) > decimals) return null;
  const scale = 10n ** BigInt(match[2]?.length ?? 0);
  const value = q(BigInt(match[1]! + (match[2] ?? '')), scale);
  return value.n ? value : null;
}
/** The same for a count of stitches. */
export function typedCount(text: string, highest = 10_000): number | null {
  const value = /^\d{1,6}$/.test(text.trim()) ? Number(text) : 0;
  return value >= 1 && value <= highest ? value : null;
}

// ── Length ───────────────────────────────────────────────────────────────────

export type Length = 'cm' | 'in';
const CM_PER_INCH = q(254, 100);   // exact by definition
export const toCm = (value: Q, unit: Length) => (unit === 'in' ? mul(value, CM_PER_INCH) : value);
export const fromCm = (value: Q, unit: Length) => (unit === 'in' ? div(value, CM_PER_INCH) : value);

// ── 1. Gauge and resizing ────────────────────────────────────────────────────

export interface Fit { exact: Q; count: number; size: Q }

/**
 * How many stitches (or rows) give a size, from a measured swatch.
 * With a repeat, the count is a multiple of `multiple` plus `extra`. `size` is what that count really measures.
 */
export function stitchesFor(target: Q, swatchCount: Q, swatchSize: Q, rounding: Rounding, multiple = 1, extra = 0): Fit {
  const exact = div(mul(target, swatchCount), swatchSize);
  const beyond = add(exact, q(-extra));
  const repeats = beyond.n <= 0n ? 0 : whole(div(beyond, q(multiple)), rounding);
  const count = Math.max(repeats, extra > 0 ? 0 : 1) * multiple + extra;
  return { exact, count, size: div(mul(q(count), swatchSize), swatchCount) };
}

/** The pattern's count, for the same size at another gauge. Both gauges are counted over the same width. */
export function resize(patternCount: number, patternGauge: Q, ownGauge: Q, rounding: Rounding): { exact: Q; count: number } {
  const exact = div(mul(q(patternCount), ownGauge), patternGauge);
  return { exact, count: Math.max(1, whole(exact, rounding)) };
}

// ── 3. Even increases and decreases ──────────────────────────────────────────

export type ShapingProblem = 'same' | 'too_many_increases' | 'too_many_decreases';
export interface Shaping {
  kind: 'increase' | 'decrease';
  changes: number;
  /** Plain stitches before each change. */
  plain: number[];
  /** Plain stitches after the last one. */
  tail: number;
}

/**
 * One round or row from `start` to `target` stitches. An increase works two stitches into one;
 * a decrease works two together. More than that does not fit into a single round.
 */
export function shape(start: number, target: number, worked: 'round' | 'row'): Shaping | { problem: ShapingProblem; nearest?: number } {
  const changes = Math.abs(target - start);
  if (!changes) return { problem: 'same' };
  const kind = target > start ? 'increase' : 'decrease';
  const uses = kind === 'increase' ? 1 : 2;
  const rest = start - uses * changes;
  if (rest < 0) return kind === 'increase' ? { problem: 'too_many_increases', nearest: 2 * start }
    : { problem: 'too_many_decreases', nearest: Math.ceil(start / 2) };
  const plain = Array.from({ length: changes }, (_, index) =>
    Math.floor(((index + 1) * rest) / changes) - Math.floor((index * rest) / changes));
  // In rows, half of the first stretch moves to the end, so that no change sits at one edge only.
  const tail = worked === 'row' ? Math.ceil(plain[0]! / 2) : 0;
  plain[0] = plain[0]! - tail;
  return { kind, changes, plain, tail };
}

export interface Stretch { plain: number; times: number }
export interface Repeat { stretches: Stretch[]; times: number }

/** The same instructions, shorter: the smallest part that repeats, and equal neighbours taken together. */
export function shorten(plain: number[]): Repeat[] {
  const group = (items: number[]): Stretch[] => items.reduce<Stretch[]>((all, value) => {
    const last = all.at(-1);
    if (last?.plain === value) last.times += 1; else all.push({ plain: value, times: 1 });
    return all;
  }, []);
  const part = (items: number[]): Repeat[] => {
    if (!items.length) return [];
    let length = 1;
    while (items.length % length || items.some((value, index) => value !== items[index % length])) length += 1;
    return [{ stretches: group(items.slice(0, length)), times: items.length / length }];
  };
  // A row's first stretch is shorter than the others; the rest can still repeat.
  const whole = part(plain);
  const split = [...part(plain.slice(0, 1)), ...part(plain.slice(1))];
  const size = (repeats: Repeat[]) => repeats.reduce((sum, item) => sum + item.stretches.length, 0);
  return size(split) < size(whole) ? split : whole;
}

// ── 4. Yarn estimates ────────────────────────────────────────────────────────

const PI = q(314159265358979n, 100000000000000n);
const HALF = q(1, 2);
const square = (a: Q) => mul(a, a);
/** Six decimals are far more than any swatch can be measured. */
const root = (a: Q) => q(BigInt(Math.round(Math.sqrt(toNumber(a)) * 1e6)), 1_000_000n);

export type Shape =
  | { shape: 'blanket'; width: Q; height: Q }
  | { shape: 'hat'; around: Q; height: Q }
  | { shape: 'sphere'; around: Q }
  | { shape: 'tube'; around: Q; height: Q; ends: 0 | 1 | 2 }
  | { shape: 'cone'; around: Q; height: Q; ends: 0 | 1 };

/** Area of the fabric in square centimetres; sizes are in cm. */
export function area(item: Shape): Q {
  if (item.shape === 'blanket') return mul(item.width, item.height);
  const disc = div(square(item.around), mul(q(4), PI));   // a flat circle with this circumference
  switch (item.shape) {
    case 'sphere': return mul(q(4), disc);
    // The sides up to where the crown begins, and the crown as a flat circle. The crown's own height is its radius.
    case 'hat': {
      const radius = div(item.around, mul(q(2), PI));
      const sides = add(item.height, mul(q(-1), radius));
      return add(disc, sides.n > 0n ? mul(item.around, sides) : q(0));
    }
    case 'tube': return add(mul(item.around, item.height), mul(q(item.ends), disc));
    case 'cone': {
      const slant = root(add(square(div(item.around, mul(q(2), PI))), square(item.height)));
      return add(mul(HALF, item.around, slant), mul(q(item.ends), disc));
    }
  }
}

export interface Estimate { exact: Q; amount: number; skeins: number | null }

/** `allowance` is a percentage for seams, tails and tension. The amount is rounded up to a whole gram or metre. */
function estimate(net: Q, allowance: number, perSkein: Q | null): Estimate {
  const exact = mul(net, q(100 + allowance, 100));
  return { exact, amount: whole(exact, 'up'), skeins: perSkein ? whole(div(exact, perSkein), 'up') : null };
}
export const yarnForArea = (fabric: Q, swatchArea: Q, swatchYarn: Q, allowance: number, perSkein: Q | null = null) =>
  estimate(div(mul(fabric, swatchYarn), swatchArea), allowance, perSkein);
/** From one finished and weighed square. Joining and border are part of the allowance. */
export const yarnForSquares = (squares: number, perSquare: Q, allowance: number, perSkein: Q | null = null) =>
  estimate(mul(q(squares), perSquare), allowance, perSkein);

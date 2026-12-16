/** Even increases and decreases in words. The pattern tools and the calculators page say the same thing. */
import { fill, type Translate } from '../projects/text.ts';
import { shape, shorten, typedCount } from './calc.ts';

export interface ShapingText { summary: string; steps: string; check: string; ok: boolean }

export function shapingText(t: Translate, from: string, to: string, worked: 'round' | 'row' = 'round'): ShapingText {
  const [start, target] = [typedCount(from), typedCount(to)];
  const say = (summary: string): ShapingText => ({ summary, steps: '', check: '', ok: false });
  if (start === null || target === null) return say(t('toolCalcEnterValues'));
  const result = shape(start, target, worked);
  if ('problem' in result) {
    return say(result.problem === 'same' ? t('toolCalcNoChange') : fill(t(`calc_${result.problem}`), { start, nearest: result.nearest! }));
  }
  const change = t(result.kind === 'increase' ? 'calcIncrease' : 'calcDecrease');
  const plain = (n: number) => fill(t('calcWork'), { n });
  const steps = shorten(result.plain).map(({ stretches, times }) => {
    const parts = stretches.map(item => {
      const one = item.plain ? `${plain(item.plain)}, ${change}` : change;
      return item.times > 1 ? `(${one}) × ${item.times}` : one;
    }).join(', ');
    return times > 1 ? `${stretches.length > 1 ? `[${parts}]` : parts.startsWith('(') || parts === change ? parts : `(${parts})`} × ${times}` : parts;
  });
  if (result.tail) steps.push(plain(result.tail));
  return {
    summary: fill(t(result.kind === 'increase' ? 'toolCalcIncreaseSummary' : 'toolCalcDecreaseSummary'), { diff: result.changes, current: start, target }),
    steps: steps.join(', '), check: fill(t('calcShapingCheck'), { start, target }), ok: true,
  };
}

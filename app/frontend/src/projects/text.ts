import { getLanguageLocale } from '../utils/translations.js';
import type { WaitingChange } from './sync.ts';
import type { CounterValue } from './types.ts';

export type Translate = (key: string) => string;

export const fill = (text: string, values: Record<string, string | number>) =>
  text.replace(/\{(\w+)\}/g, (match, name: string) => String(values[name] ?? match));

const STANDARD = ['row', 'round', 'stitch', 'repeat'];
export const isStandard = (key: string) => STANDARD.includes(key);
export const counterName = (t: Translate, counter: CounterValue) =>
  counter.label || t(isStandard(counter.key) ? `counter_${counter.key}` : 'toolCounterUntitled');

/** One waiting change in words, for example "Round +2" or "Row, undo". */
export function describeChange(t: Translate, { counter, kind, delta = 0 }: WaitingChange, counters: CounterValue[]): string {
  const name = counterName(t, counters.find(item => item.key === counter) ?? { key: counter, label: '', value: 0 });
  return kind === 'delta' ? `${name} ${delta > 0 ? '+' : '−'}${Math.abs(delta)}` : `${name}: ${t(kind === 'undo' ? 'changeUndo' : 'changeRedo')}`;
}

export function formatDate(iso: string, language: string): string {
  // Older records carry no zone; the server has always written UTC.
  const date = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleDateString(getLanguageLocale(language), {
    day: 'numeric', month: 'short', year: 'numeric',
  });
}

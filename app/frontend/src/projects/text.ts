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

// ── Times ──

/** For somebody to read: "2 h 5 min", and seconds only when there is nothing else. */
export function duration(seconds: number, t: Translate): string {
  if (seconds > 0 && seconds < 60) return fill(t('durationSeconds'), { s: Math.floor(seconds) });
  const minutes = Math.floor(seconds / 60);
  return minutes < 60 ? fill(t('durationMinutes'), { m: minutes }) : fill(t('durationHours'), { h: Math.floor(minutes / 60), m: minutes % 60 });
}

/** For something that runs: 1:02:03. */
export function stopwatch(milliseconds: number): string {
  const all = Math.floor(milliseconds / 1_000), hours = Math.floor(all / 3_600), two = (value: number) => String(value).padStart(2, '0');
  return hours ? `${hours}:${two(Math.floor(all / 60) % 60)}:${two(all % 60)}` : `${Math.floor(all / 60)}:${two(all % 60)}`;
}

/** Day and time where the person is. The day is left out when it is the one of `after`. */
export function formatTime(when: string | number, language: string, after?: string): string {
  const date = new Date(when);
  if (Number.isNaN(date.getTime())) return '';
  const locale = getLanguageLocale(language), time = { hour: '2-digit', minute: '2-digit' } as const;
  return after && new Date(after).toDateString() === date.toDateString() ? date.toLocaleTimeString(locale, time)
    : date.toLocaleString(locale, { day: 'numeric', month: 'short', ...(date.getFullYear() === new Date().getFullYear() ? {} : { year: 'numeric' }), ...time });
}

/** For a datetime-local field, which knows no zone: the time where the person is, to the minute. */
export function localField(iso: string): string {
  const date = new Date(iso);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}
/** The same back as UTC. A field that was not touched keeps its seconds. Empty when it is not a time. */
export function fromField(value: string, before = ''): string {
  if (before && localField(before) === value) return before;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '' : date.toISOString();
}

export function formatDate(iso: string, language: string): string {
  // Older records carry no zone; the server has always written UTC.
  const date = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleDateString(getLanguageLocale(language), {
    day: 'numeric', month: 'short', year: 'numeric',
  });
}

/** Website scopes always refer to the unchanged preview, using source code-point offsets. */
import type { WebSection } from './api.ts';
import { sliceCodePoints } from './sourceText.ts';

export function sectionText(original: string, sections: WebSection[], id: string): string | null {
  if (id === 'all') return original;
  const section = sections.find(item => item.id === id);
  return section ? sliceCodePoints(original, section.start, section.end) : null;
}

export function sectionOf(text: string, original: string, sections: WebSection[]): string {
  if (text === original) return 'all';
  let length = 0;
  for (const _point of text) length++;
  const candidates = sections.filter(item => item.end - item.start === length);
  if (!candidates.length) return 'edited';
  const points = Array.from(original);
  return candidates.find(item => points.slice(item.start, item.end).join('') === text)?.id ?? 'edited';
}

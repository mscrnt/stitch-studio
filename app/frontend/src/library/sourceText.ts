/** Pure parts of the stitch-source/1 client: page types, reading order and code-point offsets. No browser needed. */

export interface Diagnostic { code: string; reason: string }
export interface Line { id: string; text: string; words?: string[]; bbox?: number[]; eol?: string; start?: number; end?: number; number?: number }
export interface Region { id: string; kind: string; lines: string[]; text: string; sha256: string; length: number; reason?: string; bbox?: number[] }
export interface SourcePage {
  number: number; kind: 'pdf' | 'text'; status: 'ordered' | 'uncertain' | 'needs_ocr'; layout: string; width?: number; height?: number;
  images?: number; lines: Line[]; regions: Region[]; original_order: string[]; proposed_order: string[]; diagnostics: Diagnostic[]; word_count: number;
  ocr?: { engine_version: string; language: string; model_sha256: string; mean_confidence: number };
}
/** The order in which a page is shown: its regions as proposed, or its lines in the order of the PDF tool. */
export function ordered(page: SourcePage, original: boolean): { id: string; kind: string; text: string; reason?: string }[] {
  if (original) {
    const lines = new Map(page.lines.map(line => [line.id, line]));
    return page.original_order.map(id => ({ id, kind: 'line', text: lines.get(id)?.text ?? '' }));
  }
  const regions = new Map(page.regions.map(region => [region.id, region]));
  return page.proposed_order.map(id => regions.get(id)).filter((region): region is Region => !!region);
}

// ── Offsets ──────────────────────────────────────────────────────────────────
// stitch-source/1 counts offsets and lengths in Unicode code points, as Python counts a string. JavaScript strings count
// UTF-16 units, so an emoji is two of them: these helpers count and cut by code points, never splitting a pair.

export const codePoints = (text: string): number => { let count = 0; for (const _ of text) count++; return count; };

export function sliceCodePoints(text: string, start: number, end = Infinity): string {
  let index = 0, out = '';
  for (const point of text) {
    if (index >= end) break;
    if (index >= start) out += point;
    index++;
  }
  return out;
}

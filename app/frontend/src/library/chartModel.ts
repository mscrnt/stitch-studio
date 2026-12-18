/** The pure part of charts (stitch-chart/1, ADR-033): the types and the helpers the review and the reader use. No browser
 *  APIs are needed to load it, so it is tested in node. Nothing here decides for the person: every helper only writes down
 *  a choice they made, in the shape the server checks. */

export type ChartStatus = 'queued' | 'running' | 'open' | 'approved' | 'failed' | 'cancelled' | 'interrupted';
export const CHART_OPEN: ChartStatus[] = ['queued', 'running'];
export type ReadingWay = 'auto' | 'vector' | 'glyph' | 'raster';
export type Box = [number, number, number, number];
export interface Selection { page: number | null; region: Box; legend_region: Box | null; kind: ReadingWay }

export interface ChartDraft {
  id: string; recipe_id: string; revision_id: string; revision_number: number; asset_id: string; filename: string; media_type: string;
  file_sha256: string; file_size: number; status: ChartStatus; failure_code: string | null; version: number; document_sha256: string | null;
  blocking: number | null; advisory: number | null; approved_revision_id: string | null; approved_number: number | null; created_at: string;
  started_at: string | null; finished_at: string | null; updated_at: string; expires_at: string | null; cancel_requested: boolean;
  selection: Selection; saved_version?: number;
}
export interface ChartVersion { version: number; document_sha256: string; document_size: number; blocking: number; advisory: number; origin: 'extracted' | 'edited'; created_at: string }

export type ObservedKind = 'fill' | 'glyph' | 'empty' | 'mark' | 'merged';
export interface Observed { id: string; kind: ObservedKind; rgb: [number, number, number] | null; text: string | null; cells: number; spread: number }
export interface ChartText { id: string; text: string; box: Box }
export interface Detection {
  source: {
    kind: 'pdf_vector' | 'pdf_glyph' | 'pdf_raster' | 'image_raster'; media_type: string; file_sha256: string; file_size: number; page: number | null;
    region: Box; legend_region: Box | null; frame: { width: number; height: number; unit: 'pt' | 'px' }; text_layer: boolean; [key: string]: unknown;
  };
  grid: { columns: number; rows: number; x_edges: number[]; y_edges: number[]; inferred: boolean };
  observed: Observed[]; cells: string[][]; texts: ChartText[];
  suggestions: { printed: { row: number; printed: number; at: 'left' | 'right'; text: string }[] };
  preview: { sha256: string; size: number; width: number; height: number; media_type: string } | null;
}

export type LegendKind = 'colour' | 'symbol' | 'no_stitch' | 'background' | 'absent';
/** Which observations each kind of legend entry may stand for (the server checks the same). */
export const LEGEND_KINDS: Record<LegendKind, ObservedKind[]> = {
  colour: ['fill'], symbol: ['glyph'], no_stitch: ['fill', 'glyph', 'empty'], background: ['fill', 'empty'], absent: ['fill', 'empty'],
};
export const CRAFTS = ['knitting', 'crochet', 'other'] as const;
export const TERMINOLOGIES = ['us', 'uk', 'not_applicable'] as const;
export const CONSTRUCTIONS = ['flat', 'round'] as const;
/** Single-cell operations a symbol may mean, by craft. Crochet names follow the chart's own terminology, never converted. */
export const OPERATIONS: Record<'knitting' | 'crochet', string[]> = {
  knitting: ['k', 'p', 'yo', 'k2tog', 'ssk', 'p2tog', 'sl1', 'ktbl', 'ptbl'],
  crochet: ['ch', 'sl_st', 'short', 'half_tall', 'tall'],
};
const NAMES: Record<'us' | 'uk', Record<string, string>> = {
  us: { sl_st: 'sl st', short: 'sc', half_tall: 'hdc', tall: 'dc' },
  uk: { sl_st: 'ss', short: 'dc', half_tall: 'htr', tall: 'tr' },
};
export const operationName = (operation: string, terminology: string | null) =>
  (terminology === 'us' || terminology === 'uk' ? NAMES[terminology][operation] : undefined) ?? operation;

export interface LegendEntry { id: string; kind: LegendKind; observed: string[]; label: string | null; key: string; rs: string | null; ws: string | null }
export interface RowEntry { row: number; printed: number | null; side: 'rs' | 'ws'; direction: 'right_to_left' | 'left_to_right'; basis: 'stated' | 'confirmed'; text: string | null }
export type Times = { count: number } | { unknown: 'unstated' | 'unclear' } | { per_size: (number | null)[] };
/** Keep each size with its count; a missing count is unknown, while zero remains zero. */
export function repeatTimes(times: Times, sizes: string[], unknown: string): string {
  if ('count' in times) return String(times.count);
  if ('unknown' in times) return unknown;
  return times.per_size.map((count, index) => `${sizes[index]}: ${count ?? unknown}`).join(', ');
}
export function parseRepeatTimes(text: string, sizes: string[]): Times | null {
  if (text.trim() === '?') return { unknown: 'unstated' };
  const parts = text.split(',').map(value => value.trim());
  if (parts.some(value => !/^(?:\d+|\?)$/.test(value))) return null;
  const values = parts.map(value => value === '?' ? null : Number(value));
  if (values.some(value => value !== null && (!Number.isSafeInteger(value) || value > 10_000))) return null;
  if (sizes.length > 1) return values.length === sizes.length ? { per_size: values } : null;
  return values.length === 1 && values[0] !== null ? { count: values[0]! } : null;
}
export interface Repeat { id: string; axis: 'horizontal' | 'vertical'; columns: [number, number]; rows: [number, number]; times: Times; order: number; within: string | null; text: string | null }
export interface CountEntry { row: number; size: string | null; stitches: number; text: string }
export interface CellEntry { row: number; column: number; observed: string; note: string }
export interface ChartReview {
  grid: string | null; construction: 'flat' | 'round' | null; craft: typeof CRAFTS[number] | null; terminology: typeof TERMINOLOGIES[number] | null;
  title: string; title_ref: string | null; sizes: { set: string[]; applies: 'all' | string[] }; typed: ChartText[]; legend: LegendEntry[];
  distinct: [string, string][]; merge: { from: string; into: string }[]; rows: RowEntry[]; repeats: Repeat[]; counts: CountEntry[];
  cells: CellEntry[]; notes: string; outdated: number;
}
export interface ChartDiagnostic { code: string; severity: 'blocking' | 'advisory'; count: number; cells: [number, number][]; ref: string | null }
export interface RowCount { row: number; cells: number; consumed: number | null; produced: number | null; why: string | null }
export interface ChartDocument {
  schema: 'stitch-chart' | 'stitch-chart-transfer'; version: 1; profile: { name: string; version: number; settings_sha256: string };
  detection: Detection; review: ChartReview;
  derived: { cells: string[][]; counts: RowCount[]; corrections: { row: number; column: number; from: string; to: string }[] };
  diagnostics: ChartDiagnostic[];
  summary: { cells: number; observations: number; unmapped: number; unresolved: number; corrected: number; blocking: number; advisory: number; approvable: boolean };
  provenance?: { conversion: 'reviewed_before_transfer' };
  explanations?: Record<string, string>;
}
/** An approved chart as a version lists it. */
export interface ChartSummary {
  position: number; schema: 'stitch-chart' | 'stitch-chart-transfer'; version: 1; sha256: string; size: number; title: string; source_kind: string; page: number | null;
  media_type: string; file_sha256: string; source_number: number; advisory: number; approved_at: string | null; received_at?: string | null; carried: boolean;
}

// ── Reading a chart ──────────────────────────────────────────────────────────

export const observedById = (doc: ChartDocument) => new Map(doc.detection.observed.map(item => [item.id, item]));
export const textsById = (doc: ChartDocument, review: ChartReview = doc.review) =>
  new Map([...doc.detection.texts, ...review.typed].map(item => [item.id, item.text]));

/** The legend entry an observation is bound to, if any. */
export function bindingOf(review: ChartReview, observed: string): LegendEntry | undefined {
  return review.legend.find(entry => entry.observed.includes(observed));
}

export const swatch = (item: Observed | undefined) => item?.rgb ? `rgb(${item.rgb[0]}, ${item.rgb[1]}, ${item.rgb[2]})` : null;

/** Light or dark writing on a colour, whichever reads better. */
export function inkOn(rgb: [number, number, number] | null): string {
  if (!rgb) return '#222';
  const [r, g, b] = rgb.map(v => { const c = v / 255; return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.3 ? '#111' : '#fff';
}

export interface Run { key: string; label: string; count: number; observed: string }
/** One row (1 = top as drawn) as runs of the same legend entry, in the order it is worked when its direction is known. */
export function runsOf(doc: ChartDocument, row: number): Run[] {
  const cells = doc.derived.cells[row - 1] ?? [];
  const entry = doc.review.rows.find(item => item.row === row);
  const ordered = entry?.direction === 'right_to_left' ? [...cells].reverse() : cells;
  const words = textsById(doc);
  const runs: Run[] = [];
  for (const observed of ordered) {
    const last = runs[runs.length - 1];
    if (last && last.observed === observed) { last.count += 1; continue; }
    const bound = bindingOf(doc.review, observed);
    const found = doc.detection.observed.find(item => item.id === observed);
    runs.push({ observed, count: 1, key: bound?.key ?? found?.text ?? '?', label: (bound?.label && words.get(bound.label)) || '' });
  }
  return runs;
}

// ── Writing down choices ─────────────────────────────────────────────────────

/** A legend key to start from: the symbol itself, or a letter in the order the colours were read (A, B, … then C27). Only a name. */
export const keyFor = (item: Observed, index: number) => item.text?.slice(0, 8) || (index < 26 ? String.fromCharCode(65 + index) : `C${index + 1}`);

/** The next free id with this prefix (l for legend, r for repeats, y for typed words). */
export function freshId(prefix: string, taken: { id: string }[]): string {
  const used = new Set(taken.map(item => item.id));
  for (let n = 1; ; n += 1) if (!used.has(`${prefix}${n}`)) return `${prefix}${n}`;
}

/** Bind an observation (and only it) to a legend entry, replacing what it was bound to; null unbinds it. */
export function withBinding(review: ChartReview, observed: string, entry: Omit<LegendEntry, 'id' | 'observed'> | null): ChartReview {
  const legend = review.legend.map(item => ({ ...item, observed: item.observed.filter(value => value !== observed) })).filter(item => item.observed.length);
  if (entry) legend.push({ ...entry, id: freshId('l', legend), observed: [observed], rs: entry.kind === 'symbol' ? entry.rs : null, ws: entry.kind === 'symbol' ? entry.ws : null });
  return { ...review, legend };
}

/** A word typed by the person for a picture without text, marked as typed. Returns the review and the new id. */
export function withTyped(review: ChartReview, text: string, box: Box): [ChartReview, string] {
  const id = freshId('y', review.typed);
  return [{ ...review, typed: [...review.typed, { id, text: text.trim(), box }] }, id];
}

/** Confirm every row the same way the person chose: numbered from the bottom (printed 1 is the bottom row), the first
 *  worked row on firstSide; flat rows alternate sides, rounds are all right side; right side is worked right to left. */
export function confirmRows(review: ChartReview, rows: number, firstSide: 'rs' | 'ws', construction: 'flat' | 'round'): ChartReview {
  const entries: RowEntry[] = [];
  for (let row = 1; row <= rows; row += 1) {
    const printed = rows - row + 1;
    const side = construction === 'round' || (printed % 2 === 1) === (firstSide === 'rs') ? 'rs' : 'ws';
    entries.push({ row, printed, side, direction: side === 'rs' ? 'right_to_left' : 'left_to_right', basis: 'confirmed', text: null });
  }
  return { ...review, construction, rows: entries };
}

export function withRow(review: ChartReview, entry: RowEntry): ChartReview {
  return { ...review, rows: [...review.rows.filter(item => item.row !== entry.row), entry].sort((a, b) => a.row - b.row) };
}

/** A cell corrected to another observation, with the reason; null takes the correction back. */
export function withCell(review: ChartReview, row: number, column: number, change: { observed: string; note: string } | null): ChartReview {
  const cells = review.cells.filter(item => item.row !== row || item.column !== column);
  if (change) cells.push({ row, column, observed: change.observed, note: change.note.trim() });
  cells.sort((a, b) => a.row - b.row || a.column - b.column);
  return { ...review, cells };
}

export function withRepeat(review: ChartReview, repeat: Omit<Repeat, 'id' | 'order'>): ChartReview {
  const order = review.repeats.reduce((most, item) => Math.max(most, item.order), 0) + 1;
  return { ...review, repeats: [...review.repeats, { ...repeat, id: freshId('r', review.repeats), order }] };
}

export const withoutRepeat = (review: ChartReview, id: string): ChartReview =>
  ({ ...review, repeats: review.repeats.filter(item => item.id !== id).map(item => item.within === id ? { ...item, within: null } : item) });

/** Two near colours told apart (as distinct) or taken as one (merged into the first). */
export function withColourPair(review: ChartReview, pair: [string, string], as: 'distinct' | 'merge'): ChartReview {
  const [a, b] = [...pair].sort() as [string, string];
  const distinct = review.distinct.filter(item => !(item[0] === a && item[1] === b));
  const merge = review.merge.filter(item => !(item.from === b && item.into === a));
  return as === 'distinct' ? { ...review, distinct: [...distinct, [a, b]], merge } : withBinding({ ...review, distinct, merge: [...merge, { from: b, into: a }] }, b, null);
}

export const sameReview = (a: ChartReview, b: ChartReview) => JSON.stringify(a) === JSON.stringify(b);

/** A sizes field as the person typed it ("S, M, L"), in their order and without repeats. */
export function sizesFrom(text: string): string[] {
  const seen = new Set<string>();
  return text.split(',').map(item => item.trim()).filter(item => item && !seen.has(item) && seen.add(item)).slice(0, 12);
}

// ── Choosing the region ──────────────────────────────────────────────────────

/** A rectangle drawn on the shown picture (in its pixels, any corner first) in the page's own units, kept inside it. */
export function toPage(drawn: Box, shown: { width: number; height: number }, frame: { width: number; height: number }): Box {
  const sx = frame.width / shown.width, sy = frame.height / shown.height;
  const clamp = (v: number, most: number) => Math.round(Math.min(Math.max(v, 0), most) * 100) / 100;
  const [x0, x1] = [Math.min(drawn[0], drawn[2]) * sx, Math.max(drawn[0], drawn[2]) * sx];
  const [y0, y1] = [Math.min(drawn[1], drawn[3]) * sy, Math.max(drawn[1], drawn[3]) * sy];
  return [clamp(x0, frame.width), clamp(y0, frame.height), clamp(x1, frame.width), clamp(y1, frame.height)];
}

/** The same rectangle on the shown picture, for drawing it again. */
export function toShown(box: Box, shown: { width: number; height: number }, frame: { width: number; height: number }): Box {
  const sx = shown.width / frame.width, sy = shown.height / frame.height;
  return [box[0] * sx, box[1] * sy, box[2] * sx, box[3] * sy];
}

export const boxValid = (box: Box | null, frame: { width: number; height: number }) =>
  !!box && box.every(Number.isFinite) && box[0] >= 0 && box[1] >= 0 && box[2] <= frame.width && box[3] <= frame.height && box[2] - box[0] >= 4 && box[3] - box[1] >= 4;

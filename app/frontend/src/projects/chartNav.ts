/** Pinned chart places. Mirrors app/charts/places.py; navigation never counts. */
import type { ChartDocument, Repeat } from '../library/chartModel.ts';
import type { ChartPlace } from './types.ts';

export interface ChartIndex { sha256: string; doc: ChartDocument; rows: number; columns: number; repeats: Repeat[]; bindings: Map<string, string> }
export const UNKNOWN_TURNS = 999;
export const chartIndex = (sha256: string, doc: ChartDocument): ChartIndex => {
  if (!['stitch-chart', 'stitch-chart-transfer'].includes(doc.schema) || doc.version !== 1 || !doc.summary.approvable) throw new Error('chart_unsupported');
  return { sha256, doc, ...doc.detection.grid,
    repeats: [...doc.review.repeats].sort((a, b) => Number(a.within !== null) - Number(b.within !== null) || a.order - b.order),
    bindings: new Map(doc.review.legend.flatMap(entry => entry.observed.map(id => [id, entry.kind] as const))) };
};
export async function readChart(data: ArrayBuffer, sha: string, size: number): Promise<ChartIndex> {
  if (data.byteLength !== size || size > 8 * 1024 * 1024) throw new Error('chart_damaged');
  const hash = [...new Uint8Array(await crypto.subtle.digest('SHA-256', data))].map(n => n.toString(16).padStart(2, '0')).join('');
  if (hash !== sha) throw new Error('chart_damaged');
  return chartIndex(sha, JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(data)) as ChartDocument);
}
const integer = (n: unknown, low: number, high: number): n is number => Number.isInteger(n) && typeof n === 'number' && n >= low && n <= high;
export function sizeAllowed(index: ChartIndex, size: number): boolean {
  const { set, applies } = index.doc.review.sizes;
  return integer(size, 0, Math.max(set.length - 1, 0)) && (applies === 'all' || applies.includes(set[size]!));
}
export function turns(_index: ChartIndex, repeat: Repeat, size: number): { count: number; known: boolean } {
  const value = 'count' in repeat.times ? repeat.times.count : 'per_size' in repeat.times ? repeat.times.per_size[size] : null;
  return value === null || value === undefined ? { count: UNKNOWN_TURNS, known: false } : { count: value, known: true };
}
export const containing = (index: ChartIndex, row: number, column: number) => index.repeats.filter(repeat =>
  row >= repeat.rows[0] && row <= repeat.rows[1] && column >= repeat.columns[0] && column <= repeat.columns[1]);
export function working(index: ChartIndex, size: number, row: number, column: number): boolean {
  if (!sizeAllowed(index, size) || !integer(row, 1, index.rows) || !integer(column, 1, index.columns)) return false;
  const kind = index.bindings.get(index.doc.derived.cells[row - 1]?.[column - 1] ?? '');
  return kind !== 'no_stitch' && kind !== 'absent' && containing(index, row, column).every(repeat => turns(index, repeat, size).count > 0);
}
export function checkChart(index: ChartIndex, value: unknown, position = false): ChartPlace | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  const p = value as ChartPlace;
  const required = ['v', 'document', 'size', 'row', 'column', 'repeats'];
  if (required.some(key => !Object.hasOwn(p, key)) || Object.keys(p).some(key => !required.includes(key) && !(position && key === 'view')))
    return null;
  if (p.v !== 1 || p.document !== index.sha256 || !working(index, p.size, p.row, p.column) || !Array.isArray(p.repeats)) return null;
  const repeats = containing(index, p.row, p.column);
  if (p.repeats.length !== repeats.length || p.repeats.some((step, at) => !step || Object.keys(step).sort().join(',') !== 'id,turn'
    || step.id !== repeats[at]!.id || !integer(step.turn, 0, turns(index, repeats[at]!, p.size).count - 1))) return null;
  if (position && p.view !== undefined && !['chart', 'source'].includes(p.view)) return null;
  return { v: 1, document: index.sha256, size: p.size, row: p.row, column: p.column,
    repeats: p.repeats.map(step => ({ ...step })), ...(position ? { view: p.view ?? 'chart' } : {}) };
}
/** Reuse turns only when still inside the same repeated rectangle. */
export function atCell(index: ChartIndex, size: number, row: number, column: number, previous?: ChartPlace | null): ChartPlace | null {
  if (!working(index, size, row, column)) return null;
  return { v: 1, document: index.sha256, size, row, column, view: 'chart', repeats: containing(index, row, column).map(repeat => {
    const old = previous?.document === index.sha256 && previous.size === size ? previous.repeats.find(step => step.id === repeat.id) : null;
    return { id: repeat.id, turn: Math.min(old?.turn ?? 0, turns(index, repeat, size).count - 1) };
  }) };
}
export function rowOrder(index: ChartIndex): number[] {
  return [...index.doc.review.rows].sort((a, b) => a.printed !== null && b.printed !== null ? a.printed - b.printed : a.row - b.row).map(row => row.row);
}
export function cellsInRow(index: ChartIndex, size: number, row: number): number[] {
  const columns = Array.from({ length: index.columns }, (_, at) => at + 1).filter(column => working(index, size, row, column));
  return index.doc.review.rows.find(item => item.row === row)?.direction === 'right_to_left' ? columns.reverse() : columns;
}
export function firstChartPlace(index: ChartIndex, size: number): ChartPlace | null {
  for (const row of rowOrder(index)) {
    const column = cellsInRow(index, size, row)[0];
    if (column !== undefined) return atCell(index, size, row, column);
  }
  return null;
}
/** A drawn row or cell, not an implicit completion of a repeat. Turns have explicit controls. */
export function moveChart(index: ChartIndex, place: ChartPlace, direction: 1 | -1, byRow = false): ChartPlace | null {
  const rows = rowOrder(index), ri = rows.indexOf(place.row);
  if (!byRow) {
    const columns = cellsInRow(index, place.size, place.row), column = columns[columns.indexOf(place.column) + direction];
    if (column !== undefined) return atCell(index, place.size, place.row, column, place);
  }
  for (let at = ri + direction; at >= 0 && at < rows.length; at += direction) {
    const row = rows[at]!, columns = cellsInRow(index, place.size, row), column = direction > 0 ? columns[0] : columns.at(-1);
    if (column !== undefined) return atCell(index, place.size, row, column, place);
  }
  return null;
}

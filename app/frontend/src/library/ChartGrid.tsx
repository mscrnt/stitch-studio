import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { fill, type Translate } from '../projects/text.ts';
import { bindingOf, inkOn, observedById, runsOf, textsById, type ChartDocument } from './chartModel.ts';

const SIZES = [8, 12, 18, 26, 36];

/** A chart's cells, drawn only where they are in view, so a 200 × 200 chart scrolls like a small one. Arrow keys move a
 *  cursor that is said aloud; a tap or click chooses a cell. The rows are also written out below, for reading and for screen
 *  readers. Nothing is counted or kept. */
export default function ChartGrid({ doc, t, marked, selected, onSelect, label }: {
  doc: ChartDocument; t: Translate; marked?: Set<string>; selected?: [number, number] | null; onSelect?: (cell: [number, number]) => void; label: string;
}) {
  const { columns, rows } = doc.detection.grid;
  const [zoom, setZoom] = useState(() => (columns > 60 || rows > 60 ? 1 : 2));
  const [cursor, setCursor] = useState<[number, number]>(selected ?? [1, 1]);
  const [view, setView] = useState({ left: 0, top: 0, width: 320, height: 240 });
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const cell = SIZES[zoom] ?? 12;
  const observed = useMemo(() => observedById(doc), [doc]);
  const corrected = useMemo(() => new Set(doc.derived.corrections.map(item => `${item.row}:${item.column}`)), [doc]);

  const measure = useCallback(() => {
    const element = box.current;
    if (element) setView({ left: element.scrollLeft, top: element.scrollTop, width: element.clientWidth, height: element.clientHeight });
  }, []);
  useEffect(() => {
    measure();
    const element = box.current;
    if (!element || typeof ResizeObserver === 'undefined') return;
    const watcher = new ResizeObserver(measure);
    watcher.observe(element);
    return () => watcher.disconnect();
  }, [measure]);
  useEffect(() => { if (selected) setCursor(selected); }, [selected?.[0], selected?.[1]]);

  useEffect(() => {
    const target = canvas.current;
    const context = target?.getContext?.('2d');
    if (!target || !context) return;
    const ratio = window.devicePixelRatio || 1;
    target.width = Math.max(1, Math.floor(view.width * ratio));
    target.height = Math.max(1, Math.floor(view.height * ratio));
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, view.width, view.height);
    const r0 = Math.floor(view.top / cell), c0 = Math.floor(view.left / cell);
    const r1 = Math.min(rows, Math.ceil((view.top + view.height) / cell)), c1 = Math.min(columns, Math.ceil((view.left + view.width) / cell));
    context.font = `${Math.max(7, Math.floor(cell * 0.6))}px system-ui, sans-serif`;
    context.textAlign = 'center';
    context.textBaseline = 'middle';
    for (let r = r0; r < r1; r += 1) {
      for (let c = c0; c < c1; c += 1) {
        const item = observed.get(doc.derived.cells[r]?.[c] ?? '');
        const x = c * cell - view.left, y = r * cell - view.top;
        context.fillStyle = item?.rgb ? `rgb(${item.rgb.join(',')})` : item?.kind === 'mark' || item?.kind === 'merged' ? '#d8d8d8' : '#fff';
        context.fillRect(x, y, cell, cell);
        const word = item?.kind === 'glyph' || item?.kind === 'merged' ? item.text ?? '' : item?.kind === 'mark' ? '?' : '';
        if (word && cell >= 12) {
          context.fillStyle = inkOn(item?.rgb ?? null);
          context.fillText(word, x + cell / 2, y + cell / 2, cell - 2);
        }
        if (corrected.has(`${r + 1}:${c + 1}`) && cell >= 12) {
          context.fillStyle = '#0a6';
          context.fillRect(x + cell - 5, y + 1, 4, 4);
        }
      }
    }
    context.strokeStyle = 'rgba(0,0,0,0.35)';
    context.lineWidth = 1;
    context.beginPath();
    for (let r = r0; r <= r1; r += 1) { context.moveTo(c0 * cell - view.left, r * cell - view.top + 0.5); context.lineTo(c1 * cell - view.left, r * cell - view.top + 0.5); }
    for (let c = c0; c <= c1; c += 1) { context.moveTo(c * cell - view.left + 0.5, r0 * cell - view.top); context.lineTo(c * cell - view.left + 0.5, r1 * cell - view.top); }
    context.stroke();
    const ring = (at: [number, number], colour: string, width: number) => {
      context.strokeStyle = colour;
      context.lineWidth = width;
      context.strokeRect((at[1] - 1) * cell - view.left + width / 2, (at[0] - 1) * cell - view.top + width / 2, cell - width, cell - width);
    };
    for (const key of marked ?? []) ring(key.split(':').map(Number) as [number, number], '#c62828', 2);
    if (selected) ring(selected, '#1565c0', 3);
    ring(cursor, '#000', 1);
  }, [view, cell, doc, observed, corrected, marked, selected, cursor, rows, columns]);

  const say = (at: [number, number]) => {
    const value = doc.derived.cells[at[0] - 1]?.[at[1] - 1] ?? '';
    const bound = bindingOf(doc.review, value);
    const words = textsById(doc);
    const item = observed.get(value);
    return fill(t('chartCellSaid'), { row: at[0], column: at[1],
      what: bound ? `${bound.key}${bound.label && words.get(bound.label) ? ` (${words.get(bound.label)})` : ''}` : item?.text ?? t(`chartObserved_${item?.kind ?? 'mark'}`) });
  };
  const move = (event: React.KeyboardEvent) => {
    const step = ({ ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] } as Record<string, [number, number]>)[event.key];
    if (step) {
      event.preventDefault();
      const next: [number, number] = [Math.min(rows, Math.max(1, cursor[0] + step[0])), Math.min(columns, Math.max(1, cursor[1] + step[1]))];
      setCursor(next);
      const element = box.current;
      if (element) {
        const x = (next[1] - 1) * cell, y = (next[0] - 1) * cell;
        if (x < element.scrollLeft || x + cell > element.scrollLeft + element.clientWidth) element.scrollLeft = x - element.clientWidth / 2;
        if (y < element.scrollTop || y + cell > element.scrollTop + element.clientHeight) element.scrollTop = y - element.clientHeight / 2;
      }
    } else if ((event.key === 'Enter' || event.key === ' ') && onSelect) {
      event.preventDefault();
      onSelect(cursor);
    } else if (event.key === '+' || event.key === '=') { event.preventDefault(); setZoom(z => Math.min(SIZES.length - 1, z + 1)); }
    else if (event.key === '-') { event.preventDefault(); setZoom(z => Math.max(0, z - 1)); }
  };
  const pick = (event: React.PointerEvent) => {
    const element = box.current;
    if (!element) return;
    const bounds = element.getBoundingClientRect();
    const at: [number, number] = [Math.floor((event.clientY - bounds.top + element.scrollTop) / cell) + 1, Math.floor((event.clientX - bounds.left + element.scrollLeft) / cell) + 1];
    if (at[0] < 1 || at[1] < 1 || at[0] > rows || at[1] > columns) return;
    setCursor(at);
    onSelect?.(at);
  };

  return (
    <div className="chart-grid">
      <div className="chart-zoom" role="group" aria-label={t('chartZoom')}>
        <button type="button" className="project-button" onClick={() => setZoom(z => Math.max(0, z - 1))} disabled={zoom === 0} aria-label={t('chartZoomOut')}>−</button>
        <span>{fill(t('chartSize'), { columns, rows })}</span>
        <button type="button" className="project-button" onClick={() => setZoom(z => Math.min(SIZES.length - 1, z + 1))} disabled={zoom === SIZES.length - 1} aria-label={t('chartZoomIn')}>+</button>
      </div>
      <div ref={box} className="chart-cells" tabIndex={0} role="group" aria-label={label}
        aria-describedby="chart-cell-said" onScroll={measure} onKeyDown={move} onPointerUp={pick}>
        <canvas ref={canvas} className="chart-canvas" style={{ width: view.width, height: view.height, marginBottom: -view.height }} aria-hidden="true" />
        <div style={{ width: columns * cell, height: rows * cell }} />
      </div>
      <p id="chart-cell-said" className="chart-said" aria-live="polite">{say(cursor)}</p>
    </div>
  );
}

/** The rows written out, top to bottom as drawn, each in the order it is worked when that was confirmed. */
export function ChartRows({ doc, t }: { doc: ChartDocument; t: Translate }) {
  return (
    <ol className="chart-rows">
      {doc.derived.cells.map((_, index) => {
        const row = index + 1;
        const entry = doc.review.rows.find(item => item.row === row);
        const counted = doc.derived.counts.find(item => item.row === row);
        const runs = runsOf(doc, row);
        return (
          <li key={row} data-row={row}>
            <strong>{entry && entry.printed !== null ? fill(t('chartRowPrinted'), { n: entry.printed }) : fill(t('chartRowDrawn'), { n: row })}
              {entry && ` (${entry.side.toUpperCase()}, ${t(`chartDirection_${entry.direction}`)})`}</strong>
            <span>{runs.map(run => `${run.count} × ${run.key}${run.label ? ` ${run.label}` : ''}`).join(', ')}</span>
            {counted && counted.consumed !== null && <span>{fill(t('chartRowCount'), { consumed: counted.consumed, produced: counted.produced ?? '—' })}</span>}
          </li>
        );
      })}
    </ol>
  );
}

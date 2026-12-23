/**
 * Reading an approved written pattern (ADR-031). Only approved bytes are read, checked by size and hash first; nothing here
 * parses a pattern or asks a model. Moving through it moves the reading place and nothing else: never a count, a part, a
 * timer or work. Everything shows as the author wrote it, in their terms; a number the pattern does not give stays unknown.
 */
import { useEffect, useMemo, useState } from 'react';
import { ChevronLeft, ChevronRight, CornerDownRight, FileText, ListTree, Undo2 } from 'lucide-react';
import { marked, spansOf, type Node } from '../library/nativeReview.ts';
import '../library/library.css';
import { currentUser } from '../offline/session.ts';
import { deviceStore } from '../offline/store.ts';
import { usePinnedFile } from '../offline/keep.ts';
import NativeFigures from './NativeFigures.tsx';
import { fetchAsset, pinnedKey, pinnedProject, type Pinned } from './api.ts';
import {
  NativeError, check, clauseText, correctionOf, countsOf, countsScope, enter, expand, fitted, inSize, lengthOf, metaOf, move, notesOf, originalOf,
  readNative, referencesOf, rowNumber, shownRow, startOf, turn, turnsOf, type NativeIndex,
} from './nativeNav.ts';
import { fill, type Translate } from './text.ts';
import type { NativeFile, NativePlace, PinnedFile } from './types.ts';
import {DetailsList} from '../library/DetailsFields.tsx';
import {DETAIL_KEYS,type Details} from '../library/api.ts';

// ── Loading ──

export type NativeProblem = '' | 'damaged' | 'unsupported' | 'missing';
const read = new Map<string, NativeIndex>();   // by hash: the same bytes are not checked again in this visit

/**
 * The approved document of a project's pinned version: from the copy on this device if there is one and it is the very
 * bytes, otherwise from the server. `index` undefined while it reads; null with a problem when it cannot be shown.
 */
export function useNativeIndex(project: Pinned, file: PinnedFile | null | undefined, online: boolean): { index: NativeIndex | null | undefined; problem: NativeProblem } {
  const user = currentUser();
  const [state, setState] = useState<{ index: NativeIndex | null | undefined; problem: NativeProblem; for: string }>({ index: undefined, problem: '', for: '' });
  const sha = file?.sha256 ?? '';
  useEffect(() => {
    if (!file) return undefined;
    const known = read.get(file.sha256);
    if (known) { setState({ index: known, problem: '', for: file.sha256 }); return undefined; }
    const control = new AbortController();
    const load = async () => {
      const copy = user ? await deviceStore.asset(user, pinnedProject(project), file.id).catch(() => null) : null;
      if (copy) {
        try { return await readNative(copy.data, file.sha256, file.size); } catch { /* not the very bytes: the server's instead */ }
      }
      const { data } = await fetchAsset(project, file.id, control.signal);
      return readNative(data, file.sha256, file.size);
    };
    load().then(index => {
      read.set(file.sha256, index);
      if (!control.signal.aborted) setState({ index, problem: '', for: file.sha256 });
    }, (error: unknown) => {
      if (control.signal.aborted) return;
      const problem: NativeProblem = error instanceof NativeError ? (error.code === 'missing' ? 'missing' : error.code) : 'missing';
      setState(current => (current.index && current.for === file.sha256 ? current : { index: null, problem, for: file.sha256 }));
    });
    return () => control.abort();
  }, [user, pinnedKey(project), file?.id, sha, file?.size, online]);   // try again when the connection returns
  if (!file) return { index: null, problem: '' };
  return state.for === sha ? { index: state.index, problem: state.problem } : { index: undefined, problem: '' };
}

/** Reads bytes that were fetched some other way (the library), with the same checks. */
export const readApproved = async (data: ArrayBuffer, sha256: string, size: number) => {
  const known = read.get(sha256);
  if (known) return known;
  const index = await readNative(data, sha256, size);
  read.set(sha256, index);
  return index;
};

// ── Names ──

const sizeName = (index: NativeIndex, size: number, t: Translate) => index.sizes[size] ?? t('nativeOneSize');

function unitName(unit: string, t: Translate) { return t(unit === 'round' ? 'nativeRound' : 'nativeRow'); }

/** What a step is called at a row of it, such as "Row 4 (as row 2)" or "Rows 7–8 again · 2 of 2". */
export function stepName(index: NativeIndex, item: Node, range: number, t: Translate): string {
  if(typeof item.label==='string'&&item.label)return item.label;
  if (item.type === 'setup') return t('nativeType_setup');
  if (item.type === 'prose') return t('nativeType_prose');
  if (item.type === 'work') return t('nativeType_work');
  if (item.type === 'row') {
    const number = rowNumber(item, range);
    return `${unitName(item.unit, t)} ${number}${item.side ? ` (${String(item.side).toUpperCase()})` : ''}`;
  }
  const shown = shownRow(index, item, range);
  const span = item.rows.to - item.rows.from + 1;
  const as = shown ? fill(t('readerAsRow'), { unit: unitName(shown.unit ?? item.rows.unit, t), n: shown.from }) : t('readerRowNotFound');
  if (item.from !== null) return `${unitName(item.unit, t)} ${rowNumber(item, range)} · ${as}`;
  const pass = Math.floor(range / span) + 1;
  return `${fill(t('readerAgain'), { unit: unitName(item.rows.unit, t), from: item.rows.from, to: item.rows.to })} · ${as} · ${fill(t('readerPass'), { n: pass })}`;
}

/** A whole step, for what is said about all of its rows: "Rows 9–11", "Rows 9–10 again". */
function blockName(item: Node, t: Translate): string {
  if (item.type === 'row' || (item.type === 'ref' && item.from !== null)) return fill(t('readerBlockRows'), { unit: unitName(item.unit, t), from: item.from, to: item.to });
  if (item.type === 'ref') return fill(t('readerAgain'), { unit: unitName(item.rows.unit, t), from: item.rows.from, to: item.rows.to });
  return t(item.type === 'setup' ? 'nativeType_setup' : 'nativeType_prose');
}

/** A place, for a step or bookmark: its step and size. Null when it is not a place in this document. */
export function placeName(index: NativeIndex | null | undefined, place: NativePlace, t: Translate): string | null {
  const known = index && check(index, place, 'cue');
  if (!known || !index) return null;
  const item = index.steps[index.at.get(known.node)!]!;
  const size = index.sizes.length > 1 ? ` · ${sizeName(index, known.size, t)}` : '';
  return `${t('readerPlace')} · ${stepName(index, item, known.range, t)}${size}`;
}

// ── The reader ──

export interface NativeReaderProps {
  written?: {authored?:boolean;details?:Record<string,string>} | null;
  index: NativeIndex;
  place: NativePlace;
  onPlace: (next: NativePlace) => void;
  /** In a project: the approved file and where it came from, for the comparison with the source. */
  native?: NativeFile | null;
  project?: Pinned;
  /** In a project: the pictured pages of the source, when they are pages of that very file. */
  pages?: PinnedFile[];
  t: Translate;
}

export default function NativeReader({ index, place, onPlace, native, written, project, pages, t }: NativeReaderProps) {
  const [compare, setCompare] = useState(false);
  const [worked, setWorked] = useState(false);
  const [asked, setAsked] = useState<{ size: number } | null>(null);
  const at = index.at.get(place.node) ?? 0;
  const item = index.steps[at]!;
  const { length, known } = lengthOf(item, place.size);
  const shown = shownRow(index, item, place.range);
  const sized = index.sizes.length > 1;
  const terms = String((index.doc.settings as { terminology?: string } | undefined)?.terminology ?? 'unknown');

  const go = (next: NativePlace | null) => { if (next) { setWorked(false); onPlace(next); } };
  const chooseSize = (size: number) => {
    const moved = inSize(index, place, size);
    if (moved.fits) { setAsked(null); go(moved.place); } else setAsked({ size });
  };

  return (
    <section className="native-reader" aria-label={t('readerTitle')} data-native-reader data-native-node={place.node} data-native-range={place.range} data-native-size={place.size}>
      <div className="native-reader-bar">
        <button type="button" className="project-icon-button" onClick={() => go(move(index, place, -1))} disabled={!move(index, place, -1)}
          aria-label={t('readerPrevious')} data-native-go="-1"><ChevronLeft size={22} /></button>
        <strong className="native-reader-where" aria-live="polite" data-native-where>{stepName(index, item, place.range, t)}</strong>
        <button type="button" className="project-icon-button" onClick={() => go(move(index, place, 1))} disabled={!move(index, place, 1)}
          aria-label={t('readerNext')} data-native-go="1"><ChevronRight size={22} /></button>
        {sized && (
          <label className="native-reader-size">
            <span>{t('nativeSize')}</span>
            <select value={place.size} onChange={event => chooseSize(Number(event.target.value))} data-native-size-pick>
              {index.sizes.map((label, size) => <option key={size} value={size}>{label}</option>)}
            </select>
          </label>
        )}
        <button type="button" className="project-button" aria-pressed={compare} onClick={() => setCompare(!compare)} data-native-compare>
          <FileText size={16} /> {t('readerCompare')}</button>
      </div>
      <p className="project-hint native-reader-status" data-native-reviewed>
        {t((written??native)?.authored?'readerAuthored':index.received ? 'readerReviewedBefore' : 'readerReviewed')} · {t(`nativeTerms_${terms}`)}{sized ? ` · ${fill(t('readerSize'), { size: sizeName(index, place.size, t) })}` : ''}
      </p>

      {asked && (
        <div className="project-question" role="alert" data-native-size-question>
          <p>{fill(t('readerNotInSize'), { size: sizeName(index, asked.size, t) })}</p>
          <div>
            <button type="button" className="project-button" onClick={() => { setAsked(null); go(fitted(index, place, asked.size, 'last')); }}>{t('readerSizeLast')}</button>
            <button type="button" className="project-button" onClick={() => { setAsked(null); go(fitted(index, place, asked.size, 'start')); }}>{t('readerSizeStart')}</button>
            <button type="button" className="project-button" onClick={() => setAsked(null)}>{fill(t('readerSizeKeep'), { size: sizeName(index, place.size, t) })}</button>
          </div>
        </div>
      )}

      <div className={compare ? 'native-reader-body native-reader-body--compare' : 'native-reader-body'}>
        <StepCard index={index} item={item} shown={shown} place={place} length={length} known={known} worked={worked} onWorked={setWorked} onPlace={go} t={t} />
        {compare && <SourceCompare index={index} item={item} native={native} project={project} pages={pages} t={t} />}
      </div>

      <details className="native-reader-more">
        <summary><ListTree size={16} /> {t('readerOutline')}</summary>
        <Outline index={index} place={place} onPick={node => go(check(index, { ...place, node, range: 0, repeats: [] }, 'position'))} t={t} />
      </details>
      <details className="native-reader-more" data-native-materials>
        <summary>{t('readerMaterials')}</summary>
        {(written??native)?.authored&&<DetailsList value={Object.fromEntries(DETAIL_KEYS.map(key=>[key,(written??native)?.details?.[key]??''])) as Details}/>}
        <dl className="native-reader-meta">
          {metaOf(index).map(node => <div key={node.id}><dt>{t(`nativeField_${node.field}`)}</dt><dd>{originalOf(index, node) || node.text}</dd></div>)}
          {sized && <div><dt>{t('nativeType_sizes')}</dt><dd>{index.sizes.join(' · ')}</dd></div>}
        </dl>
      </details>
      {referencesOf(index).length > 0 && <details className="native-reader-more" data-native-references>
        <summary>{t('readerReference')}</summary>
        <p className="project-hint">{t('readerReferenceHelp')}</p>
        <dl className="native-reference-list">
          {referencesOf(index).map(({node,title}) => <ReferenceNote key={node.id} index={index} node={node} title={title} native={native} project={project} pages={pages} t={t} />)}
        </dl>
      </details>}
      <NativeFigures figures={index.doc.figures??[]} t={t}/>
    </section>
  );
}

function ReferenceNote({index,node,title,native,project,pages,t}: {index:NativeIndex;node:Node;title:string|null;native?:NativeFile|null;project?:Pinned;pages?:PinnedFile[];t:Translate}) {
  const [compare,setCompare]=useState(false);
  const correction=correctionOf(index,node);
  return <div><dt>{title || t('nativeType_reference')}</dt><dd>
    <p className="native-item-text" data-native-reference-text>{node.text}</p>
    {correction && <div className="native-step-correction" data-native-correction>
      <small>{t('nativeCorrected')}{index.received||!correction.reason ? '' : ` · ${correction.reason}`}</small>
      {index.received && correction.explanation && <p>{fill(t('readerExplained'),{text:correction.explanation})}</p>}
      <p>{fill(t('nativeOriginal'),{text:originalOf(index,node)})}</p>
    </div>}
    <button type="button" className="project-button" aria-pressed={compare} onClick={()=>setCompare(!compare)} data-native-reference-compare>{t('readerCompare')}</button>
    {compare && <SourceCompare index={index} item={node} native={native} project={project} pages={pages} t={t} />}
  </dd></div>;
}

function StepCard({ index, item, shown, place, length, known, worked, onWorked, onPlace, t }: {
  index: NativeIndex; item: Node; shown: Node | null; place: NativePlace; length: number; known: boolean; worked: boolean;
  onWorked: (on: boolean) => void; onPlace: (next: NativePlace | null) => void; t: Translate;
}) {
  const correction = correctionOf(index, item) ?? (shown && shown !== item ? correctionOf(index, shown) : null);
  const counts = countsOf(item, place.size);
  const scope = countsScope(item, place.range, place.size);
  const notes = notesOf(index, item, place.size);
  const section = index.sections.get(item.id);
  const rowsOf = item.type === 'ref' || (item.type === 'row' && item.to > item.from);
  const words: string = (item.type === 'prose' || item.type === 'work' ? originalOf(index, item) || item.text : shown ? originalOf(index, shown) : '') ?? '';
  const out = worked && shown ? expand(index, shown, place.size) : null;

  return (
    <article className="native-step" data-native-step={item.type}>
      {section && <small className="native-step-section">{section}</small>}
      {rowsOf && <small data-native-rows>{known ? fill(t('readerRowOf'), { n: place.range + 1, total: length }) : fill(t('readerRowOfUnknown'), { n: place.range + 1 })}</small>}
      {item.type === 'ref' && !shown && <p className="project-note" role="status">{t('readerRowNotFound')}</p>}
      {item.type === 'ref' && <p className="native-step-ref" data-native-words>{originalOf(index, item)}</p>}
      <p className="native-step-text" data-native-words>{correction ? correction.text : words}</p>
      {correction && (
        <div className="native-step-correction" data-native-correction>
          <small>{t('nativeCorrected')}{index.received||!correction.reason ? '' : ` · ${correction.reason}`}</small>
          {index.received && correction.explanation && <p data-native-explanation>{fill(t('readerExplained'), { text: correction.explanation })}</p>}
          <p>{fill(t('nativeOriginal'), { text: words })}</p>
        </div>
      )}
      {shown && (shown.type === 'row' || shown.type === 'setup') && <Clauses index={index} clauses={shown.clauses ?? []} unit={String(shown.unit ?? 'row')} place={place} depth={0} onPlace={onPlace} t={t} />}
      {(item.type === 'row' || item.type === 'setup' || item.type === 'ref') && (
        <p className="native-counts" data-native-counts data-native-counts-scope={scope}>
          {scope === 'block' && <small data-native-counts-after>{fill(t('readerCountsAfter'), { block: blockName(item, t) })}: </small>}
          {fill(t('nativeStated'), { n: counts.corrected ?? counts.stated ?? '?' })} · {fill(t('nativeComputed'), { n: counts.computed ?? '?' })}
          {counts.corrected !== null && ` · ${fill(t('readerStatedOriginal'), { n: counts.stated ?? '?' })}`}
        </p>
      )}
      {notes.length > 0 && (
        <ul className="native-problems" data-native-notes>
          {notes.map(note => <li key={note.id} data-code={note.code} data-severity="advisory">{fill(t(`nativeCode_${note.code}`), { ...(note.values ?? {}), page: note.page ?? '' } as Record<string, string | number>)}</li>)}
        </ul>
      )}
      {shown && (shown.clauses ?? []).some((clause: Node) => clause.type === 'repeat') && (
        <div className="native-step-worked">
          <button type="button" className="project-button" aria-pressed={worked} onClick={() => onWorked(!worked)} data-native-worked>{t('readerWorkedOut')}</button>
          {out && <p data-native-pieces>
            {out.pieces.map((piece, at) => (piece.text === null
              ? <span key={at} className="native-piece native-piece--unknown" data-native-unsaid>{t('readerClauseAbove')}</span>
              : <span key={at} className={piece.unknown ? 'native-piece native-piece--unknown' : 'native-piece'}>{piece.text}{piece.unknown ? ` (${t(piece.asWritten ? 'nativeType_work' : 'readerUnknownTurns')})` : ''}</span>))}
            {out.more && <span className="native-piece">… {t('readerMore')}</span>}
          </p>}
        </div>
      )}
    </article>
  );
}

/** The clauses of a row, with the turn of each repeat that the person follows. Turns are reading progress only. */
function Clauses({ index, clauses, unit, place, depth, onPlace, t }: {
  index: NativeIndex; clauses: Node[]; unit: string; place: NativePlace; depth: number; onPlace: (next: NativePlace | null) => void; t: Translate;
}) {
  const inside = place.repeats[depth];
  const said = (clause: Node) => {
    const text = clauseText(index, clause, unit);
    return text === null ? <span data-native-unsaid>{t('readerClauseAbove')}</span> : text;
  };
  return (
    <ol className="native-clauses" data-native-depth={depth}>
      {clauses.map(clause => {
        const unsaid = clauseText(index, clause, unit) === null;
        if (clause.type !== 'repeat') return <li key={clause.id} className={clause.type === 'unknown' || clause.type === 'work' || unsaid ? 'native-clause native-clause--unknown' : 'native-clause'}>{said(clause)}
          {clause.type === 'work' && <small className="project-note" data-native-work-note>{t('nativeCode_work_as_written')}</small>}</li>;
        const turns = turnsOf(clause, place.size);
        const here = inside?.node === clause.id;
        const none = turns.known && turns.turns === 0;
        return (
          <li key={clause.id} className="native-clause native-clause--repeat" data-native-repeat={clause.id}>
            <span>{said(clause)}</span>
            {here ? (
              <span className="native-turns">
                <button type="button" className="project-icon-button" onClick={() => onPlace(turn(index, place, depth, -1))} disabled={!turn(index, place, depth, -1)}
                  aria-label={t('readerTurnPrevious')} data-native-turn="-1"><ChevronLeft size={16} /></button>
                <span data-native-turn-at>{turns.known ? fill(t('readerTurnOf'), { n: inside.turn + 1, total: turns.turns }) : fill(t('readerTurnOfUnknown'), { n: inside.turn + 1 })}</span>
                <button type="button" className="project-icon-button" onClick={() => onPlace(turn(index, place, depth, 1))} disabled={!turn(index, place, depth, 1)}
                  aria-label={t('readerTurnNext')} data-native-turn="1"><ChevronRight size={16} /></button>
                <button type="button" className="project-icon-button" onClick={() => onPlace({ ...place, repeats: place.repeats.slice(0, depth) })}
                  aria-label={t('readerTurnLeave')} data-native-turn-leave><Undo2 size={16} /></button>
              </span>
            ) : (
              none ? <small className="native-turns-none" data-native-not-worked>{t('readerNotWorked')}</small> : (
                <button type="button" className="project-button native-turns-start" disabled={(clause.body ?? []).length === 0 || depth > place.repeats.length}
                  onClick={() => onPlace(enter(index, place, depth, clause.id))} data-native-enter={clause.id}>
                  <CornerDownRight size={14} /> {turns.known ? fill(t('readerFollowTurns'), { total: turns.turns }) : t('readerFollowTurnsUnknown')}
                </button>
              )
            )}
            {here && <Clauses index={index} clauses={clause.body ?? []} unit={unit} place={place} depth={depth + 1} onPlace={onPlace} t={t} />}
          </li>
        );
      })}
    </ol>
  );
}

/** The source of the step: the text it was read from, marked; the picture of its page only when that is a page of the very same file. */
function SourceCompare({ index, item, native, project, pages, t }: {
  index: NativeIndex; item: Node; native?: NativeFile | null; project?: Pinned; pages?: PinnedFile[]; t: Translate;
}) {
  const spans = useMemo(() => spansOf(item), [item]);
  const regions = index.doc.source.regions.filter(region => spans.has(region.id));
  const page = regions[0]?.page ?? 0;
  const picture = native?.source.previews && project ? pages?.[page - 1] ?? null : null;
  const address = usePinnedFile(project ?? '', picture?.id ?? null);
  const file = native?.source.file ?? null;
  const download = usePinnedFile(project ?? '', file?.id ?? null);
  useEffect(() => { document.querySelector('.native-reader .native-source mark')?.scrollIntoView?.({ block: 'nearest' }); }, [item]);
  return (
    <figure className="extract-original native-source" data-native-source>
      <figcaption>
        {t('readerSource')}{page ? ` · ${fill(t('readerSourcePage'), { n: page })}` : ''}
        {file && download && <a href={download} download={file.filename} data-native-source-file> {t('readerSourceFile')}</a>}
      </figcaption>
      {native && !file && <p className="project-note" role="status" data-native-source-missing>{t('readerSourceMissing')}</p>}
      {picture && (picture.available && address ? <img src={address} alt={fill(t('readerSourcePage'), { n: page })} data-native-picture /> : <p className="project-hint">{t('extractNoPicture')}</p>)}
      <ol className="extract-regions">
        {regions.map(region => (
          <li key={region.id} data-region={region.id}>
            <p>{marked(region.text, spans.get(region.id) ?? []).map((run, at) => run.marked ? <mark key={at}>{run.text}</mark> : <span key={at}>{run.text}</span>)}</p>
          </li>
        ))}
      </ol>
      {!regions.length && <p className="project-hint">{t('readerSourceNone')}</p>}
    </figure>
  );
}

/** Every step; one that the chosen size does not work ('0 more times') is listed as such and cannot be picked. */
function Outline({ index, place, onPick, t }: { index: NativeIndex; place: NativePlace; onPick: (node: string) => void; t: Translate }) {
  return (
    <ol className="native-items native-reader-outline">
      {index.steps.map(item => {
        const none = lengthOf(item, place.size).length === 0;
        return (
          <li key={item.id} data-type={item.type} data-selected={item.id === place.node || undefined} data-native-not-worked={none || undefined}>
            <button type="button" className="native-item" aria-current={item.id === place.node ? 'step' : undefined} disabled={none} onClick={() => onPick(item.id)}>
              <span className="native-item-kind">{none ? blockName(item, t) : stepName(index, item, 0, t)}</span>
              {none && <span className="native-item-text">{t('readerNotWorked')}</span>}
              {(item.type === 'prose' || item.type === 'work') && <span className="native-item-text">{item.text}</span>}
            </button>
          </li>
        );
      })}
    </ol>
  );
}

/** Where to start reading: the place kept, if it is one in this document, or the start in the first size. */
export function startPlace(index: NativeIndex, kept: NativePlace | '' | undefined): { place: NativePlace | null; stale: boolean } {
  const known = kept ? check(index, kept, 'position') : null;
  if (known) return { place: known, stale: false };
  return { place: startOf(index, 0, 'native'), stale: Boolean(kept) };
}

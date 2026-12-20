/**
 * Working steps and bookmarks (ADR-026): what the person writes for themselves to follow while they work, with places
 * in the project's own pinned pattern. They are clearly theirs: never the pattern's text, never parsed from it, never
 * checked. Moving between them moves the reading place and nothing else: no count, no part, no other project.
 */
import { useId, useMemo, useState, useSyncExternalStore, type CSSProperties } from 'react';
import { ArrowDown, ArrowUp, Bookmark as BookmarkIcon, BookOpen, ChevronLeft, ChevronRight, Minus, Pencil, Plus, Trash2, X } from 'lucide-react';
import { Dialog, useDirty, useQuestions } from '../components/dialog.tsx';
import { Field, FormDialog } from '../stash/parts.tsx';
import { AMBIGUOUS, lookUp, type Language } from './abbreviations.ts';
import { BINDINGS } from './keys.ts';
import { useApp } from './app.ts';
import type { Fields, RecordSync, Waiting } from './records.ts';
import type { DraftSync } from './sync.ts';
import { fill, type Translate } from './text.ts';
import { textPlace } from './anchors.ts';
import { check, type NativeIndex } from './nativeNav.ts';
import { checkChart } from './chartNav.ts';
import type { ChartIndexes } from './ChartReader.tsx';
import { ANCHOR_FIELDS, type Anchor, type Bookmark, type ChartPlace, type Cue, type NativePlace, type PinnedSource, type ReadingPlace } from './types.ts';

const NOWHERE: Anchor = { source: '', asset: '', page: 0, page_offset: 0, zoom: 1, quote: '', native: '', chart: '' };
const hasPlace = (anchor: Anchor) => Boolean(anchor.source || anchor.native || anchor.chart);
const anchorOf = (item: Anchor): Anchor => Object.fromEntries(ANCHOR_FIELDS.map(name => [name, item[name]])) as unknown as Anchor;

export type Where = 'none' | 'here' | 'unavailable' | 'checking';
export type Locate = (anchor: Anchor) => Where;
/** What a place in the written pattern is called, such as "Row 7 · size M"; null when it is not one in it. */
export type NameNative = (place: NativePlace | ChartPlace) => string | null;

const nativeOf = (anchor: Anchor): NativePlace | null => (anchor.native && typeof anchor.native === 'object' ? anchor.native : null);

/**
 * Where an anchor is in the sources that this device can show, or why it is not there. Never another source instead.
 * `text`: the parts of the pinned text as this device shows them (see anchors.ts); `undefined` while it reads them.
 */
export function placeOf(anchor: Anchor, sources: PinnedSource[], text: string[] | null | undefined, native?: NativeIndex | null, charts?: ChartIndexes): Where {
  if (anchor.chart) {
    if (!charts?.has(anchor.chart.document)) return 'unavailable';
    const index = charts.get(anchor.chart.document);
    return index === undefined ? 'checking' : index && checkChart(index, anchor.chart) ? 'here' : 'unavailable';
  }
  // A place in the written pattern is there only in the very document it was made in (ADR-031); undefined: still reading it.
  const written = nativeOf(anchor);
  if (written) return native === undefined ? 'checking' : check(native, written, 'cue') ? 'here' : 'unavailable';
  if (!anchor.source) return 'none';
  const source = sources.find(item => item.source === anchor.source);
  if (!source) return 'unavailable';
  if (anchor.source === 'text') return source.original?.id === anchor.asset && source.original.available ? textPlace(anchor, text) : 'unavailable';
  if (anchor.source === 'pdf') return source.original?.id === anchor.asset && source.pages[anchor.page]?.available ? 'here' : 'unavailable';
  return source.pages[anchor.page]?.id === anchor.asset && source.pages[anchor.page]!.available ? 'here' : 'unavailable';
}

/** The place that is on the screen now, as an anchor. In a text, words that the person selected there go with it. */
export function currentAnchor(place: ReadingPlace, sources: PinnedSource[], selected = '', native?: NativeIndex | null, charts?: ChartIndexes): Anchor | null {
  if (place.chart && place.chart.view === 'chart') {
    const index = charts?.get(place.chart.document), known = index && checkChart(index, place.chart, true);
    if (!known) return null;
    const { view: _view, ...chart } = known;
    return { ...NOWHERE, chart };
  }
  // Reading the written pattern: the place in it, with the words chosen in its step when they are that step's own.
  if (place.native && place.native.view === 'native') {
    if (!native) return null;
    const { view: _view, ...at } = place.native;
    const quote = selected.replace(/\s+/g, ' ').trim();
    const written = (quote && [...quote].length <= 120 && check(native, { ...at, quote }, 'cue')) || check(native, at, 'cue');
    return written && { ...NOWHERE, native: written };
  }
  const source = sources.find(item => item.source === place.source) ?? sources[0];
  if (!source) return null;
  const page = place.source === source.source ? place.page : 0;
  const asset = source.source === 'images' ? source.pages[page]?.id : source.original?.id;
  if (!asset) return null;
  return {
    source: source.source, asset, page,
    page_offset: place.page_offset, zoom: place.zoom, quote: source.source === 'text' ? selected.replace(/\s+/g, ' ').trim().slice(0, 120) : '',
  };
}

/**
 * Words selected in the pinned text, and the part they start in. Only the words inside that part: a place is one part
 * of the text, and words from the next one would not be found in it.
 */
/** Words selected in the step of the written pattern on the screen. */
export function nativeSelection(): string {
  const selection = typeof window === 'undefined' ? null : window.getSelection();
  const range = selection?.rangeCount ? selection.getRangeAt(0) : null;
  const start = range?.startContainer;
  const element = start instanceof Element ? start : start?.parentElement;
  const step = element?.closest('[data-native-words]');
  return range && step?.contains(range.endContainer) ? range.toString() : '';
}

export function textSelection(): { quote: string; page: number } | null {
  const selection = typeof window === 'undefined' ? null : window.getSelection();
  const range = selection?.rangeCount ? selection.getRangeAt(0).cloneRange() : null;
  const start = range?.startContainer;
  const element = start instanceof Element ? start : start?.parentElement;
  const text = element?.closest('.pattern-list--text .recipe-markdown');
  const block = text ? [...text.children].findIndex(child => child.contains(element!)) : -1;
  if (!range || !text || block < 0) return null;
  const part = text.children[block]!;
  if (!part.contains(range.endContainer)) range.setEnd(part, part.childNodes.length);
  const quote = range.toString();
  return quote.trim() ? { quote, page: block } : null;
}

export function useSteps(sync: RecordSync) {
  const view = useSyncExternalStore(sync.subscribe, sync.view);
  return { cues: view.cues, bookmarks: view.bookmarks };
}

function describePlace(anchor: Anchor, t: Translate, name?: NameNative): string {
  if (anchor.chart) return name?.(anchor.chart) ?? t('projectChart');
  const written = nativeOf(anchor);
  if (written) {
    const where = name?.(written) ?? t('readerPlace');
    return written.quote ? `${where} · “${written.quote}”` : where;
  }
  if (!anchor.source) return t('stepNoPlace');
  const where = fill(t(anchor.source === 'text' ? 'stepPlaceText' : 'stepPlacePage'), { n: anchor.page + 1 });
  return anchor.quote ? `${where} · “${anchor.quote}”` : where;
}

const whereText = (anchor: Anchor, where: Where, t: Translate, name?: NameNative) =>
  where === 'unavailable' ? t('stepPlaceUnavailable') : where === 'checking' ? t('stepPlaceChecking') : describePlace(anchor, t, name);

// ── The step on the screen ──

export function CurrentStep({ sync, place, locate, name, scale, onScale, onGo, onShowAll, t }: {
  sync: RecordSync; place: DraftSync<ReadingPlace>; locate: Locate; name?: NameNative; scale: number; onScale: (scale: number) => void;
  onGo: (target: Cue | null) => void; onShowAll: () => void; t: Translate;
}) {
  const { cues } = useSteps(sync);
  const placeView = useSyncExternalStore(place.subscribe, place.view);
  const chosen = placeView.value?.cue ?? '';
  const index = cues.findIndex(item => item.id === chosen);
  const cue = index >= 0 ? cues[index]! : null;
  const where = cue ? locate(cue) : 'none';
  const go = (direction: 1 | -1) => {
    const next = index < 0 ? (direction > 0 ? cues[0] : cues.at(-1)) : cues[index + direction];
    if (next) onGo(next);
  };
  if (!cues.length) return (
    <div className="current-step current-step--empty" data-current-step="none">
      <p>{t('stepsNone')}</p>
      <button type="button" className="project-button" onClick={onShowAll}><Plus size={16} /> {t('stepAdd')}</button>
    </div>
  );
  return (
    <section className="current-step" aria-label={t('stepsTitle')} data-current-step={cue?.id ?? 'none'} style={{ '--step-scale': scale } as CSSProperties}>
      <div className="current-step-bar">
        <button type="button" className="project-icon-button" onClick={() => go(-1)} disabled={index === 0} aria-label={t('stepPrevious')} data-step-go="-1"><ChevronLeft size={22} /></button>
        <span className="current-step-count">{cue ? fill(t('stepOf'), { n: index + 1, total: cues.length }) : t('stepNoneChosen')}</span>
        <button type="button" className="project-icon-button" onClick={() => go(1)} disabled={index === cues.length - 1} aria-label={t('stepNext')} data-step-go="1"><ChevronRight size={22} /></button>
        <span className="current-step-size">
          <button type="button" className="project-icon-button" onClick={() => onScale(Math.max(0.8, Math.round((scale - 0.25) * 100) / 100))} disabled={scale <= 0.8} aria-label={t('readingSmaller')}><Minus size={16} /></button>
          <button type="button" className="project-icon-button" onClick={() => onScale(Math.min(2.5, Math.round((scale + 0.25) * 100) / 100))} disabled={scale >= 2.5} aria-label={t('readingLarger')}><Plus size={16} /></button>
        </span>
        <button type="button" className="project-button current-step-all" onClick={onShowAll}>{t('stepsAll')}</button>
      </div>
      {cue ? <div className="current-step-body" aria-live="polite">
        <small className="current-step-kind">{t('stepOwn')}{cue.waiting ? ` · ${t('saveDeviceShort')}` : ''}</small>
        {cue.label && <strong className="current-step-label">{cue.label}</strong>}
        <p className="current-step-text">{cue.body}</p>
        {where === 'unavailable' && <p className="project-note" role="status" data-step-place="unavailable">{t('stepPlaceUnavailable')}</p>}
        {where === 'checking' && <p className="project-note" role="status" data-step-place="checking">{t('stepPlaceChecking')}</p>}
        {where === 'here' && <small className="current-step-place" data-step-place="here">{describePlace(cue, t, name)}</small>}
      </div> : <p className="current-step-text current-step-text--none">{t(chosen ? 'stepRemoved' : 'stepChoose')}</p>}
    </section>
  );
}

// ── Writing a step or a bookmark ──

function StepForm({ kind, item, here, name, onSave, onClose, t }: {
  kind: 'cue' | 'bookmark'; item: Cue | Bookmark | null; here: Anchor | null; name?: NameNative; onSave: (values: Fields) => void; onClose: () => void; t: Translate;
}) {
  const [label, setLabel] = useState(item ? (kind === 'cue' ? (item as Cue).label : (item as Bookmark).name) : '');
  const [body, setBody] = useState(kind === 'cue' ? (item as Cue | null)?.body ?? '' : '');
  const kept = item ? anchorOf(item) : NOWHERE;
  // A bookmark is a place; a step may have one. A new one takes the place on the screen when the person says so.
  const [placed, setPlaced] = useState<'keep' | 'here' | 'none'>(kind === 'bookmark' && !item ? 'here' : item && hasPlace(item) ? 'keep' : 'none');
  const dirty = useDirty([label, body, placed]);
  const anchor = placed === 'here' ? here : placed === 'keep' ? kept : NOWHERE;
  const missing = kind === 'cue' ? !body.trim() : !label.trim() || !(anchor && hasPlace(anchor));
  const id = useId();
  return (
    <FormDialog title={t(item ? (kind === 'cue' ? 'stepEdit' : 'bookmarkEdit') : (kind === 'cue' ? 'stepAdd' : 'bookmarkAdd'))} action={t('save')} t={t} local dirty={dirty}
      disabled={missing} onClose={onClose} onSubmit={() => anchor && onSave({ ...(kind === 'cue' ? { label: label.trim(), body: body.trim() } : { name: label.trim() }), ...anchor })}>
      <p className="project-hint">{t(kind === 'cue' ? 'stepOwnText' : 'bookmarkOwnText')}</p>
      <Field label={t(kind === 'cue' ? 'stepLabel' : 'bookmarkName')}><input value={label} maxLength={80} data-step-field="label" onChange={event => setLabel(event.target.value)} /></Field>
      {kind === 'cue' && <Field label={t('stepBody')} hint={fill(t('stepBodyHint'), { n: 2000 })}>
        <textarea rows={4} maxLength={2000} value={body} data-step-field="body" aria-required="true" onChange={event => setBody(event.target.value)} />
      </Field>}
      <fieldset className="step-place" aria-describedby={`${id}-where`}>
        <legend>{t('stepPlace')}</legend>
        {item && hasPlace(item) && <label><input type="radio" name={`${id}-place`} checked={placed === 'keep'} onChange={() => setPlaced('keep')} /> {describePlace(kept, t, name)}</label>}
        <label><input type="radio" name={`${id}-place`} checked={placed === 'here'} disabled={!here} data-step-place-here onChange={() => setPlaced('here')} />
          {here ? `${t('stepPlaceHere')} · ${describePlace(here, t, name)}` : t('stepPlaceHereNone')}</label>
        {kind === 'cue' && <label><input type="radio" name={`${id}-place`} checked={placed === 'none'} onChange={() => setPlaced('none')} /> {t('stepNoPlace')}</label>}
        <small id={`${id}-where`}>{t('stepPlaceHint')}</small>
      </fieldset>
      {missing && <p className="project-hint" role="status" data-step-missing>{t(kind === 'cue' ? 'stepNeedsBody' : 'bookmarkNeedsName')}</p>}
    </FormDialog>
  );
}

// ── Stitch words ──

export function LookupDialog({ onClose }: { onClose: () => void }) {
  const { t, language } = useApp();
  const [query, setQuery] = useState('');
  const found = useMemo(() => lookUp(query), [query]);
  const words = (['en', 'no', 'de', 'fr', 'es', 'hu'].includes(language) ? language : 'en') as Language;
  return (
    <Dialog label={t('lookupTitle')} className="project-dialog lookup-dialog" onClose={onClose}>
      {close => <>
        <header><h2>{t('lookupTitle')}</h2><button type="button" className="project-icon-button" onClick={close} aria-label={t('close')}><X size={20} /></button></header>
        <div className="project-dialog-body">
          <p className="project-hint">{t('lookupText')}</p>
          <Field label={t('lookupSearch')}><input type="search" value={query} data-lookup-search onChange={event => setQuery(event.target.value)} /></Field>
          <table className="lookup-table">
            <thead><tr><th scope="col">{t('lookupUs')}</th><th scope="col">{t('lookupUk')}</th><th scope="col">{t('lookupMeaning')}</th></tr></thead>
            <tbody>{found.map(term => (
              <tr key={`${term.us}/${term.uk}`} data-term={term.us}>
                <td><strong>{term.us || '?'}</strong><br /><small>{term.name.us}</small></td>
                <td><strong>{term.uk || '?'}</strong><br /><small>{term.name.uk}</small></td>
                <td>{term.meaning[words]}{(AMBIGUOUS.has(term.us) || AMBIGUOUS.has(term.uk)) && <small className="lookup-warning"> {t('lookupAmbiguous')}</small>}</td>
              </tr>
            ))}</tbody>
          </table>
          {!found.length && <p role="status">{t('lookupNone')}</p>}
          <p className="project-hint lookup-source">{t('lookupSource')}</p>
        </div>
      </>}
    </Dialog>
  );
}

// ── All steps and bookmarks ──

export default function StepsPanel({ sync, place, sources, native, charts, locate, name, onGo, onJump, t }: {
  sync: RecordSync; place: DraftSync<ReadingPlace>; sources: PinnedSource[]; native?: NativeIndex | null; charts?: ChartIndexes; locate: Locate; name?: NameNative; onGo: (target: Cue | null) => void; onJump: (target: Bookmark) => void; t: Translate;
}) {
  const { ask } = useQuestions();
  const { cues, bookmarks } = useSteps(sync);
  const placeView = useSyncExternalStore(place.subscribe, place.view);
  const [editing, setEditing] = useState<{ kind: 'cue' | 'bookmark'; item: Cue | Bookmark | null; here: Anchor | null } | null>(null);
  const [lookup, setLookup] = useState(false);
  const chosen = placeView.value?.cue ?? '';

  const open = (kind: 'cue' | 'bookmark', item: Cue | Bookmark | null) => {
    const value = placeView.value;
    const reading = (value?.native && value.native.view === 'native') || (value?.chart && value.chart.view === 'chart');
    const selected = reading ? null : textSelection();
    const here = !value ? null : reading ? currentAnchor(value, sources, nativeSelection(), native, charts)
      : currentAnchor(selected ? { ...value, source: 'text', page: selected.page } : value, sources, selected?.quote, native, charts);
    setEditing({ kind, item, here });
  };
  const save = (values: Fields) => {
    if (!editing) return;
    const { kind, item } = editing;
    const list: (Cue | Bookmark)[] = kind === 'cue' ? cues : bookmarks;
    if (item) sync.change(kind, item, values);
    else sync.add(kind, { ...values, position: Math.max(0, ...list.map(entry => entry.position)) + 1 });
    setEditing(null);
  };
  const move = (item: Waiting<Cue>, direction: 1 | -1) => {
    const index = cues.indexOf(item), other = cues[index + direction];
    if (!other) return;
    const beyond = cues[index + 2 * direction];
    // Between the neighbour and the one after it, so only this step changes.
    const position = beyond ? (other.position + beyond.position) / 2 : other.position + direction;
    sync.change('cue', item, { position });
  };
  const remove = async (kind: 'cue' | 'bookmark', item: Cue | Bookmark) => {
    if (await ask({ text: t(kind === 'cue' ? 'stepRemoveConfirm' : 'bookmarkRemoveConfirm'), confirm: t('remove'), danger: true })) sync.change(kind, item, { removed: true });
  };

  return (
    <div className="steps-panel" data-steps>
      <p className="project-hint">{t('stepsText')}</p>
      <ol className="steps-list">
        {cues.map((cue, index) => (
          <li key={cue.id} className={cue.id === chosen ? 'steps-item steps-item--chosen' : 'steps-item'} data-step={cue.id} aria-current={cue.id === chosen ? 'step' : undefined}>
            <button type="button" className="steps-item-main" onClick={() => onGo(cue)}>
              <strong>{cue.label || fill(t('stepNumber'), { n: index + 1 })}</strong>
              <span>{cue.body}</span>
              <small data-step-where={locate(cue)}>{whereText(cue, locate(cue), t, name)}{cue.waiting ? ` · ${t('saveDeviceShort')}` : ''}</small>
            </button>
            <span className="steps-item-actions">
              <button type="button" className="project-icon-button" onClick={() => move(cue, -1)} disabled={index === 0} aria-label={fill(t('stepMoveUp'), { n: index + 1 })}><ArrowUp size={16} /></button>
              <button type="button" className="project-icon-button" onClick={() => move(cue, 1)} disabled={index === cues.length - 1} aria-label={fill(t('stepMoveDown'), { n: index + 1 })}><ArrowDown size={16} /></button>
              <button type="button" className="project-icon-button" onClick={() => open('cue', cue)} aria-label={fill(t('stepEditNamed'), { n: index + 1 })}><Pencil size={16} /></button>
              <button type="button" className="project-icon-button" onClick={() => void remove('cue', cue)} aria-label={fill(t('stepRemoveNamed'), { n: index + 1 })}><Trash2 size={16} /></button>
            </span>
          </li>
        ))}
      </ol>
      <div className="household-actions">
        <button type="button" className="project-button" data-step-add onClick={() => open('cue', null)}><Plus size={16} /> {t('stepAdd')}</button>
        <button type="button" className="project-button" data-lookup onClick={() => setLookup(true)}><BookOpen size={16} /> {t('lookupTitle')}</button>
      </div>

      <h3 className="steps-heading"><BookmarkIcon size={16} /> {t('bookmarksTitle')}</h3>
      <ul className="steps-list">
        {bookmarks.map(mark => (
          <li key={mark.id} className="steps-item" data-bookmark={mark.id}>
            <button type="button" className="steps-item-main" onClick={() => onJump(mark)} disabled={locate(mark) !== 'here'}>
              <strong>{mark.name}</strong>
              <small data-step-where={locate(mark)}>{whereText(mark, locate(mark), t, name)}{mark.waiting ? ` · ${t('saveDeviceShort')}` : ''}</small>
            </button>
            <span className="steps-item-actions">
              <button type="button" className="project-icon-button" onClick={() => open('bookmark', mark)} aria-label={fill(t('bookmarkEditNamed'), { name: mark.name })}><Pencil size={16} /></button>
              <button type="button" className="project-icon-button" onClick={() => void remove('bookmark', mark)} aria-label={fill(t('bookmarkRemoveNamed'), { name: mark.name })}><Trash2 size={16} /></button>
            </span>
          </li>
        ))}
      </ul>
      {!bookmarks.length && <p className="project-hint">{t('bookmarksNone')}</p>}
      <button type="button" className="project-button" data-bookmark-add disabled={!sources.length && !(placeView.value?.native && native) && !placeView.value?.chart} onClick={() => open('bookmark', null)}><Plus size={16} /> {t('bookmarkAdd')}</button>

      <details className="steps-keys" data-keys-help>
        <summary>{t('keysTitle')}</summary>
        <p className="project-hint">{t('keysText')}</p>
        <dl>{BINDINGS.map(item => <div key={item.action}><dt>{item.keys.join(' · ')}</dt><dd>{t(item.action)}</dd></div>)}</dl>
      </details>

      {editing && <StepForm kind={editing.kind} item={editing.item} here={editing.here} name={name} t={t} onSave={save} onClose={() => setEditing(null)} />}
      {lookup && <LookupDialog onClose={() => setLookup(false)} />}
    </div>
  );
}

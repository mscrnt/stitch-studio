import {browserStorage} from '../utils/preview.mjs';
import { useCallback, useEffect, useRef, useState, useSyncExternalStore, type FormEvent, type ReactNode } from 'react';
import { ArrowLeft, BookOpenText, Check, CloudOff, Download, EyeOff, FileText, HardDrive, Keyboard, Loader, Maximize2, Minimize2, Minus, MoreHorizontal, Pencil, Plus, Redo2, SlidersHorizontal, StickyNote, Sun, Trash2, Undo2, X } from 'lucide-react';
import { Leftover, OfflineControl, useStatus } from '../offline/Offline.tsx';
import { Dialog, dialogOpen, useDialog, useQuestions } from '../components/dialog.tsx';
import { removeKept } from '../offline/keep.ts';
import { isCurrent, onVisitEnd } from '../offline/visit.ts';
import { keyAction, pageCovered, readPress } from './keys.ts';
import { usePreferences } from './preferences.ts';
import { TOOLS, defaultTools, readTools, saveTools, useWide, type Tools } from './tools.ts';
import StepsPanel, { CurrentStep, placeOf, type Locate, type NameNative } from './Steps.tsx';
import NativeReader, { placeName, startPlace, useNativeIndex } from './NativeReader.tsx';
import { check, startOf } from './nativeNav.ts';
import ChartReader, { chartPlaceName, useChartIndexes } from './ChartReader.tsx';
import { checkChart, firstChartPlace } from './chartNav.ts';
import { browserWake, WakeLease, type WakeState } from './wake.ts';
import { useApp } from './app.ts';
import {
  ApiError, addCounter, adoptEarlierProgress, assetUrl, deleteProject, discardWork, followServer, freshProject, isOver, isUnreachable, newId, openProject, projectSync,
  readNotes, readPlace, removeCounter, renderPages, sendWaiting, updateProject, type OpenedProject, type ProjectSync,
} from './api.ts';
import PatternPages, { TextParts } from './PatternPages.tsx';
import AddedPattern from './AddedPattern.tsx';
import { KeepControls, useFullscreen } from '../reading/Immersive.tsx';
import Photos from './Photos.tsx';
import ProgressPanel, { Decisions, TimerChip } from './Progress.tsx';
import ExportDialog from '../library/ExportDialog.tsx';
import MaterialsPanel, { endingText } from '../stash/MaterialsPanel.tsx';
import { loadMaterials } from '../stash/api.ts';
import { saveStatus, type CounterSync, type CounterView, type SaveStatus } from './sync.ts';
import { counterName, describeChange, fill, isStandard, type Translate } from './text.ts';
import { ENDED_STATUSES, OPEN_STATUSES, isEnded, type Anchor, type Bookmark, type ChartPlace, type Counter, type Cue, type NativePlace, type Project, type ProjectStatus, type ReadingPlace } from './types.ts';
import './projects.css';

type Panel = 'pattern' | 'steps' | 'counters' | 'progress' | 'notes' | 'materials';

const STATUS_TEXT: Record<Exclude<SaveStatus['kind'], 'problem'>, string> = {
  unstored: 'saveUnstored', attention: 'saveAttention', device: 'saveDevice', saving: 'saveBusy', saved: 'saveDone',
};

function SaveState({ sync, t, onShow, onGone }: { sync: ProjectSync; t: Translate; onShow: (panel: 'notes' | 'progress') => void; onGone: () => void }) {
  const counters = useSyncExternalStore(sync.counters.subscribe, sync.counters.view);
  const notes = useSyncExternalStore(sync.notes.subscribe, sync.notes.view);
  const place = useSyncExternalStore(sync.place.subscribe, sync.place.view);
  const records = useSyncExternalStore(sync.records.subscribe, sync.records.view);
  const status = saveStatus(counters, notes, place, records);
  const trouble = status.kind === 'attention' || status.kind === 'problem' || status.kind === 'unstored';
  const gone = status.kind === 'problem' && status.problem === 'not_found';
  // A newer version of the app owns the storage now. Waiting does not help this window.
  const outdated = status.kind === 'unstored' && [counters, notes, place, records].some(part => part.storage === 'outdated');
  return (
    <div className={`save-state ${trouble ? 'save-state--problem' : ''}`} role="status" data-save={status.kind} title={status.kind === 'saved' || status.kind === 'saving' ? t(STATUS_TEXT[status.kind]) : undefined}>
      {trouble ? <CloudOff size={16} /> : status.kind === 'saving' ? <Loader size={16} /> : status.kind === 'device' ? <HardDrive size={16} /> : <Check size={16} />}
      {status.kind === 'device' && <span className="save-short">{t('saveDeviceShort')}</span>}
      <span>{t(status.kind === 'problem' ? (gone ? 'saveNotFound' : 'saveSignedOut') : outdated ? 'storageOutdated' : STATUS_TEXT[status.kind])}</span>
      {gone && <button type="button" onClick={onGone}>{t('goneShow')}</button>}
      {status.kind === 'attention' && status.about === 'notes' && <button type="button" onClick={() => onShow('notes')}>{t('projectNotes')}</button>}
      {status.kind === 'attention' && status.about === 'records' && <button type="button" onClick={() => onShow('progress')}>{t('projectProgress')}</button>}
      {(status.kind === 'device' || (status.kind === 'unstored' && !outdated)) && <button type="button" onClick={sendWaiting}>{t('saveRetryNow')}</button>}
    </div>
  );
}

function CounterControl({ counter, sync, view, ended, t, onRemove, extra = null }: {
  counter: Counter; sync: CounterSync; view: CounterView; ended: boolean; t: Translate; onRemove?: () => void; extra?: ReactNode;
}) {
  const name = counterName(t, counter);
  const value = view.values[counter.key] ?? counter.value;
  return (
    <div className="counter" role="group" aria-label={name} data-counter={counter.key}>
      <div className="counter-head">
        <span className="counter-name">{name}</span>
        <button type="button" className="project-icon-button" onClick={() => sync.undo(counter.key)}
          disabled={ended || !view.canUndo[counter.key]} aria-label={fill(t('counterUndo'), { name })}><Undo2 size={18} /></button>
        <button type="button" className="project-icon-button" onClick={() => sync.redo(counter.key)}
          disabled={ended || !view.canRedo[counter.key]} aria-label={fill(t('counterRedo'), { name })}><Redo2 size={18} /></button>
        {onRemove && <button type="button" className="project-icon-button" onClick={onRemove}
          aria-label={fill(t('counterRemove'), { name })}><X size={18} /></button>}
        {extra}
      </div>
      <div className="counter-body">
        <button type="button" className="counter-step" onClick={() => sync.count(counter.key, -1)} disabled={ended || value <= 0}
          aria-label={fill(t('counterTake'), { name })}><Minus size={24} /></button>
        <output className="counter-value" aria-live="polite">{value}</output>
        <button type="button" className="counter-step counter-step--add" onClick={() => sync.count(counter.key, 1)} disabled={ended}
          aria-label={fill(t('counterAdd'), { name })}><Plus size={28} /></button>
      </div>
    </div>
  );
}

function CounterPanel({ projectId, sync, view, ended, t }: {
  projectId: string; sync: CounterSync; view: CounterView; ended: boolean; t: Translate;
}) {
  const { ask } = useQuestions();
  const [label, setLabel] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const { online } = useStatus();
  const key = useRef('');

  const change = async (action: () => ReturnType<typeof addCounter>) => {
    setFailed(false);
    setBusy(true);
    try {
      sync.accept((await action()).counters);
      return true;
    } catch {
      setFailed(true);
      return false;
    } finally {
      setBusy(false);
    }
  };
  const add = async (event: FormEvent) => {
    event.preventDefault();
    if (!label?.trim() || busy) return;
    key.current ||= `extra-${newId()}`;   // the same key again if the first answer was lost
    if (await change(() => addCounter(projectId, key.current, label.trim()))) { key.current = ''; setLabel(null); }
  };
  const remove = async (counter: Counter) => {
    if (await ask({ text: fill(t('counterRemoveConfirm'), { name: counterName(t, counter) }), confirm: t('remove'), danger: true })) void change(() => removeCounter(projectId, counter.key));
  };

  return (
    <div className="counter-panel">
      {ended && <p className="project-note">{t('projectEnded')}</p>}
      <div className="counter-grid">
        {view.counters?.items.map(counter => (
          <CounterControl key={counter.key} counter={counter} sync={sync} view={view} ended={ended} t={t}
            onRemove={isStandard(counter.key) || !online ? undefined : () => void remove(counter)} />
        ))}
      </div>
      {failed && <p className="project-error" role="alert">{t('projectActionFailed')}</p>}
      {label === null
        ? <button type="button" className="project-button" disabled={!online} title={online ? undefined : t('needsConnection')} onClick={() => setLabel('')}><Plus size={16} /> {t('toolCounterNew')}</button>
        : <form className="counter-new" onSubmit={add}>
          <input autoFocus value={label} maxLength={120} placeholder={t('toolCounterNamePlaceholder')} aria-label={t('toolCounterNameLabel')}
            onChange={event => { key.current = ''; setLabel(event.target.value); }} />
          <button type="submit" className="project-button project-button--main" disabled={busy || !label.trim()}>{t('navAdd')}</button>
          <button type="button" className="project-button" onClick={() => setLabel(null)}>{t('cancel')}</button>
        </form>}
    </div>
  );
}

function NotesPanel({ sync, t }: { sync: ProjectSync['notes']; t: Translate }) {
  const { value = '', state, theirs, rejected } = useSyncExternalStore(sync.subscribe, sync.view);
  return (
    <div className="notes-panel">
      {state === 'conflict' && (
        <div className="project-question" role="alert">
          <p>{t('conflictNotes')}</p>
          <details open><summary>{t('conflictOther')}</summary><pre>{theirs}</pre></details>
          <div>
            <button type="button" className="project-button" onClick={() => sync.resolve(value)}>{t('conflictMine')}</button>
            <button type="button" className="project-button" onClick={() => sync.resolve(theirs ?? '')}>{t('conflictTheirs')}</button>
            <button type="button" className="project-button" onClick={() => sync.resolve([theirs, value].filter(Boolean).join('\n\n'))}>{t('conflictBoth')}</button>
          </div>
        </div>
      )}
      {rejected && <p className="project-error" role="alert">{t('saveRefused')}</p>}
      <textarea value={value} onChange={event => sync.edit(event.target.value)} onBlur={sync.retry}
        placeholder={t('projectNotesPlaceholder')} aria-label={t('projectNotes')} />
    </div>
  );
}

/** The extras beside the pattern. A change shows at once; nothing in a tool changes by hiding it. */
function ToolsDialog({ tools, onChange, onClose, t }: { tools: Tools; onChange: (tools: Tools) => void; onClose: () => void; t: Translate }) {
  return (
    <Dialog label={t('toolsTitle')} className="project-dialog tools-dialog" onClose={onClose}>
      {close => <>
        <header><h2>{t('toolsTitle')}</h2><button type="button" className="project-icon-button" onClick={close} aria-label={t('close')}><X size={20} /></button></header>
        <div className="project-dialog-body">
          <p className="project-hint">{t('toolsIntro')}</p>
          <div className="tools-list" role="group" aria-label={t('toolsTitle')}>
            {TOOLS.map(tool => (
              <label key={tool} className="project-check tools-choice" data-tool={tool}>
                <input type="checkbox" checked={tools[tool]} onChange={event => onChange({ ...tools, [tool]: event.target.checked })} />
                <span><strong>{t(`tool_${tool}`)}</strong><small>{t(`tool_${tool}Hint`)}</small></span>
              </label>
            ))}
          </div>
          <p className="project-hint" data-tools-kept>{t('toolsKept')}</p>
        </div>
        <footer><button type="button" className="project-button project-button--main" data-tools-done onClick={close}>{t('toolsDone')}</button></footer>
      </>}
    </Dialog>
  );
}

function ProjectTitle({ project, name, setName, t, onSave }: {
  project: Project; name: string | null; setName: (name: string | null) => void; t: Translate; onSave: (change: { name: string }) => Promise<boolean>;
}) {
  const { online } = useStatus();
  if (name === null) return (
    <h1><span>{project.name}</span> <button type="button" className="project-icon-button" disabled={!online} onClick={() => setName(project.name)} aria-label={t('projectRename')} title={online ? undefined : t('needsConnection')}><Pencil size={16} /></button></h1>
  );
  return (
    <form className="project-rename" onSubmit={async event => { event.preventDefault(); if (name.trim() && await onSave({ name: name.trim() })) setName(null); }}>
      <input autoFocus value={name} maxLength={200} aria-label={t('projectName')} onChange={event => setName(event.target.value)}
        onKeyDown={event => { if (event.key === 'Escape') setName(null); }} />
      <button type="submit" className="project-icon-button" disabled={!name.trim()} aria-label={t('save')}><Check size={18} /></button>
      <button type="button" className="project-icon-button" onClick={() => setName(null)} aria-label={t('cancel')}><X size={18} /></button>
    </form>
  );
}

function Workbench({ initial, sync, onBack, onOpenPattern, onGone, onForgotten }: {
  initial: Project; sync: ProjectSync; onBack: () => void; onOpenPattern: (id: string) => void; onGone: () => void; onForgotten: () => void;
}) {
  const { t, user, visit, language } = useApp();
  const { ask } = useQuestions();
  const { online } = useStatus();
  const [project, setProject] = useState(initial);
  const [panel, setPanel] = useState<Panel>('pattern');
  const [message, setMessage] = useState('');
  const [preparing, setPreparing] = useState<'' | 'busy' | 'failed'>('');
  // ST-160: a pattern added to the project that is shown instead of its own. Its steps, bookmarks and charts are of its own only.
  const [shownLink, setShownLink] = useState<string | null>(null);
  const [addedPages, setAddedPages] = useState(false);   // an added pattern shows its pages, with fullscreen in their bar
  const [jump, setJump] = useState(0);
  useEffect(() => { setShownLink(null); }, [jump]);   // going to a step or a place is going to the project's own pattern
  const [exporting, setExporting] = useState(false);
  const [name, setName] = useState<string | null>(null);   // while it is being changed
  const [more, setMore] = useState(false);   // on a phone these are behind a button
  const links = useRef<HTMLDivElement>(null);
  useDialog(links, { open: more, modal: false, onClose: () => setMore(false) });
  const dockKey = `stitch_project_v1:${user.id}:${project.id}:dock`;
  const [dock, setDock] = useState(() => { try { return browserStorage().getItem(dockKey) ?? 'round'; } catch { return 'round'; } });
  const counters = useSyncExternalStore(sync.counters.subscribe, sync.counters.view);
  const place = useSyncExternalStore(sync.place.subscribe, sync.place.view);
  const mounted = useRef(true);
  const side = useRef<HTMLElement>(null);
  const notesSection = useRef<HTMLElement>(null);
  const progressSection = useRef<HTMLElement>(null);
  const stepsSection = useRef<HTMLElement>(null);
  const root = useRef<HTMLDivElement>(null);
  const { id } = project;
  const { preferences } = usePreferences(visit);
  const records = useSyncExternalStore(sync.records.subscribe, sync.records.view);

  // How large steps read on this device. It starts at the person's own choice, and works without a connection.
  const sizeKey = `stitch_project_v1:${user.id}:step-size`;
  const [scale, setScale] = useState<number | null>(() => { try { const value = Number(browserStorage().getItem(sizeKey)); return value >= 0.8 && value <= 2.5 ? value : null; } catch { return null; } });
  const stepScale = scale ?? preferences.reading_scale;
  const chooseScale = (value: number) => { setScale(value); try { browserStorage().setItem(sizeKey, String(value)); } catch { /* only a convenience */ } };

  // Keys count only when the person turned them on for this project, here.
  const keysKey = `stitch_project_v1:${user.id}:${id}:keys`;
  const [keysOn, setKeysOn] = useState(() => { try { return browserStorage().getItem(keysKey) === 'on'; } catch { return false; } });
  const chooseKeys = (on: boolean) => { setKeysOn(on); try { if (on) browserStorage().setItem(keysKey, 'on'); else browserStorage().removeItem(keysKey); } catch { /* this visit only */ } };

  // The extras beside the pattern (ST-156): the person's own choice on this device, or until then what fits the screen.
  const wide = useWide();
  const [chosenTools, setChosenTools] = useState(() => readTools(user.id, user.library));
  // Yarn this project holds, or needs, keeps its materials in sight on a narrow screen too: asked only while no choice is made.
  const [materialsUsed, setMaterialsUsed] = useState(false);
  useEffect(() => {
    if (chosenTools || wide || !online) return undefined;
    let live = true;
    loadMaterials(id).then(value => { if (live) setMaterialsUsed(value.lots.length > 0 || value.needs.length > 0 || value.earlier.length > 0); }, () => undefined);
    return () => { live = false; };
  }, [id, chosenTools, wide, online, project.version]);
  const usedNow: Partial<Tools> = {
    steps: records.cues.length > 0 || records.bookmarks.length > 0,
    counters: keysOn || (counters.counters?.items ?? []).some(item => (counters.values[item.key] ?? item.value) > 0),
    progress: Boolean(records.run) || records.parts.length > 0 || records.reminders.length > 0 || records.work.length > 0 || (records.records?.photos.length ?? 0) > 0,
    materials: materialsUsed,
    helpers: keysOn,
  };
  // Once a tool is in use it stays for this visit: a count back at 0 or the last step removed keeps its controls and its undo.
  const inUse = useRef<Partial<Tools>>({});
  for (const tool of TOOLS) if (usedNow[tool]) inUse.current[tool] = true;
  const tools = chosenTools ?? defaultTools(wide, inUse.current);
  const chooseTools = (next: Tools) => { setChosenTools(next); saveTools(user.id, user.library, next); if (!next.notes) setNotesOpen(false); };
  const [customizing, setCustomizing] = useState(false);
  /** Asked for by a message about it: shown for this visit, whatever the choice. */
  const [opened, setOpened] = useState<Panel | null>(null);
  const shows = (key: Panel) => key === 'pattern' || opened === key
    || (key === 'progress' ? tools.progress || Boolean(records.run) : key === 'notes' ? tools.notes && wide : tools[key]);
  // Put away on a phone, and brought back: the counts stay as they are.
  const hiddenKey = `stitch_project_v1:${user.id}:${project.id}:dock-hidden`;
  const [dockHidden, setDockHidden] = useState(() => { try { return browserStorage().getItem(hiddenKey) === 'yes'; } catch { return false; } });
  const hideDock = (hidden: boolean) => {
    setDockHidden(hidden);
    try { if (hidden) browserStorage().setItem(hiddenKey, 'yes'); else browserStorage().removeItem(hiddenKey); } catch { /* this visit only */ }
  };
  const [notesOpen, setNotesOpen] = useState(false);

  // Keeping the screen on: one lease for this visit of this project, closed with it.
  const [lease] = useState(() => new WakeLease(browserWake()));
  const wake = useSyncExternalStore(lease.subscribe, () => lease.state) as WakeState;
  useEffect(() => {
    const seen = () => lease.visibility();
    document.addEventListener('visibilitychange', seen);
    const ended = onVisitEnd(() => lease.close());
    return () => { document.removeEventListener('visibilitychange', seen); ended(); lease.close(); };
  }, [lease]);

  // Fullscreen: the pattern and nothing else. The browser's own full screen when it allows it, the window otherwise.
  // The same piece reads a pattern in the library (reading/Immersive.tsx).
  const { focus, enter: enterFocus, leave: leaveFullscreen } = useFullscreen(root);
  // The counters are reachable in fullscreen, never there by themselves: asked for, and gone again on the way out.
  const [focusCounters, setFocusCounters] = useState(false);
  const leaveFocus = useCallback(() => { setFocusCounters(false); leaveFullscreen(); }, [leaveFullscreen]);
  // The parts of the pinned text as this device shows them: places in the text are checked against these.
  const [textParts, setTextParts] = useState<string[] | null | undefined>(undefined);

  // An answer that was overtaken by a newer one must not bring old details back.
  const take = useCallback((next: Project) => {
    followServer(next);
    sync.counters.accept(next.counters);
    sync.notes.accept(readNotes(next.notes));
    sync.place.accept(readPlace(next.position));
    sync.records.accept(next.records);
    if (mounted.current) setProject(current => (next.version >= current.version ? next : current));
  }, [sync]);

  useEffect(() => {
    mounted.current = true;
    const look = () => {
      if (document.visibilityState === 'hidden') { sendWaiting(); return; }
      freshProject(id).then(take, (error: unknown) => {
        if (error instanceof ApiError && error.status === 404) onGone();
        // Otherwise the next save reports a lost connection.
      });
    };
    if (online) look();   // also after the connection returns
    document.addEventListener('visibilitychange', look);
    window.addEventListener('pagehide', sendWaiting);
    return () => {
      mounted.current = false;
      document.removeEventListener('visibilitychange', look);
      window.removeEventListener('pagehide', sendWaiting);
      sendWaiting();   // do not wait for the typing pause when leaving
    };
  }, [id, take, online, onGone]);

  const act = async (action: () => Promise<Project>): Promise<boolean> => {
    setMessage('');
    try {
      take(await action());
      return true;
    } catch (error) {
      const stale = error instanceof ApiError && error.code === 'stale';
      if (stale) await freshProject(id).then(take, () => undefined);
      if (mounted.current) setMessage(t(stale ? 'projectChanged' : isUnreachable(error) ? 'needsConnection' : 'projectActionFailed'));
      return false;
    }
  };
  const save = (change: { name?: string; status?: ProjectStatus }) => act(() => updateProject(id, { version: project.version, ...change }, user.library));

  // Ending a project frees what it holds, so say so first. The server does it in any case.
  const changeStatus = async (status: ProjectStatus) => {
    if (isEnded(status) && !isEnded(project.status)) {
      const text = await endingText(id, status, t, language).catch(() => t('endingReleases'));
      if (text && !await ask({ title: t(`project_${status}`), text })) return;
    }
    if (isCurrent(visit)) await save({ status });
  };
  const remove = async () => {
    if (!await ask({ text: t('deleteProjectSessionConfirm'), confirm: t('deleteProjectSession'), danger: true }) || !isCurrent(visit)) return;
    setMessage('');
    try {
      await deleteProject(id);
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 404)) {   // otherwise it is gone already, perhaps after an answer that was lost
        if (mounted.current) setMessage(t(isUnreachable(error) ? 'needsConnection' : 'projectActionFailed'));
        return;
      }
    }
    // What this device still has of it goes as well. If it cannot be removed now, the list of projects offers to do it.
    await discardWork(user.id, id).catch(() => undefined);
    await removeKept(id).catch(() => undefined);
    onBack();
  };

  const added = project.patterns?.find(link => link.id === shownLink) ?? null;
  const pdf = project.revision.sources.find(item => item.source === 'pdf');
  const sources = project.revision.sources.filter(item => item.pages.length > 0 || (item.source === 'text' && item.original));
  const needsPages = online && Boolean(pdf?.original?.available && pdf.pages.length === 0);
  useEffect(() => {
    if (!needsPages) return;
    setPreparing('busy');
    renderPages(id).then(next => { take(next); if (mounted.current) setPreparing(''); },
      () => { if (mounted.current) setPreparing('failed'); });
  }, [id, needsPages, take]);

  const chooseDock = (key: string) => {
    setDock(key);
    try { browserStorage().setItem(dockKey, key); } catch { /* only a convenience */ }
  };
  // On a wide screen these are always there, but may be scrolled out of sight. On a phone the notes open under the pattern.
  const show = (next: 'notes' | 'progress' | 'steps') => {
    // On a phone the notes open over the pattern, never as a second panel beside it.
    if (next === 'notes' && !wide) { setPanel('pattern'); setNotesOpen(true); return; }
    if (next !== 'steps') setOpened(next);
    setPanel(next);
    requestAnimationFrame(() => (next === 'notes' ? notesSection : next === 'steps' ? stepsSection : progressSection).current?.scrollIntoView({ block: next === 'notes' ? 'nearest' : 'start' }));
  };
  const hasText = sources.some(item => item.source === 'text');
  const textSource = sources.find(item => item.source === 'text' && item.original);
  // The approved written pattern of the pinned version (ADR-031), if it has one: read only from its approved bytes.
  const nativeFile = project.revision.native ?? null;
  const { index: nativeIndex, problem: nativeProblem } = useNativeIndex(id, nativeFile?.file, online);
  const chartFiles = project.revision.charts ?? [];
  const chartIndexes = useChartIndexes(id, chartFiles, online);
  const [chartFocus, setChartFocus] = useState<string | null>(null);
  const chartSaved = place.value?.chart || '';
  const chartReading = chartFocus !== null || Boolean(chartSaved && chartSaved.view === 'chart');
  const chartId = chartFocus ?? (chartSaved ? chartSaved.document : chartFiles[0]?.sha256);
  const chartFile = chartFiles.find(file => file.sha256 === chartId);
  const kept = place.value?.native || '';
  const reading = !chartReading && Boolean(nativeFile && kept && kept.view === 'native');
  const start = nativeIndex && reading ? startPlace(nativeIndex, kept) : null;
  const locate: Locate = anchor => placeOf(anchor, sources, textParts, nativeIndex, chartIndexes);
  const nameNative: NameNative = at => 'row' in at ? chartPlaceName(chartIndexes, at, t) : placeName(nativeIndex, at, t);
  const chartHidden = (value: ReadingPlace) => {
    if (!value.chart || !chartIndexes.has(value.chart.document)) return '' as const;
    const index = chartIndexes.get(value.chart.document);
    return index === undefined || (index && checkChart(index, value.chart, true)) ? { ...value.chart, view: 'source' as const } : '' as const;
  };
  const nativeHidden = (value: ReadingPlace) => value.native && (nativeIndex === undefined || (nativeIndex && check(nativeIndex, value.native, 'position')))
    ? { ...value.native, view: 'source' as const } : '' as const;
  const readChartAt = (next: ChartPlace) => {
    const value = sync.place.view().value, index = chartIndexes.get(next.document);
    if (value && index && checkChart(index, next, true)) {
      setChartFocus(next.document);
      sync.place.edit({ ...value, native: nativeHidden(value), chart: { ...next, view: 'chart' } });
    }
  };
  const openChart = (sha: string) => {
    setChartFocus(sha);
    const value = sync.place.view().value, index = chartIndexes.get(sha);
    if (!value || !index) return;
    if (value.chart && value.chart.document === sha) {
      const known = checkChart(index, value.chart, true);
      if (known) readChartAt(known); // stale content remains visible as stale until the person chooses a new start
    } else {
      const size = Array.from({ length: Math.max(index.doc.review.sizes.set.length, 1) }, (_, i) => i)
        .map(i => firstChartPlace(index, i)).find(Boolean);
      if (size) readChartAt(size);
    }
  };
  const closeChart = () => {
    setChartFocus(null);
    const value = sync.place.view().value;
    if (value) sync.place.edit({ ...value, chart: chartHidden(value), native: nativeHidden(value) });
  };
  /** Shows the written pattern or the pattern's pages. Only what is shown changes: the place in it stays as it was. */
  const showNative = (on: boolean) => {
    const value = sync.place.view().value;
    if (!value || !nativeFile) return;
    setChartFocus(null);
    const current = value.native || null;
    if (on) {
      const first = current ?? (nativeIndex ? startOf(nativeIndex, 0, 'native') : null);
      if (first) sync.place.edit({ ...value, chart: chartHidden(value), native: { ...first, view: 'native' } });
    } else if (current) {
      // A place that is not one in this document is not kept by showing the pages: it could never be read again.
      const known = nativeIndex && check(nativeIndex, current, 'position');
      sync.place.edit({ ...value, native: known ? { ...known, view: 'source' } : nativeIndex ? '' : { ...current, view: 'source' } });
    }
  };
  const readAt = (next: NativePlace) => {
    const value = sync.place.view().value;
    if (value) { setChartFocus(null); sync.place.edit({ ...value, chart: chartHidden(value), native: { ...next, view: 'native' } }); }
  };
  const nativeAt = (anchor: Anchor): NativePlace | null => {
    if (!anchor.native || typeof anchor.native !== 'object') return null;
    const { quote: _quote, ...at } = anchor.native;
    return { ...at, view: 'native' };
  };
  const kind = pdf ? 'pdf' : project.revision.sources.some(item => item.source === 'images') ? 'images' : 'text';
  const items = counters.counters?.items ?? [];
  const docked = items.find(item => item.key === dock) ?? items[0];
  // The counter that keys change. No other one: when it is removed, keys change nothing until another is chosen.
  const selected = items.find(item => item.key === dock) ?? null;
  const ended = isEnded(project.status);

  /** Moves the reading place to a step, or only chooses it when its place is not here. Never counts anything. */
  const goTo = (cue: Cue | null) => {
    const value = sync.place.view().value;
    if (!value) return;
    const here = cue && locate(cue) === 'here';
    if (cue && here && cue.chart) {
      const index = chartIndexes.get(cue.chart.document), at = index && checkChart(index, cue.chart);
      if (at) { readChartAt(at); const latest = sync.place.view().value; if (latest) sync.place.edit({ ...latest, cue: cue.id }); }
      return;
    }
    const written = cue && here ? nativeAt(cue) : null;
    if (written) { setChartFocus(null); sync.place.edit({ ...value, cue: cue!.id, chart: chartHidden(value), native: written }); return; }
    if (here) setChartFocus(null);
    sync.place.edit({ ...value, cue: cue?.id ?? '', ...(here ? { chart: chartHidden(value), native: nativeHidden(value), source: cue.source as 'pdf' | 'images' | 'text', page: cue.page, page_offset: cue.page_offset, zoom: cue.zoom, scroll_y: 0 } : {}) });
    if (here) setJump(count => count + 1);
  };
  const jumpTo = (mark: Bookmark) => {
    const value = sync.place.view().value;
    if (!value || locate(mark) !== 'here') return;
    if (mark.chart) { readChartAt(mark.chart); if (panel === 'steps') setPanel('pattern'); return; }
    const written = nativeAt(mark);
    if (written) {
      setChartFocus(null);
      sync.place.edit({ ...value, chart: chartHidden(value), native: written });
      if (panel === 'steps') setPanel('pattern');
      return;
    }
    setChartFocus(null);
    sync.place.edit({ ...value, chart: chartHidden(value), native: nativeHidden(value), source: mark.source as 'pdf' | 'images' | 'text', page: mark.page, page_offset: mark.page_offset, zoom: mark.zoom, scroll_y: 0 });
    setJump(count => count + 1);
    if (panel === 'steps') setPanel('pattern');
  };
  const chosenCue = records.cues.find(item => item.id === place.value?.cue) ?? null;
  const step = (direction: 1 | -1) => {
    const { cues } = sync.records.view(), index = cues.findIndex(item => item.id === sync.place.view().value?.cue);
    const next = index < 0 ? (direction > 0 ? cues[0] : cues.at(-1)) : cues[index + direction];
    if (next) goTo(next);
  };

  // Keys and remotes. Read on every key, so that they always act on what is on the screen now.
  // A count needs a counter on the screen: the dock or the Counters panel as they are shown now, never one that a
  // tab, a hidden dock, fullscreen or a phone on its side keeps out of sight.
  const countable = tools.counters;
  const counterInSight = () => [...(root.current?.querySelectorAll<HTMLElement>('.workbench-dock, .workbench-counters') ?? [])]
    .some(element => element.getClientRects().length > 0);
  // An added pattern on the screen (ST-160): the keys are about the project's own pattern and its counters, so they do
  // nothing there, not even in secret; only fullscreen. A step chosen in the steps list still goes back to the own pattern.
  const shown = Boolean(added);
  const keys = useRef({ keysOn, selected, ended, step, counters, focus, helpers: tools.helpers, steps: tools.steps, countable, shown });
  keys.current = { keysOn, selected, ended, step, counters, focus, helpers: tools.helpers, steps: tools.steps, countable, shown };
  useEffect(() => {
    const pressed = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return;   // a dialog or menu took it
      const now = keys.current;
      if (event.key === 'Escape' && now.focus && !dialogOpen() && !event.isComposing) { event.preventDefault(); leaveFocus(); return; }
      const action = keyAction(readPress(event), {
        enabled: now.keysOn && now.helpers, current: isCurrent(visit) && document.visibilityState === 'visible', covered: dialogOpen() || pageCovered(),
      });
      if (!action) return;
      // Fullscreen is for reading: Space and the arrows move the pattern there, and count nothing.
      if (now.focus && action.kind !== 'focus') return;
      if (now.shown && action.kind !== 'focus') return;
      if (action.kind === 'step' && !now.steps) return;
      if (action.kind === 'counter' && !(now.countable && counterInSight())) return;
      const counter = now.selected;
      if (action.kind === 'count' || action.kind === 'undo' || action.kind === 'redo') {
        // Nothing chosen, a counter out of sight, or a project that is over: the key does nothing, and nothing in secret.
        if (!counter || now.ended || !now.countable || !counterInSight()) return;
        event.preventDefault();
        if (action.kind === 'count') {
          if (action.delta < 0 && (now.counters.values[counter.key] ?? counter.value) <= 0) return;
          sync.counters.count(counter.key, action.delta);
        } else if (action.kind === 'undo' ? now.counters.canUndo[counter.key] : now.counters.canRedo[counter.key]) {
          sync.counters[action.kind](counter.key);
        }
        return;
      }
      event.preventDefault();
      if (action.kind === 'step') now.step(action.direction);
      else if (action.kind === 'counter') {
        const list = now.counters.counters?.items ?? [];
        const index = list.findIndex(item => item.key === counter?.key);
        const next = list[(index + action.direction + list.length) % list.length];
        if (next) chooseDock(next.key);
      } else if (action.kind === 'focus') { if (now.focus) leaveFocus(); else void enterFocus(); }
    };
    document.addEventListener('keydown', pressed);
    return () => document.removeEventListener('keydown', pressed);
  }, [sync, visit, leaveFocus]);

  // On a phone: the pattern, and a tab for each tool the person keeps. Notes open under the pattern instead.
  const tabs = ([['pattern', t('projectPattern')], ['steps', t('stepsTitle')], ['counters', t('projectCounters')], ['progress', t('projectProgress')], ['materials', t('materialsTitle')]] as [Panel, string][])
    .filter(([key]) => shows(key));
  const current = panel === 'notes' ? (wide ? 'notes' : 'pattern') : tabs.some(([key]) => key === panel) ? panel : 'pattern';
  const beside = (['steps', 'counters', 'progress', 'notes', 'materials'] as Panel[]).some(shows);
  const reader = !chartReading && !reading && sources.length > 0;
  const pagesShown = added ? addedPages : reader;   // where fullscreen's way in and out sits: in the pages' own bar
  const statusChoice = (
    <select className="workbench-status" value={project.status} aria-label={t('projectStatus')} disabled={!online} title={online ? undefined : t('needsConnection')}
      onChange={event => void changeStatus(event.target.value as ProjectStatus)}>
      {[...OPEN_STATUSES, ...ENDED_STATUSES].map(status => <option key={status} value={status}>{t(`project_${status}`)}</option>)}
    </select>
  );
  const exit = focus ? (
    <span className="focus-bar" role="region" aria-label={t(focus === 'full' ? 'focusFull' : 'focusViewport')} data-focus-kind={focus}>
      <button type="button" className="project-button" data-focus-exit onClick={leaveFocus} aria-label={t('focusLeave')} title={t('focusLeave')}>
        <Minimize2 size={16} /><span className="focus-exit-label">{t('focusLeave')}</span></button>
    </span>
  ) : null;
  // Reading actions over a full screen. The counters are here and nowhere else: asked for, never in the way by themselves.
  const readingMenu = focus && reader && !added ? (
    <details className="reading-menu" data-reading-more>
      <summary className="reading-button" aria-label={t('projectMore')}><MoreHorizontal size={18} /><span>{t('projectMore')}</span></summary>
      <div className="reading-menu-list">
        {items.length > 0 && (
          <button type="button" className="project-button" data-reading-counters aria-pressed={focusCounters}
            onClick={() => setFocusCounters(on => !on)}>{t('projectCounters')}</button>
        )}
        <KeepControls t={t} />
      </div>
    </details>
  ) : null;
  // Kept while fullscreen is open, so that the focus can come back to it. Beside the zoom when the pages show, where the way out is too.
  const enter = (
    <button type="button" className="project-icon-button workbench-fullscreen" data-focus-enter hidden={Boolean(focus)} onClick={() => void enterFocus()}
      aria-label={t('focusEnter')} title={t('focusEnter')}><Maximize2 size={20} /></button>
  );
  const sourceTools = chartFiles.length > 0 || Boolean(nativeFile);

  return (
    <div ref={root} className={`workbench workbench--${current}${focus ? ' workbench--focus' : ''}${beside ? '' : ' workbench--alone'}`} data-focus={focus || undefined}
      data-focus-counters={focus && focusCounters ? '' : undefined}>
      <header className="workbench-head">
        <button type="button" className="project-icon-button workbench-back" onClick={onBack} aria-label={t('projectBack')} title={t('projectBack')} data-project-back>
          <ArrowLeft size={20} /><span className="workbench-back-label" aria-hidden="true">{t('navProjectsShort')}</span>
        </button>
        <div className="workbench-title">
          <ProjectTitle project={project} name={name} setName={setName} t={t} onSave={save} />
          <div ref={links} className={`workbench-links ${more ? 'workbench-links--open' : ''}`} onClick={event => { if ((event.target as Element).closest('button')) setMore(false); }}>
            <button type="button" data-tools-open onClick={() => setCustomizing(true)}><SlidersHorizontal size={14} /> {t('toolsCustomize')}</button>
            {!wide && <label className="workbench-status-field"><span>{t('projectStatus')}</span>{statusChoice}</label>}
            {project.name !== project.revision.title && <span>{project.revision.title}</span>}
            <span>{fill(t('projectPinned'), { n: project.revision.number })}</span>
            {online && <button type="button" className="workbench-rename" onClick={() => setName(project.name)}><Pencil size={14} /> {t('projectRename')}</button>}
            {online && project.pattern_available !== false && <button type="button" onClick={() => onOpenPattern(project.recipe_id)}><FileText size={14} /> {t('projectOpenPattern')}</button>}
            {online && <button type="button" onClick={() => setExporting(true)}><Download size={14} /> {t('exportAction')}</button>}
            <OfflineControl projectId={id} onRemoved={onForgotten} />
            {online && <button type="button" onClick={() => void remove()}><Trash2 size={14} /> {t('deleteProjectSession')}</button>}
          </div>
        </div>
        {wide && statusChoice}
        <div className="workbench-state">
          <SaveState sync={sync} t={t} onShow={show} onGone={onGone} />
          {shows('progress') && <TimerChip sync={sync.records} projectId={id} name={project.name} ended={ended} onShow={() => show('progress')} />}
        </div>
        {((tools.notes && !wide) || !pagesShown) && <div className="workbench-reading" role="group" aria-label={t('projectPattern')}>
          {tools.notes && !wide && <button type="button" className="project-icon-button" data-notes-toggle aria-pressed={notesOpen && current === 'pattern'} onClick={() => { if (notesOpen && current === 'pattern') setNotesOpen(false); else show('notes'); }}
            aria-label={t('projectNotes')} title={t('projectNotes')}><StickyNote size={20} /></button>}
          {!pagesShown && enter}
        </div>}
        <button type="button" className="project-icon-button workbench-more" aria-expanded={more} onClick={() => setMore(!more)} aria-label={t('projectMore')} title={t('projectMore')}><MoreHorizontal size={20} /></button>
      </header>
      {customizing && <ToolsDialog tools={tools} onChange={chooseTools} onClose={() => setCustomizing(false)} t={t} />}

      <div className="workbench-messages">
        {message && <p className="project-error" role="alert">{message} <button type="button" onClick={() => setMessage('')} aria-label={t('close')}><X size={16} /></button></p>}
        {counters.refused.length > 0 && (
          <div className="project-question refused-counts" role="alert">
            <p>{t(counters.refused.every(change => change.refused === 'project_ended') ? 'projectEnded' : 'countRefused')}</p>
            <ul>{counters.refused.map(change => <li key={change.id}>{describeChange(t, change, counters.counters?.items ?? [])}</li>)}</ul>
            <div>
              <button type="button" className="project-button" onClick={sync.counters.retryRefused}>{t('refusedRetry')}</button>
              <button type="button" className="project-button" onClick={sync.counters.dropRefused}>{t('refusedDrop')}</button>
            </div>
          </div>
        )}
        <Decisions sync={sync.records} />
        {place.rejected && <p className="project-error" role="alert">{t('placeRefused')} <button type="button" onClick={sync.place.retry}>{t('saveRetryNow')}</button></p>}
        {place.state === 'conflict' && (
          <div className="project-question" role="alert">
            <p>{t('conflictPlace')} {place.theirs?.section}</p>
            <div>
              <button type="button" className="project-button" onClick={() => sync.place.resolve(place.value!)}>{t('conflictPlaceMine')}</button>
              <button type="button" className="project-button" onClick={() => { sync.place.resolve(place.theirs!); setJump(jump + 1); }}>{t('conflictPlaceTheirs')}</button>
            </div>
          </div>
        )}
        {project.earlier_progress && online && (
          <div className="project-question">
            <p>{t('projectEarlier')}</p>
            <div><button type="button" className="project-button" onClick={() => void act(() => adoptEarlierProgress(id))}>{t('projectEarlierUse')}</button></div>
          </div>
        )}
        {project.revision.symbols_missing && <p className="project-note">{t('symbolsMissing')}</p>}
        {project.pattern_available === false && <p className="project-note">{t('projectPatternGone')}</p>}
        {project.revision.latest_number > project.revision.number && <p className="project-note">{fill(t('projectPinnedOlder'), { n: project.revision.number })}</p>}
      </div>

      {exporting && <ExportDialog subject={{ project: id }} title={project.name} kind={kind} hasText={hasText} added={project.patterns?.length ?? 0} onClose={() => setExporting(false)} />}

      {tabs.length > 1 && <div className="workbench-tabs" role="group" aria-label={project.name}>
        {tabs.map(([key, label]) => <button type="button" key={key} data-panel={key} aria-pressed={current === key} onClick={() => { setPanel(key); side.current?.scrollTo(0, 0); }}>{label}</button>)}
      </div>}

      <div className="workbench-pattern">
        {exit && !added && !reader && <div className="pattern-bar focus-row">{exit}</div>}
        {(project.patterns?.length ?? 0) > 0 && <label className="workbench-pattern-choice">
          <span>{t('projectPattern')}</span>
          <select data-pattern-switch value={added?.id ?? ''} onChange={event => setShownLink(event.target.value || null)}>
            <option value="">{project.revision.title}</option>
            {project.patterns!.map(link => <option key={link.id} value={link.id}>{link.title}</option>)}
          </select>
        </label>}
        {added ? <AddedPattern key={added.id} projectId={id} link={added} online={online} t={t}
          onRemoved={() => { setShownLink(null); void freshProject(id).then(take, () => undefined); }}
          onPages={setAddedPages} immersive={Boolean(focus)} onImmersive={() => void enterFocus()} enter={enter} exit={exit} /> : <>
        {(tools.steps || tools.helpers || sourceTools) && <div className="crafting-bar">
          {tools.steps && <CurrentStep sync={sync.records} place={sync.place} locate={locate} name={nameNative} scale={stepScale} onScale={chooseScale} onGo={goTo}
            onShowAll={() => { if (focus) leaveFocus(); show('steps'); }} t={t} />}
          {(tools.helpers || sourceTools) && <div className="crafting-tools" role="group" aria-label={t('craftingTools')}>
            {chartFiles.map(file => <button type="button" key={file.sha256} className="project-button" data-project-chart={file.position}
              disabled={!place.value || chartIndexes.get(file.sha256) === undefined}
              aria-pressed={chartReading && chartId === file.sha256} onClick={() => openChart(file.sha256)}>{file.title || fill(t('chartNumbered'), { n: file.position + 1 })}</button>)}
            {chartReading && <button type="button" className="project-button" data-chart-close onClick={closeChart}>{t('readerShowPages')}</button>}
            {nativeFile && <button type="button" className="project-button" aria-pressed={reading} disabled={!reading && !kept && !nativeIndex} data-native-toggle={reading ? 'native' : 'source'} onClick={() => showNative(!reading)}>
              <BookOpenText size={16} /> {t(reading ? 'readerShowPages' : 'readerShow')}</button>}
            {tools.helpers && <>
              <button type="button" className="project-button" aria-pressed={keysOn} data-keys={keysOn ? 'on' : 'off'} onClick={() => chooseKeys(!keysOn)}>
                <Keyboard size={16} /> {keysOn ? (selected ? fill(t('keysCount'), { name: counterName(t, selected) }) : t('keysChooseCounter')) : t('keysOff')}
              </button>
              <button type="button" className="project-button" aria-pressed={lease.wanted} data-wake={wake} disabled={wake === 'unsupported'}
                title={wake === 'unsupported' ? t('wakeUnsupported') : undefined} onClick={() => void lease.want(!lease.wanted)}>
                <Sun size={16} /> {t(`wake_${wake}`)}
              </button>
            </>}
          </div>}
        </div>}
        {textSource && <TextParts key={textSource.original!.id} projectId={id} source={textSource} onParts={setTextParts} />}
        {chartReading ? (chartFile ? <ChartReader key={chartFile.sha256} project={id} file={chartFile} index={chartIndexes.get(chartFile.sha256)}
          saved={chartSaved && chartSaved.document === chartFile.sha256 ? chartSaved : ''} onPlace={readChartAt} t={t} />
          : <p role="alert" data-chart-unavailable>{t('projectChartUnavailable')}</p>) : reading ? (
          nativeIndex === undefined ? <p className="pattern-none" role="status">{t('readerLoading')}</p>
            : !nativeIndex ? <div className="pattern-none" role="alert" data-native-problem={nativeProblem || 'missing'}>
              <p>{t(`readerProblem_${nativeProblem || 'missing'}`)}</p>
              <button type="button" className="project-button" onClick={() => showNative(false)}>{t('readerShowPages')}</button>
            </div>
            : start?.stale ? <div className="project-question" role="alert" data-native-stale>
              <p>{t('readerPlaceStale')}</p>
              <div><button type="button" className="project-button" onClick={() => start.place && readAt(start.place)}>{t('readerFromStart')}</button></div>
            </div>
            : start?.place && <NativeReader index={nativeIndex} place={start.place} onPlace={readAt} native={nativeFile} project={id} pages={pdf?.pages} t={t} />
        ) : sources.length > 0
          ? <PatternPages projectId={id} sources={sources} place={sync.place} jump={jump} t={t} actions={<>{enter}{readingMenu}{exit}</>}
            immersive={Boolean(focus)} onImmersive={() => void enterFocus()}
            mark={tools.steps && chosenCue?.source && locate(chosenCue) === 'here' ? { source: chosenCue.source, page: chosenCue.page } : null} />
          : <div className="pattern-none">
            {preparing === 'busy' ? <p role="status">{t('projectPreparing')}</p>
              : <p role="alert">{t(preparing === 'failed' ? 'projectPagesFailed' : pdf ? 'projectFileMissing' : 'projectNoFiles')}</p>}
            {preparing === 'failed' && pdf?.original && <a href={assetUrl(id, pdf.original.id)} target="_blank" rel="noreferrer">{t('projectOpenOriginal')}</a>}
          </div>}
        </>}
        {notesOpen && !wide && (
          <section className="reading-notes" aria-label={t('projectNotes')} data-reading-notes>
            <div className="reading-notes-head">
              <h2>{t('projectNotes')}</h2>
              <button type="button" className="project-icon-button" onClick={() => setNotesOpen(false)} aria-label={t('close')}><X size={18} /></button>
            </div>
            <NotesPanel sync={sync.notes} t={t} />
          </section>
        )}
        {docked && (tools.counters || focusCounters) && (dockHidden
          ? !notesOpen && <button type="button" className="dock-show" data-dock-show onClick={() => hideDock(false)}><Plus size={18} /> {t('dockShow')}</button>
          : <div className="workbench-dock">
            <select value={docked.key} onChange={event => chooseDock(event.target.value)} aria-label={t('counterPick')}>
              {items.map(item => <option key={item.key} value={item.key}>{counterName(t, item)}</option>)}
            </select>
            <CounterControl counter={docked} sync={sync.counters} view={counters} ended={ended} t={t}
              extra={<button type="button" className="project-button dock-hide" data-dock-hide onClick={() => hideDock(true)} aria-label={t('dockHide')} title={t('dockHide')}>
                <EyeOff size={16} /><span className="dock-hide-label">{t('dockHideShort')}</span></button>} />
          </div>)}
      </div>

      <aside ref={side} className="workbench-side">
        <label className="project-field workbench-section">
          <span>{t('projectSection')}</span>
          <input value={place.value?.section ?? ''} maxLength={120} placeholder={t('projectSectionPlaceholder')} onBlur={sync.place.retry}
            onChange={event => sync.place.edit({ ...place.value!, section: event.target.value })} />
        </label>
        {shows('steps') && <section ref={stepsSection} className="workbench-steps" aria-label={t('stepsTitle')}>
          <h2>{t('stepsTitle')}</h2>
          <StepsPanel sync={sync.records} place={sync.place} sources={sources} native={nativeIndex} charts={chartIndexes} locate={locate} name={nameNative} onGo={goTo} onJump={jumpTo} t={t} />
        </section>}
        {shows('counters') && <section className="workbench-counters" aria-label={t('projectCounters')}>
          <h2>{t('projectCounters')}</h2>
          <CounterPanel projectId={id} sync={sync.counters} view={counters} ended={ended} t={t} />
        </section>}
        {shows('progress') && <section ref={progressSection} className="workbench-progress" aria-label={t('projectProgress')}>
          <h2>{t('projectProgress')}</h2>
          <ProgressPanel projectId={id} name={project.name} sync={sync} ended={ended}><Photos projectId={id} sync={sync.records} /></ProgressPanel>
        </section>}
        {shows('notes') && <section ref={notesSection} className="workbench-notes" aria-label={t('projectNotes')}>
          <h2>{t('projectNotes')}</h2>
          <NotesPanel sync={sync.notes} t={t} />
        </section>}
        {shows('materials') && <section className="workbench-materials" aria-label={t('materialsTitle')}>
          <h2>{t('materialsTitle')}</h2>
          <MaterialsPanel projectId={id} stamp={`${project.version}`} />
        </section>}
      </aside>
    </div>
  );
}

/** Loads one project. The caller gives it a key per project, so nothing of another project can appear here. */
export default function ProjectWorkbench({ projectId, onBack, onOpenPattern }: {
  projectId: string; onBack: () => void; onOpenPattern: (id: string) => void;
}) {
  const { t, user, visit } = useApp();
  const sync = projectSync(user.id, projectId);
  const { online } = useStatus();
  const [project, setProject] = useState<Project | null>(null);
  const [problem, setProblem] = useState('');
  const [attempt, setAttempt] = useState(0);
  const again = useCallback(() => { setProject(null); setAttempt(value => value + 1); }, []);
  // After its copy is removed offline, the project can no longer be shown.
  const forgotten = useCallback(() => { if (!online) onBack(); else again(); }, [online, onBack, again]);
  const opened = project !== null;

  useEffect(() => {
    if (opened) return undefined;
    let current = true;
    setProblem('');
    // Waiting work is read first, so the first thing shown already contains it.
    const reading = Promise.all([sync.counters.ready, sync.notes.ready, sync.place.ready, sync.records.ready]);
    Promise.all([openProject(projectId), reading]).then(([{ project: next, local }]: [OpenedProject, unknown]) => {
      if (local) {
        sync.counters.restore(next.counters);
        sync.notes.restore(readNotes(next.notes));
        sync.place.restore(readPlace(next.position));
        sync.records.restore(next.records);
      } else {
        sync.counters.accept(next.counters);
        sync.notes.accept(readNotes(next.notes));
        sync.place.accept(readPlace(next.position));
        sync.records.accept(next.records);
      }
      if (current) setProject(next);
    }, (error: unknown) => {
      if (!current) return;
      const { status, code } = error instanceof ApiError ? error : { status: 0, code: '' };
      setProblem(status === 404 ? 'projectNotFound' : code === 'not_kept' ? 'projectNotKept' : status === 401 || isOver(error) ? 'sessionEnded' : 'projectLoadFailed');
    });
    return () => { current = false; };
  }, [projectId, sync, attempt, opened, online, visit]);

  if (project) return <Workbench initial={project} sync={sync} onBack={onBack} onOpenPattern={onOpenPattern} onGone={again} onForgotten={forgotten} />;
  return (
    <div className="projects-page">
      {problem ? <div className="projects-empty" role="alert">
        <p>{t(problem)}</p>
        {problem === 'projectNotFound' && <Leftover projectId={projectId} onRemoved={onBack} />}
        {problem === 'projectLoadFailed' && <button type="button" className="project-button" onClick={() => setAttempt(attempt + 1)}>{t('saveRetryNow')}</button>}
        <button type="button" className="project-button" onClick={onBack}>{t('projectBack')}</button>
      </div> : <p role="status">{t('projectPreparing')}</p>}
    </div>
  );
}

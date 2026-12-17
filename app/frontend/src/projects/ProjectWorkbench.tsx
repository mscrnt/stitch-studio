import { useCallback, useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from 'react';
import { ArrowLeft, Check, CloudOff, Download, FileText, HardDrive, Loader, Minus, MoreHorizontal, Pencil, Plus, Redo2, Trash2, Undo2, X } from 'lucide-react';
import { Leftover, OfflineControl, useStatus } from '../offline/Offline.tsx';
import { useDialog, useQuestions } from '../components/dialog.tsx';
import { removeKept } from '../offline/keep.ts';
import { isCurrent } from '../offline/visit.ts';
import { useApp } from './app.ts';
import {
  ApiError, addCounter, adoptEarlierProgress, assetUrl, deleteProject, discardWork, followServer, freshProject, isOver, isUnreachable, newId, openProject, projectSync,
  readNotes, readPlace, removeCounter, renderPages, sendWaiting, updateProject, type OpenedProject, type ProjectSync,
} from './api.ts';
import PatternPages from './PatternPages.tsx';
import Photos from './Photos.tsx';
import ProgressPanel, { Decisions, TimerChip } from './Progress.tsx';
import ExportDialog from '../library/ExportDialog.tsx';
import MaterialsPanel, { endingText } from '../stash/MaterialsPanel.tsx';
import { saveStatus, type CounterSync, type CounterView, type SaveStatus } from './sync.ts';
import { counterName, describeChange, fill, isStandard, type Translate } from './text.ts';
import { ENDED_STATUSES, OPEN_STATUSES, isEnded, type Counter, type Project, type ProjectStatus } from './types.ts';
import './projects.css';

type Panel = 'pattern' | 'counters' | 'progress' | 'notes' | 'materials';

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
    <div className={`save-state ${trouble ? 'save-state--problem' : ''}`} role="status" data-save={status.kind}>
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

function CounterControl({ counter, sync, view, ended, t, onRemove }: {
  counter: Counter; sync: CounterSync; view: CounterView; ended: boolean; t: Translate; onRemove?: () => void;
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
  const [jump, setJump] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [name, setName] = useState<string | null>(null);   // while it is being changed
  const [more, setMore] = useState(false);   // on a phone these are behind a button
  const links = useRef<HTMLDivElement>(null);
  useDialog(links, { open: more, modal: false, onClose: () => setMore(false) });
  const dockKey = `stitch_project_v1:${user.id}:${project.id}:dock`;
  const [dock, setDock] = useState(() => { try { return localStorage.getItem(dockKey) ?? 'round'; } catch { return 'round'; } });
  const counters = useSyncExternalStore(sync.counters.subscribe, sync.counters.view);
  const place = useSyncExternalStore(sync.place.subscribe, sync.place.view);
  const mounted = useRef(true);
  const side = useRef<HTMLElement>(null);
  const notesSection = useRef<HTMLElement>(null);
  const progressSection = useRef<HTMLElement>(null);
  const { id } = project;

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
    try { localStorage.setItem(dockKey, key); } catch { /* only a convenience */ }
  };
  // On a wide screen these are always there, but may be scrolled out of sight.
  const show = (next: 'notes' | 'progress') => {
    setPanel(next);
    requestAnimationFrame(() => (next === 'notes' ? notesSection : progressSection).current?.scrollIntoView({ block: next === 'notes' ? 'nearest' : 'start' }));
  };
  const hasText = sources.some(item => item.source === 'text');
  const kind = pdf ? 'pdf' : project.revision.sources.some(item => item.source === 'images') ? 'images' : 'text';
  const items = counters.counters?.items ?? [];
  const docked = items.find(item => item.key === dock) ?? items[0];
  const ended = isEnded(project.status);
  const tabs: [Panel, string][] = [['pattern', t('projectPattern')], ['counters', t('projectCounters')], ['progress', t('projectProgress')], ['notes', t('projectNotes')], ['materials', t('materialsTitle')]];

  return (
    <div className={`workbench workbench--${panel}`}>
      <header className="workbench-head">
        <button type="button" className="project-icon-button" onClick={onBack} aria-label={t('projectBack')} title={t('projectBack')}><ArrowLeft size={20} /></button>
        <div className="workbench-title">
          <ProjectTitle project={project} name={name} setName={setName} t={t} onSave={save} />
          <div ref={links} className={`workbench-links ${more ? 'workbench-links--open' : ''}`} onClick={event => { if ((event.target as Element).closest('button')) setMore(false); }}>
            {project.name !== project.revision.title && <span>{project.revision.title}</span>}
            <span>{fill(t('projectPinned'), { n: project.revision.number })}</span>
            {online && <button type="button" className="workbench-rename" onClick={() => setName(project.name)}><Pencil size={14} /> {t('projectRename')}</button>}
            {online && project.pattern_available !== false && <button type="button" onClick={() => onOpenPattern(project.recipe_id)}><FileText size={14} /> {t('projectOpenPattern')}</button>}
            {online && <button type="button" onClick={() => setExporting(true)}><Download size={14} /> {t('exportAction')}</button>}
            <OfflineControl projectId={id} onRemoved={onForgotten} />
            {online && <button type="button" onClick={() => void remove()}><Trash2 size={14} /> {t('deleteProjectSession')}</button>}
          </div>
        </div>
        <select className="workbench-status" value={project.status} aria-label={t('projectStatus')} disabled={!online} title={online ? undefined : t('needsConnection')}
          onChange={event => void changeStatus(event.target.value as ProjectStatus)}>
          {[...OPEN_STATUSES, ...ENDED_STATUSES].map(status => <option key={status} value={status}>{t(`project_${status}`)}</option>)}
        </select>
        <button type="button" className="project-icon-button workbench-more" aria-expanded={more} onClick={() => setMore(!more)} aria-label={t('projectMore')} title={t('projectMore')}><MoreHorizontal size={20} /></button>
        <div className="workbench-state">
          <SaveState sync={sync} t={t} onShow={show} onGone={onGone} />
          <TimerChip sync={sync.records} projectId={id} name={project.name} ended={ended} onShow={() => show('progress')} />
        </div>
      </header>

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

      {exporting && <ExportDialog subject={{ project: id }} title={project.name} kind={kind} hasText={hasText} onClose={() => setExporting(false)} />}

      <div className="workbench-tabs" role="group" aria-label={project.name}>
        {tabs.map(([key, label]) => <button type="button" key={key} aria-pressed={panel === key} onClick={() => { setPanel(key); side.current?.scrollTo(0, 0); }}>{label}</button>)}
      </div>

      <div className="workbench-pattern">
        {sources.length > 0
          ? <PatternPages projectId={id} sources={sources} place={sync.place} jump={jump} t={t} />
          : <div className="pattern-none">
            {preparing === 'busy' ? <p role="status">{t('projectPreparing')}</p>
              : <p role="alert">{t(preparing === 'failed' ? 'projectPagesFailed' : pdf ? 'projectFileMissing' : 'projectNoFiles')}</p>}
            {preparing === 'failed' && pdf?.original && <a href={assetUrl(id, pdf.original.id)} target="_blank" rel="noreferrer">{t('projectOpenOriginal')}</a>}
          </div>}
        {docked && (
          <div className="workbench-dock">
            <select value={docked.key} onChange={event => chooseDock(event.target.value)} aria-label={t('counterPick')}>
              {items.map(item => <option key={item.key} value={item.key}>{counterName(t, item)}</option>)}
            </select>
            <CounterControl counter={docked} sync={sync.counters} view={counters} ended={ended} t={t} />
          </div>
        )}
      </div>

      <aside ref={side} className="workbench-side">
        <label className="project-field workbench-section">
          <span>{t('projectSection')}</span>
          <input value={place.value?.section ?? ''} maxLength={120} placeholder={t('projectSectionPlaceholder')} onBlur={sync.place.retry}
            onChange={event => sync.place.edit({ ...place.value!, section: event.target.value })} />
        </label>
        <section className="workbench-counters" aria-label={t('projectCounters')}>
          <h2>{t('projectCounters')}</h2>
          <CounterPanel projectId={id} sync={sync.counters} view={counters} ended={ended} t={t} />
        </section>
        <section ref={progressSection} className="workbench-progress" aria-label={t('projectProgress')}>
          <h2>{t('projectProgress')}</h2>
          <ProgressPanel projectId={id} name={project.name} sync={sync} ended={ended}><Photos projectId={id} sync={sync.records} /></ProgressPanel>
        </section>
        <section ref={notesSection} className="workbench-notes" aria-label={t('projectNotes')}>
          <h2>{t('projectNotes')}</h2>
          <NotesPanel sync={sync.notes} t={t} />
        </section>
        <section className="workbench-materials" aria-label={t('materialsTitle')}>
          <h2>{t('materialsTitle')}</h2>
          <MaterialsPanel projectId={id} stamp={`${project.version}`} />
        </section>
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

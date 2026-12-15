import { useCallback, useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from 'react';
import { ArrowLeft, Check, CloudOff, FileText, Loader, Minus, Pencil, Plus, Redo2, Undo2, X } from 'lucide-react';
import { useApp } from './app.ts';
import {
  ApiError, addCounter, adoptEarlierProgress, assetUrl, loadProject, newId, projectSync, readNotes, readPlace,
  removeCounter, renderPages, sendWaiting, updateProject, type ProjectSync,
} from './api.ts';
import PatternPages from './PatternPages.tsx';
import { saveStatus, type CounterSync, type CounterView, type SaveProblem } from './sync.ts';
import { counterName, fill, isStandard, type Translate } from './text.ts';
import { ENDED_STATUSES, OPEN_STATUSES, isEnded, type Counter, type Project, type ProjectStatus } from './types.ts';
import './projects.css';

type Panel = 'pattern' | 'counters' | 'notes';

const PROBLEM_TEXT: Record<SaveProblem, string> = {
  retrying: 'saveRetrying', signed_out: 'saveSignedOut', not_found: 'saveNotFound',
};

function SaveState({ sync, t, onShowNotes }: { sync: ProjectSync; t: Translate; onShowNotes: () => void }) {
  const counters = useSyncExternalStore(sync.counters.subscribe, sync.counters.view);
  const notes = useSyncExternalStore(sync.notes.subscribe, sync.notes.view);
  const place = useSyncExternalStore(sync.place.subscribe, sync.place.view);
  const status = saveStatus(counters, notes, place);
  const trouble = status.kind === 'attention' || status.kind === 'problem';
  return (
    <div className={`save-state ${trouble ? 'save-state--problem' : ''}`} role="status">
      {trouble ? <CloudOff size={16} /> : status.kind === 'saving' ? <Loader size={16} /> : <Check size={16} />}
      <span>{t(status.kind === 'attention' ? 'saveAttention' : status.kind === 'problem' ? PROBLEM_TEXT[status.problem]
        : status.kind === 'saving' ? 'saveBusy' : 'saveDone')}</span>
      {status.kind === 'attention' && status.about === 'notes' && <button type="button" onClick={onShowNotes}>{t('projectNotes')}</button>}
      {status.kind === 'problem' && status.problem === 'retrying' && <button type="button" onClick={sendWaiting}>{t('saveRetryNow')}</button>}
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
  const [label, setLabel] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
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
  const remove = (counter: Counter) => {
    if (window.confirm(fill(t('counterRemoveConfirm'), { name: counterName(t, counter) }))) void change(() => removeCounter(projectId, counter.key));
  };

  return (
    <div className="counter-panel">
      {ended && <p className="project-note">{t('projectEnded')}</p>}
      <div className="counter-grid">
        {view.counters?.items.map(counter => (
          <CounterControl key={counter.key} counter={counter} sync={sync} view={view} ended={ended} t={t}
            onRemove={isStandard(counter.key) ? undefined : () => remove(counter)} />
        ))}
      </div>
      {failed && <p className="project-error" role="alert">{t('projectActionFailed')}</p>}
      {label === null
        ? <button type="button" className="project-button" onClick={() => setLabel('')}><Plus size={16} /> {t('toolCounterNew')}</button>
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

function ProjectTitle({ project, t, onSave }: { project: Project; t: Translate; onSave: (change: { name: string }) => Promise<boolean> }) {
  const [name, setName] = useState<string | null>(null);
  if (name === null) return (
    <h1>{project.name} <button type="button" className="project-icon-button" onClick={() => setName(project.name)} aria-label={t('projectRename')}><Pencil size={16} /></button></h1>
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

function Workbench({ initial, sync, onBack, onOpenPattern }: {
  initial: Project; sync: ProjectSync; onBack: () => void; onOpenPattern: (id: string) => void;
}) {
  const { t, user } = useApp();
  const [project, setProject] = useState(initial);
  const [panel, setPanel] = useState<Panel>('pattern');
  const [message, setMessage] = useState('');
  const [preparing, setPreparing] = useState<'' | 'busy' | 'failed'>('');
  const [jump, setJump] = useState(0);
  const dockKey = `stitch_project_v1:${user.id}:${project.id}:dock`;
  const [dock, setDock] = useState(() => { try { return localStorage.getItem(dockKey) ?? 'round'; } catch { return 'round'; } });
  const counters = useSyncExternalStore(sync.counters.subscribe, sync.counters.view);
  const place = useSyncExternalStore(sync.place.subscribe, sync.place.view);
  const mounted = useRef(true);
  const side = useRef<HTMLElement>(null);
  const notesSection = useRef<HTMLElement>(null);
  const { id } = project;

  // An answer that was overtaken by a newer one must not bring old details back.
  const take = useCallback((next: Project) => {
    sync.counters.accept(next.counters);
    sync.notes.accept(readNotes(next.notes));
    sync.place.accept(readPlace(next.position));
    if (mounted.current) setProject(current => (next.version >= current.version ? next : current));
  }, [sync]);

  useEffect(() => {
    mounted.current = true;
    const look = () => {
      if (document.visibilityState === 'hidden') { sendWaiting(); return; }
      loadProject(id).then(take, () => { /* the next save reports a lost connection */ });
    };
    document.addEventListener('visibilitychange', look);
    window.addEventListener('pagehide', sendWaiting);
    return () => {
      mounted.current = false;
      document.removeEventListener('visibilitychange', look);
      window.removeEventListener('pagehide', sendWaiting);
      sendWaiting();   // do not wait for the typing pause when leaving
    };
  }, [id, take]);

  const act = async (action: () => Promise<Project>): Promise<boolean> => {
    setMessage('');
    try {
      take(await action());
      return true;
    } catch (error) {
      const stale = error instanceof ApiError && error.code === 'stale';
      if (stale) await loadProject(id).then(take, () => undefined);
      if (mounted.current) setMessage(t(stale ? 'projectChanged' : 'projectActionFailed'));
      return false;
    }
  };
  const save = (change: { name?: string; status?: ProjectStatus }) => act(() => updateProject(id, { version: project.version, ...change }));

  const pdf = project.revision.sources.find(item => item.source === 'pdf');
  const sources = project.revision.sources.filter(item => item.pages.length > 0);
  const needsPages = Boolean(pdf?.original?.available && pdf.pages.length === 0);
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
  // On a wide screen the notes are always there, but may be scrolled out of sight.
  const showNotes = () => {
    setPanel('notes');
    requestAnimationFrame(() => notesSection.current?.scrollIntoView({ block: 'nearest' }));
  };
  const items = counters.counters?.items ?? [];
  const docked = items.find(item => item.key === dock) ?? items[0];
  const ended = isEnded(project.status);
  const tabs: [Panel, string][] = [['pattern', t('projectPattern')], ['counters', t('projectCounters')], ['notes', t('projectNotes')]];

  return (
    <div className={`workbench workbench--${panel}`}>
      <header className="workbench-head">
        <button type="button" className="project-icon-button" onClick={onBack} aria-label={t('projectBack')} title={t('projectBack')}><ArrowLeft size={20} /></button>
        <div className="workbench-title">
          <ProjectTitle project={project} t={t} onSave={save} />
          <p>
            {project.name !== project.revision.title && <span>{project.revision.title}</span>}
            <span>{fill(t('projectPinned'), { n: project.revision.number })}</span>
            <button type="button" onClick={() => onOpenPattern(project.recipe_id)}><FileText size={14} /> {t('projectOpenPattern')}</button>
          </p>
        </div>
        <select className="workbench-status" value={project.status} aria-label={t('projectStatus')}
          onChange={event => void save({ status: event.target.value as ProjectStatus })}>
          {[...OPEN_STATUSES, ...ENDED_STATUSES].map(status => <option key={status} value={status}>{t(`project_${status}`)}</option>)}
        </select>
        <SaveState sync={sync} t={t} onShowNotes={showNotes} />
      </header>

      <div className="workbench-messages">
        {message && <p className="project-error" role="alert">{message} <button type="button" onClick={() => setMessage('')} aria-label={t('close')}><X size={16} /></button></p>}
        {counters.rejected && <p className="project-error" role="alert">{t(counters.rejected === 'project_ended' ? 'projectEnded' : 'countRefused')} <button type="button" onClick={sync.counters.dismiss} aria-label={t('close')}><X size={16} /></button></p>}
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
        {project.earlier_progress && (
          <div className="project-question">
            <p>{t('projectEarlier')}</p>
            <div><button type="button" className="project-button" onClick={() => void act(() => adoptEarlierProgress(id))}>{t('projectEarlierUse')}</button></div>
          </div>
        )}
        {project.revision.latest_number > project.revision.number && <p className="project-note">{fill(t('projectPinnedOlder'), { n: project.revision.number })}</p>}
      </div>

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
        <section ref={notesSection} className="workbench-notes" aria-label={t('projectNotes')}>
          <h2>{t('projectNotes')}</h2>
          <NotesPanel sync={sync.notes} t={t} />
        </section>
      </aside>
    </div>
  );
}

/** Loads one project. The caller gives it a key per project, so nothing of another project can appear here. */
export default function ProjectWorkbench({ projectId, onBack, onOpenPattern }: {
  projectId: string; onBack: () => void; onOpenPattern: (id: string) => void;
}) {
  const { t, user } = useApp();
  const sync = projectSync(user.id, projectId);
  const [project, setProject] = useState<Project | null>(null);
  const [problem, setProblem] = useState('');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let current = true;
    setProblem('');
    loadProject(projectId).then(next => {
      sync.counters.accept(next.counters);
      sync.notes.accept(readNotes(next.notes));
      sync.place.accept(readPlace(next.position));
      if (current) setProject(next);
    }, (error: unknown) => {
      if (current) setProblem(error instanceof ApiError && error.status === 404 ? 'projectNotFound' : 'projectLoadFailed');
    });
    return () => { current = false; };
  }, [projectId, sync, attempt]);

  if (project) return <Workbench initial={project} sync={sync} onBack={onBack} onOpenPattern={onOpenPattern} />;
  return (
    <div className="projects-page">
      {problem ? <div className="projects-empty" role="alert">
        <p>{t(problem)}</p>
        {problem === 'projectLoadFailed' && <button type="button" className="project-button" onClick={() => setAttempt(attempt + 1)}>{t('saveRetryNow')}</button>}
        <button type="button" className="project-button" onClick={onBack}>{t('projectBack')}</button>
      </div> : <p role="status">{t('projectPreparing')}</p>}
    </div>
  );
}

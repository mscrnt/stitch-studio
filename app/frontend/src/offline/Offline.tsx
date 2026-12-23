/** What the person sees of offline use: notices, the "Keep offline" control and the decisions about unsent work. */
import { useCallback, useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from 'react';
import { CloudOff, Download, HardDriveDownload, LogOut, RefreshCw, TriangleAlert, WifiOff, X } from 'lucide-react';
import { Dialog as Box } from '../components/dialog.tsx';
import { useApp } from '../projects/app.ts';
import { deliver, discardWork, sendWaiting, unsentWork, type UnsentReport } from '../projects/api.ts';
import { describeRecord } from '../projects/Progress.tsx';
import { decisionsOf, type Fields } from '../projects/records.ts';
import { fill, formatTime, type Translate } from '../projects/text.ts';
import type { ProjectSummary } from '../projects/types.ts';
import { askSignIn } from './Ended.tsx';
import { cancelKeep, keepOffline, obstacle, removeKept, useKeepState, type KeepState } from './keep.ts';
import { Signal, checkConnection, currentUser, removeUnreadable, status, type Status } from './session.ts';
import { shell, updateApp } from './shell.ts';
import { deviceStore, type Unsent } from './store.ts';
import type { Run } from '../projects/timer.ts';
import '../projects/projects.css';
import './offline.css';

export const useStatus = (): Status => useSyncExternalStore(status.subscribe, status.get);

function Dialog({ title, onClose, children, footer }: { title: string; onClose: () => void; children: ReactNode; footer: ReactNode }) {
  const { t } = useApp();
  return (
    <Box className="project-dialog" label={title} onClose={onClose}>
      {close => <>
        <header>
          <h2>{title}</h2>
          <button type="button" className="project-icon-button" onClick={close} aria-label={t('close')}><X size={20} /></button>
        </header>
        <div className="project-dialog-body">{children}</div>
        <footer>{footer}</footer>
      </>}
    </Box>
  );
}

// ── Notices above every page ───────────────────────────────────────────────

const STORAGE_TEXT = {
  full: 'storageFull', blocked: 'storageBlocked', failed: 'storageBlocked', outdated: 'storageOutdated', signed_out: 'storageBlocked',
} as const;

/**
 * `onReload`: called first, so that this window comes back to its own place and not to that of another window.
 * `connectionOnly`: for the pattern page, which fills the window. Whatever can wait is said on the next page, and unlike
 * the work on a project, what is being typed there is only on that page.
 */
export function NoticeBar({ onReload, connectionOnly = false }: { onReload: () => void; connectionOnly?: boolean }) {
  const { t } = useApp();
  const { online, ended, ...device } = useStatus();
  const app = useSyncExternalStore(shell.subscribe, shell.get);
  const { storage, unreadable, update } = connectionOnly ? { storage: null, unreadable: [], update: 'none' as const } : { ...device, update: app.update };
  const [later, setLater] = useState('');
  const [details, setDetails] = useState(false);
  const bar = useRef<HTMLDivElement>(null);
  const shown = !online || ended || storage || unreadable.length > 0 || (update !== 'none' && later !== update);

  useEffect(() => {
    // The workbench fills the window, so it has to know how much of it is taken.
    const root = document.documentElement;
    const measure = () => root.style.setProperty('--notice-height', `${bar.current?.offsetHeight ?? 0}px`);
    const observer = new ResizeObserver(measure);
    if (bar.current) observer.observe(bar.current);
    measure();
    return () => { observer.disconnect(); root.style.removeProperty('--notice-height'); };
  }, [shown]);

  if (!shown) return null;
  return (
    <div ref={bar} className={`notice-bar ${connectionOnly ? 'notice-bar--window' : ''}`} role="status">
      {!online && <p><WifiOff size={16} /> <span>{t('offlineBar')}</span></p>}
      {ended && <p><CloudOff size={16} /> <span>{t(connectionOnly ? 'sessionEndedHere' : 'sessionEnded')}</span> <button type="button" onClick={() => askSignIn()}>{t('signInAgain')}</button></p>}
      {storage && <p><TriangleAlert size={16} /> <span>{t(STORAGE_TEXT[storage])}</span>
        {storage !== 'outdated' && <button type="button" onClick={() => { sendWaiting(); void checkConnection(); }}>{t('saveRetryNow')}</button>}
        {storage === 'outdated' && <button type="button" onClick={() => { onReload(); window.location.reload(); }}>{t('reload')}</button>}</p>}
      {update !== 'none' && later !== update && (
        <p><RefreshCw size={16} /> <span>{t(update === 'waiting' ? 'updateReady' : 'updateElsewhere')}</span>
          <button type="button" onClick={() => { onReload(); updateApp(); }}>{t(update === 'waiting' ? 'updateNow' : 'reload')}</button>
          <button type="button" onClick={() => setLater(update)}>{t('updateLater')}</button></p>
      )}
      {unreadable.length > 0 && <p><TriangleAlert size={16} /> <span>{t('legacyUnreadable')}</span>
        <button type="button" onClick={() => setDetails(true)}>{t('legacyShow')}</button></p>}
      {details && unreadable.length > 0 && (
        <Dialog title={t('legacyTitle')} onClose={() => setDetails(false)} footer={<>
          <button type="button" className="project-button" onClick={() => setDetails(false)}>{t('close')}</button>
          <button type="button" className="project-button" onClick={() => { removeUnreadable(); setDetails(false); }}>{t('legacyRemove')}</button>
        </>}>
          <p>{t('legacyExplain')}</p>
          {unreadable.map(item => <pre key={item.key} className="offline-raw">{item.text}</pre>)}
        </Dialog>
      )}
    </div>
  );
}

/** Signing out is in the settings, and has to be possible without a connection too. */
export function NeedsConnection({ onProjects, canSignOut }: { onProjects: () => void; canSignOut: boolean }) {
  const { t, logout } = useApp();
  return (
    <div className="projects-page">
      <div className="projects-empty needs-connection">
        <WifiOff size={32} />
        <h1>{t('needsConnection')}</h1>
        <p>{t('needsConnectionText')}</p>
        <button type="button" className="project-button project-button--main" onClick={onProjects}>{t('tabProjects')}</button>
        {canSignOut && <button type="button" className="project-button" onClick={logout}><LogOut size={16} />{t('logout')}</button>}
      </div>
    </div>
  );
}

// ── Unsent work: nothing is given up without being asked ───────────────────

function UnsentDialog({ title, only, intro, discardLabel, onDone, onCancel }: {
  title: string; only?: string; intro?: string; discardLabel: string; onCancel: () => void;
  /** `discard` is true only after the person chose it here. Answers false when unsent work has turned up since. */
  onDone: (discard: boolean) => Promise<boolean>;
}) {
  const { t, user } = useApp();
  const { online, ended } = useStatus();
  const [work, setWork] = useState<UnsentReport | null>(null);
  const [busy, setBusy] = useState<'' | 'checking' | 'sending' | 'leaving'>('');
  const [problem, setProblem] = useState<'' | 'unsentFailed' | 'removeFailed'>('');

  const check = useCallback(async () => { setWork(await unsentWork(user.id, only)); }, [user.id, only]);
  useEffect(() => { void check(); }, [check]);
  const leave = async (discard: boolean) => {
    setBusy('leaving');
    setProblem('');
    try {
      if (await onDone(discard)) return;
      setWork(null);   // something has been added since: look again, and ask
      await check();
    } catch { setProblem('removeFailed'); }
    setBusy('');
  };
  // Known to be nothing to decide: go ahead.
  const ready = work !== null && !work.unknown && !work.items.length && !intro && !problem;
  const going = useRef(false);
  useEffect(() => {
    if (!ready) going.current = false;
    else if (!going.current) { going.current = true; void leave(false); }
  }, [ready]);
  if (!work || ready) return null;
  const { items, unknown } = work;
  const undecided = unknown || items.length > 0;

  const look = async () => { setBusy('checking'); await check(); setBusy(''); };
  const send = async () => {
    setBusy('sending');
    setProblem('');
    const left = await deliver(user.id, only);
    setWork(left);
    if (left.unknown || left.items.length) { setProblem(left.unknown ? '' : 'unsentFailed'); setBusy(''); } else { await leave(false); }
  };
  return (
    <Dialog title={title} onClose={() => { if (busy !== 'leaving') onCancel(); }} footer={<>
      <button type="button" className="project-button" disabled={busy === 'leaving'} onClick={onCancel}>{t('cancel')}</button>
      <button type="button" className="project-button" disabled={busy !== ''} onClick={() => void leave(undecided)}>{undecided ? discardLabel : title}</button>
      {unknown && <button type="button" className="project-button project-button--main" disabled={busy !== ''} onClick={() => void look()}>{t('saveRetryNow')}</button>}
      {!unknown && items.length > 0 && <button type="button" className="project-button project-button--main" disabled={busy !== '' || !online || ended} onClick={() => void send()}>
        {t(busy === 'sending' ? 'unsentSending' : 'unsentSend')}</button>}
    </>}>
      {intro && <p>{intro}</p>}
      {unknown && <p className="project-error" role="alert">{t('unsentUnknown')}</p>}
      {items.length > 0 && <>
        <p>{t('unsentText')}</p>
        <ul className="unsent-list">
          {items.map(item => <li key={item.project}>{item.name || t('projectUnnamed')}: {[item.count > 0 && fill(t('unsentCount'), { n: item.count }), item.timer && t(`unsentTimer_${item.timer}`)].filter(Boolean).join('. ')}</li>)}
        </ul>
        {(!online || ended) && <p className="project-note">{t(ended ? 'sessionEnded' : 'unsentOffline')}</p>}
      </>}
      {problem && <p className="project-error" role="alert">{t(problem)}</p>}
    </Dialog>
  );
}

export function SignOutDialog({ onDone, onCancel }: { onDone: (discard: boolean) => Promise<boolean>; onCancel: () => void }) {
  const { t } = useApp();
  const { online } = useStatus();
  return <UnsentDialog title={t('logout')} intro={online ? undefined : t('signOutOffline')} discardLabel={t('signOutDiscard')} onDone={onDone} onCancel={onCancel} />;
}

// ── Keeping one project ────────────────────────────────────────────────────

export const megabytes = (bytes: number) => Math.max(0.1, bytes / 1_000_000).toFixed(1);

function keepLabel(t: Translate, { state, done, total }: KeepState): string {
  if (state === 'downloading') return total ? fill(t('keepDownloading'), { done, total }) : t('keepStarting');
  if (state === 'ready') return t('keepReady');
  return t(state === 'failed' || state === 'interrupted' || state === 'incomplete' || state === 'partial' ? 'keepNotReady' : 'keepOffline');
}

export function OfflineControl({ projectId, onRemoved }: { projectId: string; onRemoved: () => void }) {
  const { t } = useApp();
  const { online } = useStatus();
  const keep = useKeepState(projectId);
  const [open, setOpen] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [persisted, setPersisted] = useState<boolean | null>(null);
  const blocked = obstacle();
  const { state, reason } = keep;
  const wanted = state === 'none' || state === 'failed' || state === 'interrupted' || state === 'incomplete' || state === 'partial';

  useEffect(() => {
    if (open && state === 'ready') navigator.storage?.persisted?.().then(setPersisted, () => setPersisted(false));
  }, [open, state]);

  if (state === 'unknown') return null;
  const remove = async () => {
    await removeKept(projectId);   // a failure stays in the dialog
    setRemoving(false);
    setOpen(false);
    onRemoved();
  };
  return <>
    <button type="button" className="offline-control" data-keep={state} onClick={() => setOpen(true)}>
      {state === 'ready' ? <HardDriveDownload size={14} /> : <Download size={14} />} {keepLabel(t, keep)}
    </button>
    {open && !removing && (
      <Dialog title={t('keepOffline')} onClose={() => setOpen(false)} footer={<>
        {state === 'downloading' && <button type="button" className="project-button" onClick={() => cancelKeep(projectId)}>{t('keepCancel')}</button>}
        {state !== 'none' && state !== 'downloading' && <button type="button" className="project-button" onClick={() => setRemoving(true)}>{t('keepRemove')}</button>}
        {wanted && <button type="button" className="project-button project-button--main" disabled={blocked !== null || !online} onClick={() => void keepOffline(projectId)}>
          {t(state === 'none' ? 'keepOffline' : 'keepAgain')}</button>}
        {!wanted && <button type="button" className="project-button project-button--main" onClick={() => setOpen(false)}>{t('close')}</button>}
      </>}>
        {blocked ? <p className="project-note">{t(blocked === 'insecure' ? 'keepInsecure' : 'keepUnsupported')}</p> : <>
          <p role="status"><strong>{state === 'none' ? t('keepExplain') : keepLabel(t, keep)}</strong>
            {state === 'ready' && ` (${megabytes(keep.bytes)} MB)`}</p>
          {state === 'downloading' && <progress max={keep.total || 1} value={keep.done} />}
          {state === 'failed' && reason && <p className="project-error" role="alert">{t(`keepFail_${reason}`)}</p>}
          {state === 'interrupted' && <p className="project-error" role="alert">{t('keepInterrupted')}</p>}
          {state === 'incomplete' && <p className="project-error" role="alert">{t('keepIncomplete')}</p>}
          {state === 'partial' && <p className="project-note" role="status" data-keep-partial>{t('keepPartial')}</p>}
          {state === 'ready' && persisted === false && <p className="project-note">{t('keepNotPersistent')}</p>}
          {wanted && !online && <p className="project-note">{t('needsConnection')}</p>}
          <p className="project-hint">{t('keepPrivacy')}</p>
        </>}
      </Dialog>
    )}
    {removing && <RemoveDialog projectId={projectId} onDone={remove} onCancel={() => setRemoving(false)} />}
  </>;
}

function RemoveDialog({ projectId, onDone, onCancel }: { projectId: string; onDone: () => Promise<void>; onCancel: () => void }) {
  const { t, user } = useApp();
  return <UnsentDialog title={t('keepRemove')} only={projectId} discardLabel={t('removeDiscard')} onCancel={onCancel}
    onDone={async discard => {
      // Only the copy goes. Unsent work that was not given up here stays and is sent later.
      if (discard) await discardWork(user.id, projectId);
      await onDone();
      return true;
    }} />;
}

// ── Timers, seen from outside their project ────────────────────────────────

const runs = new Signal<{ list: (Run & { project: string })[] }>({ list: [] });
let reading: Promise<void> | null = null;
const readRuns = (): void => {
  reading ??= Promise.resolve().then(async () => {
    reading = null;
    const user = currentUser();
    runs.set({ list: user ? await deviceStore.runs(user).catch(() => []) : [] });
  });
};

/** What the timer of this project does in this browser. */
export function useRunState(project: string): Run['state'] | undefined {
  useEffect(() => {
    readRuns();
    return deviceStore.watch(message => { if (message.topic === 'records' || message.topic === 'session') readRuns(); });
  }, []);
  return useSyncExternalStore(runs.subscribe, runs.get).list.find(run => run.project === project)?.state;
}

export function KeptBadge({ projectId }: { projectId: string }) {
  const { t } = useApp();
  const keep = useKeepState(projectId);
  if (keep.state === 'none' || keep.state === 'unknown') return null;
  return <span className="kept-badge" data-keep={keep.state}><HardDriveDownload size={14} /> {keepLabel(t, keep)}</span>;
}

// ── Work for a project that the server no longer has ───────────────────────

/** Shows what was never sent, so that it can be copied, and removes it only on request. */
export function Leftover({ projectId, onRemoved }: { projectId: string; onRemoved: () => void }) {
  const { t, user, language } = useApp();
  const [work, setWork] = useState<Unsent | null>();
  const [stored, setStored] = useState(false);
  const [problem, setProblem] = useState<'' | 'unsentUnknown' | 'removeFailed'>('');
  useEffect(() => {
    let current = true;
    void Promise.all([deviceStore.unsent(user.id), deviceStore.kept(user.id, projectId)]).then(([unsent, kept]) => {
      if (!current) return;
      setWork(unsent.find(item => item.project === projectId) ?? null);
      setStored(Boolean(kept));
    }, () => { if (current) setProblem('unsentUnknown'); });
    return () => { current = false; };
  }, [user.id, projectId]);
  if (!work && !stored) return problem ? <p className="project-error" role="alert">{t(problem)}</p> : null;
  const notes = work?.drafts.find(draft => draft.name === 'notes')?.value as string | undefined;
  const place = work?.drafts.find(draft => draft.name === 'place')?.value as { section?: string } | undefined;
  return (
    <div className="project-question leftover">
      <p>{t(work ? 'goneText' : 'goneStored')}</p>
      {work && work.changes.length > 0 && <p>{fill(t('goneClicks'), { n: work.changes.length })}</p>}
      {work && work.records.length > 0 && <ul>{decisionsOf(work.records.map((row, index, all) => ({ ...row, theirs: undefined, refused: all.findIndex(other => other.record === row.record) === index ? 'gone' : undefined })))
        .map(({ record, kind, mine }) => <li key={record}>{describeRecord(kind, mine as Fields, t, language)}</li>)}</ul>}
      {work?.run && <p>{t('timerTitle')}: {formatTime(work.run.started, language)} – {formatTime(work.run.seen, language)}</p>}
      {place?.section && <p>{t('projectSection')}: {place.section}</p>}
      {notes && <><p>{t('projectNotes')}:</p><pre>{notes}</pre></>}
      <div><button type="button" className="project-button" onClick={() => void (async () => {
        try {
          await discardWork(user.id, projectId);
          await removeKept(projectId);
          onRemoved();
        } catch { setProblem('removeFailed'); }
      })()}>{t('goneRemove')}</button></div>
      {problem && <p className="project-error" role="alert">{t(problem)}</p>}
    </div>
  );
}

/** Projects that exist on this device but not in the server's list. */
export function LeftBehind({ projects, onOpen }: { projects: ProjectSummary[]; onOpen: (id: string) => void }) {
  const { t, user } = useApp();
  const [found, setFound] = useState<{ id: string; name: string }[]>([]);
  useEffect(() => {
    let current = true;
    void Promise.all([deviceStore.unsent(user.id), deviceStore.allKept(user.id)]).then(([unsent, kept]) => {
      const names = new Map([...unsent.map(item => [item.project, item.name] as const), ...kept.map(item => [item.project, item.detail?.name ?? ''] as const)]);
      projects.forEach(project => names.delete(project.id));
      if (current) setFound([...names].map(([id, name]) => ({ id, name })));
    }, () => undefined);
    return () => { current = false; };
  }, [user.id, projects]);
  if (!found.length) return null;
  return (
    <div className="project-question left-behind" role="alert">
      <p>{t('leftBehind')}</p>
      <div>{found.map(item => <button type="button" key={item.id} className="project-button" onClick={() => onOpen(item.id)}>{item.name || t('projectUnnamed')}</button>)}</div>
    </div>
  );
}

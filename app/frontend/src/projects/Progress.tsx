/** What somebody keeps about their own project: working time, parts and reminders. All of it also works without a connection. */
import { useEffect, useState, useSyncExternalStore, type FormEvent, type ReactNode } from 'react';
import { ArrowDown, ArrowUp, Bell, Check, History, Pause, Pencil, Play, Plus, Square, Timer, Trash2, Undo2, X } from 'lucide-react';
import { useDirty, useQuestions } from '../components/dialog.tsx';
import { useStatus } from '../offline/Offline.tsx';
import { deviceStore } from '../offline/store.ts';
import { Field, FormDialog } from '../stash/parts.tsx';
import { clock, loadWork, projectSync, workHistory, type PastWork, type ProjectSync } from './api.ts';
import { useApp } from './app.ts';
import type { Decision, Fields, RecordSync, RecordView, Waiting } from './records.ts';
import { duration, fill, formatTime, fromField, localField, stopwatch, type Translate } from './text.ts';
import { canContinue, canUseSeen, iso, timeOf, type Run } from './timer.ts';
import type { Part, RecordKind, Reminder, Work } from './types.ts';
import './records.css';

const useRecords = (sync: RecordSync): RecordView => useSyncExternalStore(sync.subscribe, sync.view);

/** Draws again every second while something runs, and every half minute for what can become due. */
export function useSeconds(running: boolean): void {
  const [, again] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => again(value => value + 1), running ? 1_000 : 30_000);
    return () => clearInterval(timer);
  }, [running]);
}

const NotSent = ({ item, t }: { item: { waiting?: boolean }; t: Translate }) => (item.waiting ? <small className="record-waiting">{t('recordWaiting')}</small> : null);

// ── The timer ──────────────────────────────────────────────────────────────

/** Start, Pause and Stop, and the one question that belongs to them: only one project at a time, unless the person says so on another device. */
function useTimer(sync: RecordSync, projectId: string, name: string) {
  const { t, user } = useApp();
  const { ask } = useQuestions();
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const act = async (work: () => Promise<boolean | null>) => {
    if (busy) return;
    setBusy(true);
    setFailed(false);
    try { setFailed(await work() === false); } finally { setBusy(false); }
  };
  const start = () => act(async () => {
    const others = (await deviceStore.runs(user.id).catch(() => [])).filter(run => run.project !== projectId && run.state === 'running');
    for (const { project, label } of others) {
      if (!await ask({ text: fill(t('timerElsewhere'), { name: label }), confirm: t('timerElsewherePause') })) return null;
      const { records } = projectSync(user.id, project);
      await records.ready;
      if (!await records.pause()) return false;
    }
    return sync.begin(name);
  });
  return { busy, failed, start, pause: () => act(() => sync.pause()), stop: () => act(() => sync.stop()), settle: (choice: Parameters<RecordSync['settle']>[0]) => act(() => sync.settle(choice)) };
}

/** In the head of the project, so that a running timer is in sight on every page of it. */
export function TimerChip({ sync, projectId, name, ended, onShow }: { sync: RecordSync; projectId: string; name: string; ended: boolean; onShow: () => void }) {
  const { t } = useApp();
  const { run } = useRecords(sync);
  const { ended: signedOut } = useStatus();
  const timer = useTimer(sync, projectId, name);
  const running = run?.state === 'running';
  useSeconds(running);
  if (!run && ended) return null;
  if (run?.state === 'review') return <button type="button" className="timer-chip timer-chip--ask" data-timer="review" onClick={onShow}><Timer size={16} /> {t('timerReview')}</button>;
  return (
    <span className={`timer-chip ${running ? 'timer-chip--running' : ''}`} data-timer={run?.state ?? 'none'}>
      <button type="button" onClick={onShow} aria-label={t('timerTitle')} title={t('timerTitle')}><Timer size={16} /> {running ? <span role="timer">{stopwatch(sync.elapsed())}</span> : run && <span className="timer-word">{t('timerPaused')}</span>}</button>
      {running
        ? <button type="button" disabled={timer.busy} onClick={() => void timer.pause()} aria-label={t('timerPause')} title={t('timerPause')}><Pause size={16} /></button>
        : <button type="button" disabled={timer.busy || signedOut} onClick={() => void timer.start()} aria-label={t(run ? 'timerResume' : 'timerStart')} title={t(run ? 'timerResume' : 'timerStart')}><Play size={16} /></button>}
      {timer.failed && <span role="alert" className="timer-chip-failed">{t('timerNotStored')}</span>}
    </span>
  );
}

function Review({ run, onSettle, busy }: { run: Run; onSettle: (choice: Parameters<RecordSync['settle']>[0]) => Promise<void>; busy: boolean }) {
  const { t, language } = useApp();
  const { ask } = useQuestions();
  const [typing, setTyping] = useState(false);
  const now = clock(), all = timeOf(now, run);
  return (
    <div className="project-question timer-review" role="alert">
      <p>{fill(t(`timerAsk_${run.reason ?? 'closed'}`), { seen: formatTime(run.seen, language) })}</p>
      <p>{fill(t('timerStarted'), { start: formatTime(run.started, language) })}</p>
      <div>
        {canContinue(run, now) && <button type="button" className="project-button" disabled={busy} onClick={() => void onSettle('all')}>{fill(t('timerAll'), { time: duration((all - run.started) / 1_000, t) })}</button>}
        {canUseSeen(run) && <button type="button" className="project-button" disabled={busy} onClick={() => void onSettle('seen')}>
          {fill(t('timerSeen'), { seen: formatTime(run.seen, language), time: duration((run.seen - run.started) / 1_000, t) })}</button>}
        <button type="button" className="project-button" disabled={busy} onClick={() => setTyping(true)}>{t('timerTyped')}</button>
        <button type="button" className="project-button" disabled={busy} onClick={() => void ask({ text: t('timerNothingConfirm'), confirm: t('timerNothing'), danger: true }).then(yes => { if (yes) void onSettle('nothing'); })}>{t('timerNothing')}</button>
      </div>
      {typing && <WorkForm title={t('timerTyped')} start={iso(run.started)} end={iso(Math.max(run.seen, run.started))} onClose={() => setTyping(false)}
        onSave={({ started_at, ended_at, note }) => { setTyping(false); void onSettle({ started_at, ended_at, note }); }} />}
    </div>
  );
}

function TimerPanel({ sync, projectId, name, ended }: { sync: RecordSync; projectId: string; name: string; ended: boolean }) {
  const { t } = useApp();
  const { run, records, waitingSeconds } = useRecords(sync);
  const { ended: signedOut } = useStatus();
  const timer = useTimer(sync, projectId, name);
  const running = run?.state === 'running';
  useSeconds(running);
  return (
    <section className="record-section timer-panel" aria-label={t('timerTitle')} data-timer={run?.state ?? 'none'}>
      <h3><Timer size={18} /> {t('timerTitle')}</h3>
      {run?.state === 'review' ? <Review run={run} onSettle={timer.settle} busy={timer.busy} /> : (
        <div className="timer-controls">
          <output className="timer-clock" role="timer">{running ? stopwatch(sync.elapsed()) : run ? t('timerPaused') : '0:00'}</output>
          {running
            ? <button type="button" className="project-button" disabled={timer.busy} onClick={() => void timer.pause()}><Pause size={16} /> {t('timerPause')}</button>
            : (!ended || run) && <button type="button" className="project-button project-button--main" disabled={timer.busy || signedOut} onClick={() => void timer.start()}><Play size={16} /> {t(run ? 'timerResume' : 'timerStart')}</button>}
          {run && <button type="button" className="project-button" disabled={timer.busy} onClick={() => void timer.stop()}><Square size={14} /> {t('timerStop')}</button>}
        </div>
      )}
      {timer.failed && <p className="project-error" role="alert">{t('timerNotStored')}</p>}
      {running && <p className="project-hint">{t('timerLocal')}</p>}
      {run?.state === 'paused' && run.reason === 'signed_out' && <p className="project-note">{t('timerPaused_signed_out')}</p>}
      <p className="timer-total">{t('timerTotal')} <strong>{duration(records?.worked_seconds ?? 0, t)}</strong></p>
      {waitingSeconds > 0 && <p className="project-hint" data-waiting-time>{fill(t('timerWaiting'), { time: duration(waitingSeconds, t) })}</p>}
      {(records?.overlap_seconds ?? 0) > 0 && <p className="project-hint">{fill(t('timerOverlap'), { time: duration(records!.overlap_seconds, t) })}</p>}
    </section>
  );
}

// ── Stretches of work ──────────────────────────────────────────────────────

interface Times { started_at: string; ended_at: string; note: string }
const DAY = 86_400_000;

/** What is wrong with these times, in the words of the server's refusals. */
function wrong(start: string, end: string): string {
  if (!start || !end) return 'missing';
  const length = Date.parse(end) - Date.parse(start);
  return length <= 0 ? 'work_backwards' : length > DAY ? 'work_too_long' : Date.parse(end) > timeOf(clock()) + 10 * 60_000 ? 'work_in_future' : '';
}

function WorkForm({ title, start, end, note: before = '', onSave, onClose }: {
  title: string; start: string; end: string; note?: string; onSave: (times: Times) => void; onClose: () => void;
}) {
  const { t } = useApp();
  const [from, setFrom] = useState(localField(start));
  const [until, setUntil] = useState(localField(end));
  const [note, setNote] = useState(before);
  const dirty = useDirty([from, until, note]);
  const times = { started_at: fromField(from, start), ended_at: fromField(until, end), note: note.trim() };
  const problem = wrong(times.started_at, times.ended_at);
  return (
    <FormDialog title={title} action={t('save')} t={t} local dirty={dirty} disabled={problem !== ''} onClose={onClose} onSubmit={() => onSave(times)}>
      <Field label={t('workStart')}><input type="datetime-local" required value={from} onChange={event => setFrom(event.target.value)} /></Field>
      <Field label={t('workEnd')}><input type="datetime-local" required value={until} onChange={event => setUntil(event.target.value)} /></Field>
      <p role="status" className={problem && problem !== 'missing' ? 'project-error' : 'project-hint'}>
        {problem === 'missing' ? t('workNeedsTimes') : problem ? t(`workError_${problem}`) : duration((Date.parse(times.ended_at) - Date.parse(times.started_at)) / 1_000, t)}</p>
      <Field label={t('workNote')}><input value={note} maxLength={500} onChange={event => setNote(event.target.value)} /></Field>
    </FormDialog>
  );
}

function WorkRow({ item, sync, projectId }: { item: Waiting<Work>; sync: RecordSync; projectId: string }) {
  const { t, language } = useApp();
  const { online } = useStatus();
  const [editing, setEditing] = useState(false);
  const [past, setPast] = useState<PastWork[] | 'failed' | null>(null);
  const span = (of: Times) => `${formatTime(of.started_at, language)} – ${formatTime(of.ended_at, language, of.started_at)}`;
  const showPast = () => { if (past) setPast(null); else workHistory(projectId, item.id).then(setPast, () => setPast('failed')); };
  return (
    <li className={item.removed ? 'work-row work-row--removed' : 'work-row'} data-work={item.id}>
      <span className="work-copy">
        <span>{span(item)} <strong>{duration((Date.parse(item.ended_at) - Date.parse(item.started_at)) / 1_000, t)}</strong></span>
        {item.note && <span>{item.note}</span>}
        <small>{[item.removed && t('workRemoved'), item.source === 'typed' && t('workTyped')].filter(Boolean).join(' · ')} <NotSent item={item} t={t} /></small>
      </span>
      <span className="record-buttons">
        {item.removed
          ? <button type="button" className="project-icon-button" onClick={() => sync.change('work', item, { removed: false })} aria-label={t('workRestore')} title={t('workRestore')}><Undo2 size={18} /></button>
          : <>
            <button type="button" className="project-icon-button" onClick={() => setEditing(true)} aria-label={t('workEdit')} title={t('workEdit')}><Pencil size={18} /></button>
            <button type="button" className="project-icon-button" onClick={() => sync.change('work', item, { removed: true })} aria-label={t('workRemove')} title={t('workRemove')}><Trash2 size={18} /></button>
          </>}
        {online && item.version > 1 && <button type="button" className="project-icon-button" aria-expanded={past !== null} onClick={showPast} aria-label={t('workHistory')} title={t('workHistory')}><History size={18} /></button>}
      </span>
      {past === 'failed' && <p className="project-error" role="alert">{t('projectActionFailed')}</p>}
      {Array.isArray(past) && <ol className="work-past">{past.slice(1).map(one => <li key={one.saved_at}>{span(one)}{one.removed && ` (${t('workRemoved')})`}{one.note && ` ${one.note}`}</li>)}</ol>}
      {editing && <WorkForm title={t('workEdit')} start={item.started_at} end={item.ended_at} note={item.note} onClose={() => setEditing(false)}
        onSave={times => { setEditing(false); sync.change('work', item, { ...times }); }} />}
    </li>
  );
}

function WorkList({ sync, projectId }: { sync: RecordSync; projectId: string }) {
  const { t } = useApp();
  const { online } = useStatus();
  const { work, records } = useRecords(sync);
  const [adding, setAdding] = useState(false);
  const [older, setOlder] = useState<Work[]>([]);
  const [problem, setProblem] = useState(false);
  const known = new Set(work.map(item => item.id));
  const rows = [...work, ...older.filter(item => !known.has(item.id))];
  const more = (records?.work_count ?? 0) > (records?.work.length ?? 0) + older.length;
  const load = () => {
    setProblem(false);
    loadWork(projectId, (records?.work.length ?? 0) + older.length).then(next => setOlder(before => [...before, ...next.work]), () => setProblem(true));
  };
  const now = timeOf(clock());
  return (
    <details className="record-section work-list">
      <summary>{t('workTitle')} ({Math.max(records?.work_count ?? 0, rows.length)})</summary>
      <button type="button" className="project-button" onClick={() => setAdding(true)}><Plus size={16} /> {t('workAdd')}</button>
      <ul>{rows.map(item => <WorkRow key={item.id} item={item} sync={sync} projectId={projectId} />)}</ul>
      {more && <button type="button" className="project-button" disabled={!online} title={online ? undefined : t('needsConnection')} onClick={load}>{t('workOlder')}</button>}
      {problem && <p className="project-error" role="alert">{t('projectActionFailed')}</p>}
      {adding && <WorkForm title={t('workAdd')} start={iso(now - 3_600_000)} end={iso(now)} onClose={() => setAdding(false)}
        onSave={times => { setAdding(false); sync.add('work', { ...times, source: 'typed' }); }} />}
    </details>
  );
}

// ── Parts ──────────────────────────────────────────────────────────────────

function NameForm({ label, before = '', action, onSave, onClose }: { label: string; before?: string; action: string; onSave: (name: string) => void; onClose: () => void }) {
  const { t } = useApp();
  const [name, setName] = useState(before);
  const submit = (event: FormEvent) => { event.preventDefault(); if (name.trim()) { onSave(name.trim()); setName(''); } };
  return (
    <form className="record-name" onSubmit={submit}>
      <input autoFocus value={name} maxLength={120} aria-label={label} placeholder={label} onChange={event => setName(event.target.value)}
        onKeyDown={event => { if (event.key === 'Escape') { event.stopPropagation(); onClose(); } }} />
      <button type="submit" className="project-button project-button--main" disabled={!name.trim()}>{action}</button>
      <button type="button" className="project-button" onClick={onClose}>{t('close')}</button>
    </form>
  );
}

/** A position between two others, so moving one part changes only that part. */
const between = (one?: Part, other?: Part) => (one && other ? (one.position + other.position) / 2 : one ? one.position + 1 : other ? other.position - 1 : 1);

function Parts({ sync }: { sync: RecordSync }) {
  const { t } = useApp();
  const { ask } = useQuestions();
  const { parts } = useRecords(sync);
  const [adding, setAdding] = useState(false);
  const [renaming, setRenaming] = useState('');
  /** The button that a form took the place of. It gets the focus again. */
  const [back, setBack] = useState('');
  const done = parts.filter(part => part.done).length;
  const move = (index: number, by: -1 | 1) => {
    const to = index + by;
    sync.change('part', parts[index]!, { position: by < 0 ? between(parts[to - 1], parts[to]) : between(parts[to], parts[to + 1]) });
  };
  const remove = async (part: Part) => {
    if (await ask({ text: fill(t('partRemoveConfirm'), { name: part.name }), confirm: t('remove'), danger: true })) sync.change('part', part, { removed: true });
  };
  return (
    <section className="record-section" aria-label={t('partsTitle')}>
      <h3><Check size={18} /> {t('partsTitle')}</h3>
      {parts.length > 0
        ? <div className="parts-count"><progress max={parts.length} value={done} aria-label={t('partsTitle')} /><span>{fill(t('partsCount'), { done, total: parts.length })}</span></div>
        : <p className="project-hint">{t('partsNone')}</p>}
      <ul className="part-list">
        {parts.map((part, index) => (
          <li key={part.id} data-part={part.name}>
            {renaming === part.id
              ? <NameForm label={t('partName')} before={part.name} action={t('save')} onClose={() => setRenaming('')} onSave={name => { setRenaming(''); sync.change('part', part, { name }); }} />
              : <>
                <label className="project-check"><input type="checkbox" checked={part.done} onChange={event => sync.change('part', part, { done: event.target.checked })} />
                  <span>{part.name} <NotSent item={part} t={t} /></span></label>
                <span className="record-buttons">
                  <button type="button" className="project-icon-button" disabled={index === 0} onClick={() => move(index, -1)} aria-label={fill(t('partUp'), { name: part.name })}><ArrowUp size={16} /></button>
                  <button type="button" className="project-icon-button" disabled={index === parts.length - 1} onClick={() => move(index, 1)} aria-label={fill(t('partDown'), { name: part.name })}><ArrowDown size={16} /></button>
                  <button type="button" className="project-icon-button" autoFocus={back === part.id} onClick={() => { setRenaming(part.id); setBack(part.id); }} aria-label={fill(t('partRename'), { name: part.name })}><Pencil size={16} /></button>
                  <button type="button" className="project-icon-button" onClick={() => void remove(part)} aria-label={fill(t('partRemove'), { name: part.name })}><X size={16} /></button>
                </span>
              </>}
          </li>
        ))}
      </ul>
      {adding
        ? <NameForm label={t('partName')} action={t('navAdd')} onClose={() => { setAdding(false); setBack('new'); }} onSave={name => sync.add('part', { name, position: between(parts.at(-1)) })} />
        : <button type="button" className="project-button" autoFocus={back === 'new'} onClick={() => setAdding(true)}><Plus size={16} /> {t('partAdd')}</button>}
    </section>
  );
}

// ── Reminders ──────────────────────────────────────────────────────────────

function ReminderForm({ reminder, onSave, onClose }: { reminder?: Reminder; onSave: (set: Fields) => void; onClose: () => void }) {
  const { t } = useApp();
  const before = reminder?.due_at ?? '';
  const [note, setNote] = useState(reminder?.note ?? '');
  const [due, setDue] = useState(before && localField(before));
  const dirty = useDirty([note, due]);
  return (
    <FormDialog title={t(reminder ? 'reminderEdit' : 'reminderAdd')} action={t('save')} t={t} local dirty={dirty} disabled={!note.trim() || !fromField(due, before)} onClose={onClose}
      onSubmit={() => onSave({ note: note.trim(), due_at: fromField(due, before) })}>
      <Field label={t('reminderNote')}><input value={note} maxLength={500} onChange={event => setNote(event.target.value)} /></Field>
      <Field label={t('reminderDue')}><input type="datetime-local" required value={due} onChange={event => setDue(event.target.value)} /></Field>
      <p className="project-hint">{t('remindersInApp')}</p>
    </FormDialog>
  );
}

export function ReminderRow({ item, onSet, children }: { item: Waiting<Reminder>; onSet: (set: Fields) => void; children?: ReactNode }) {
  const { t, language } = useApp();
  const due = Date.parse(item.due_at) <= timeOf(clock());
  return (
    <li className={`reminder-row ${due && item.state === 'open' ? 'reminder-row--due' : ''}`} data-reminder={item.note}>
      <span className="work-copy">
        <span><Bell size={14} /> <strong>{formatTime(item.due_at, language)}</strong>{due && item.state === 'open' && ` · ${t('reminderIsDue')}`}</span>
        <span>{item.note}</span>
        {children}
        <NotSent item={item} t={t} />
      </span>
      <span className="record-buttons">
        {item.state === 'open' ? <>
          <button type="button" className="project-button" onClick={() => onSet({ state: 'done' })}>{t('reminderDone')}</button>
          <button type="button" className="project-button" onClick={() => onSet({ state: 'dismissed' })}>{t('reminderDismiss')}</button>
        </> : <button type="button" className="project-button" onClick={() => onSet({ state: 'open' })}>{t('reminderReopen')}</button>}
      </span>
    </li>
  );
}

function Reminders({ sync }: { sync: RecordSync }) {
  const { t } = useApp();
  const { ask } = useQuestions();
  const { reminders } = useRecords(sync);
  const [editing, setEditing] = useState<Reminder | 'new' | null>(null);
  useSeconds(false);
  const open = reminders.filter(item => item.state === 'open'), past = reminders.filter(item => item.state !== 'open').reverse();
  const row = (item: Waiting<Reminder>) => (
    <ReminderRow key={item.id} item={item} onSet={set => sync.change('reminder', item, set)}>
      <span className="reminder-links">
        {item.state !== 'open' && <small>{t(`reminder_${item.state}`)}</small>}
        <button type="button" onClick={() => setEditing(item)}>{t('edit')}</button>
        <button type="button" onClick={() => void ask({ text: fill(t('reminderRemoveConfirm'), { note: item.note }), confirm: t('remove'), danger: true })
          .then(yes => { if (yes) sync.change('reminder', item, { removed: true }); })}>{t('remove')}</button>
      </span>
    </ReminderRow>
  );
  return (
    <section className="record-section" aria-label={t('remindersTitle')}>
      <h3><Bell size={18} /> {t('remindersTitle')}</h3>
      {open.length === 0 && <p className="project-hint">{t('remindersInApp')}</p>}
      <ul>{open.map(row)}</ul>
      <button type="button" className="project-button" onClick={() => setEditing('new')}><Plus size={16} /> {t('reminderAdd')}</button>
      {past.length > 0 && <details><summary>{t('remindersPast')} ({past.length})</summary><ul>{past.map(row)}</ul></details>}
      {editing && <ReminderForm reminder={editing === 'new' ? undefined : editing} onClose={() => setEditing(null)} onSave={set => {
        setEditing(null);
        if (editing === 'new') sync.add('reminder', set); else sync.change('reminder', editing, set);
      }} />}
    </section>
  );
}

// ── Questions about changes ────────────────────────────────────────────────

/** One record in words, for the choice between two versions and for what was never sent. */
export function describeRecord(kind: RecordKind, of: Fields, t: Translate, language: string): string {
  const removed = of.removed && t('recordRemoved');
  if (kind === 'part') return [of.name, t(of.done ? 'partIsDone' : 'partIsOpen'), removed].filter(Boolean).join(' · ');
  if (kind === 'reminder') return [of.note, formatTime(String(of.due_at), language), t(`reminder_${of.state}`), removed].filter(Boolean).join(' · ');
  if (kind === 'cue' || kind === 'bookmark') {
    const place = of.source ? fill(t(of.source === 'text' ? 'stepPlaceText' : 'stepPlacePage'), { n: Number(of.page) + 1 }) : t('stepNoPlace');
    return [t(kind === 'cue' ? 'stepOwn' : 'bookmarkOwn'), of.label || of.name, of.body, place, removed].filter(Boolean).join(' · ');
  }
  return [`${formatTime(String(of.started_at), language)} – ${formatTime(String(of.ended_at), language, String(of.started_at))}`, of.note, removed].filter(Boolean).join(' · ');
}

const REFUSALS = ['stale', 'record_missing', 'too_many_records', 'work_in_future', 'work_backwards', 'work_too_long', 'anchor_unknown', 'anchor_unavailable'];

export function Decisions({ sync }: { sync: RecordSync }) {
  const { t, language } = useApp();
  const { decisions } = useRecords(sync);
  const [editing, setEditing] = useState<Decision | null>(null);
  return <>
    {decisions.map(item => {
      const { record, kind, reason, mine, theirs } = item;
      return (
        <div key={record} className="project-question record-decision" role="alert" data-decision={reason}>
          <p>{t(REFUSALS.includes(reason) ? `recordAsk_${reason}` : 'recordAsk_other')}</p>
          <dl>
            <dt>{t('recordMine')}</dt><dd>{describeRecord(kind, mine, t, language)}</dd>
            {theirs && <><dt>{t('recordTheirs')}</dt><dd>{describeRecord(kind, theirs as unknown as Fields, t, language)}</dd></>}
          </dl>
          <div>
            <button type="button" className="project-button" onClick={() => void sync.decide(record, 'mine')}>{t(theirs ? 'recordKeepMine' : reason === 'record_missing' ? 'recordAgain' : 'refusedRetry')}</button>
            {kind === 'work' && !theirs && <button type="button" className="project-button" onClick={() => setEditing(item)}>{t('workEdit')}</button>}
            <button type="button" className="project-button" onClick={() => void sync.decide(record, 'theirs')}>{t(theirs ? 'recordKeepTheirs' : 'recordGiveUp')}</button>
          </div>
        </div>
      );
    })}
    {editing && <WorkForm title={t('workEdit')} start={String(editing.mine.started_at)} end={String(editing.mine.ended_at)} note={String(editing.mine.note)} onClose={() => setEditing(null)}
      onSave={times => { setEditing(null); sync.change('work', { id: editing.record, version: 0, ...editing.mine } as unknown as Work, { ...times }); }} />}
  </>;
}

export default function ProgressPanel({ projectId, name, sync, ended, children }: { projectId: string; name: string; sync: ProjectSync; ended: boolean; children?: ReactNode }) {
  const { records } = sync;
  return (
    <div className="progress-panel">
      <TimerPanel sync={records} projectId={projectId} name={name} ended={ended} />
      <Parts sync={records} />
      <Reminders sync={records} />
      {children}
      <WorkList sync={records} projectId={projectId} />
    </div>
  );
}

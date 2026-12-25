/** What others share with this person, and what this person shares. Online only: a share can end at any moment, so nothing is kept.
 * ST-164: this is My Library > Shared (`library`), with Share to start a new one. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { BookCopy, Check, RefreshCw, Share2, Trash2, Users } from 'lucide-react';
import { newId } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { useStatus } from '../offline/Offline.tsx';
import { FormDialog } from '../stash/parts.tsx';
import { copy, end, explain, fileAddress, isUnsure, made as listMade, mine, open as openShare, received, remove, type Made, type Received, type Shown } from './api.ts';
import ShareDialog from './ShareDialog.tsx';
import ShareChooser from './ShareChooser.tsx';
import { isCurrent } from '../offline/visit.ts';
import ShownThing from './Shown.tsx';
import SharedPatternSheet from './SharedPatternSheet.tsx';
import RecipeCard from '../components/RecipeCard';
import '../pages/Library.css';
import { folders as listFolders, moveShared, type PatternFolder } from '../library/folders.ts';
import { BlockDialog, ReportDialog, SafetyButtons } from '../moderation/Dialogs.tsx';
import { LibraryHeading } from '../projects/WorkshopNav.tsx';
import './sharing.css';
import '../library/frame.css';

/** One share, read only. `waiting`: copy requests that nobody answered, so that a second try is the same request. */
export function SharedViewer({ item, waiting, onGone, onOpenRecipe, onClose, onFiled }: {
  item: Received; waiting: Map<string, string>; onGone: () => void; onOpenRecipe: (recipe: string) => void; onClose: () => void;
  /** ST-187: after it was put in another of one's own folders. */
  onFiled?: () => void;
}) {
  const { t } = useApp();
  const { online } = useStatus();
  const [shown, setShown] = useState<Shown | null>(null);
  const [busy, setBusy] = useState(false);
  const [unsure, setUnsure] = useState(waiting.has(item.id));
  const [error, setError] = useState('');
  const [added, setAdded] = useState(false);
  const [withNative, setWithNative] = useState(false);
  const [safety, setSafety] = useState<'report' | 'block' | null>(null);
  const [blocked, setBlocked] = useState(false);
  const load = useCallback(() => openShare(item.id).then(setShown, problem => { setError(explain(problem, t, 'shareLoadFailed')); }), [item.id]);
  useEffect(() => { if (online) void load(); }, [online, load]);
  // ST-187: a shared pattern can be put in one of one's own folders, beside one's own patterns.
  const [folders, setFolders] = useState<PatternFolder[] | null>(null);
  const [folder, setFolder] = useState(item.folder_id ?? '');
  useEffect(() => { if (online && item.kind === 'pattern') listFolders().then(setFolders, () => setFolders(null)); }, [online, item.kind]);
  const file = async (to: string) => {
    const before = folder;
    setFolder(to);
    setError('');
    try { await moveShared([item.id], to || null); onFiled?.(); } catch (problem) { setFolder(before); setError(explain(problem, t)); }
  };

  const add = async () => {
    const operation = waiting.get(item.id) ?? newId();
    waiting.set(item.id, operation);
    setBusy(true);
    setError('');
    try {
      const answer = await copy(item.id, operation);
      waiting.delete(item.id);
      setUnsure(false);
      setShown(now => now && { ...now, copy: answer.recipe_id });
      setAdded(true);
      setWithNative(Boolean(answer.content_revision_id || answer.native_revision_id));
    } catch (problem) {
      const unknown = isUnsure(problem);
      setUnsure(unknown);
      if (!unknown) waiting.delete(item.id);
      setError(explain(problem, t));
    }
    setBusy(false);
  };
  const leave = async () => {
    setBusy(true);
    try { await remove(item.id); onGone(); onClose(); } catch (problem) { setError(explain(problem, t)); }
    setBusy(false);
  };
  const canCopy = Boolean(shown?.rights?.copy);
  const safetyDialogs = <>
    {safety === 'report' && <ReportDialog kind="share" subject={item.id} onClose={() => setSafety(null)} />}
    {safety === 'block' && <BlockDialog target={{ share: item.id }} name={item.from} onDone={() => setBlocked(true)}
      onClose={() => { setSafety(null); if (blocked) { onGone(); onClose(); } }} />}
  </>;
  // ST-188: a pattern opens as itself, with its pages first; a shared yarn keeps the simple form.
  if (item.kind === 'pattern') return <>
    <SharedPatternSheet item={item} shown={shown} pattern={shown?.pattern ?? null}
      state={{ busy, unsure: unsure && !shown?.copy, error, added, withNative, folders, folder }}
      onAdd={() => void add()} onOpenCopy={onOpenRecipe} onFile={to => void file(to)} onReport={() => setSafety('report')}
      onBlock={() => setSafety('block')} onRemove={() => void leave()} onClose={onClose} />
    {safetyDialogs}
  </>;
  return (
    <FormDialog title={item.title} t={t} wide busy={busy} unsure={unsure && !shown?.copy} error={online ? error : t('shareNeedsConnection')} done={Boolean(shown?.copy)}
      action={t(shown?.copy ? 'shareOpenCopy' : 'shareAddCopy')} onSubmit={canCopy ? () => { if (shown?.copy) onOpenRecipe(shown.copy); else void add(); } : undefined}
      onClose={onClose} footer={<>
        <SafetyButtons report={() => setSafety('report')} blocking={() => setSafety('block')} />
        <button type="button" className="project-button" data-remove onClick={() => void leave()} disabled={busy}><Trash2 size={16} /> {t('shareRemove')}</button>
      </>}>
      {shown?.copy && <p className="project-note" role="status" data-copied><Check size={18} aria-hidden="true" /> {t(added ? 'shareCopyDone' : 'shareCopyHave')}</p>}
      {shown?.copy && withNative && <p className="project-hint" data-copied-native>{t('passCopyHasIt')}</p>}
      {shown ? <ShownThing shown={shown} /> : !error && <p role="status">{t('loading')}</p>}
      {shown?.kind === 'pattern' && !canCopy && <p className="project-hint" data-view-only>{t('shareViewOnly')}</p>}
      {shown?.kind === 'pattern' && folders && folders.length > 0 && (
        <label className="project-field shared-folder" data-shared-folder>
          <span>{t('folderChoose')}</span>
          <select value={folder} disabled={busy || !online} onChange={event => void file(event.target.value)}>
            <option value="">{t('folderUnfiled')}</option>
            {folders.map(choice => <option key={choice.id} value={choice.id}>{choice.name}</option>)}
          </select>
        </label>
      )}
      <p className="project-hint">{t('shareOnlineOnly')}</p>
      {safety === 'report' && <ReportDialog kind="share" subject={item.id} onClose={() => setSafety(null)} />}
      {safety === 'block' && <BlockDialog target={{ share: item.id }} name={item.from} onDone={() => setBlocked(true)}
        onClose={() => { setSafety(null); if (blocked) { onGone(); onClose(); } }} />}
    </FormDialog>
  );
}

/** Whom one shared with. Empty while either has blocked the other: their name is not read again, also for ended shares. */
function toWhom(name: string, t: (key: string) => string) {
  return name ? fill(t('shareTo'), { name }) : <span data-to-hidden>{t('shareToHidden')}</span>;
}

export default function SharedPage({ onOpenRecipe, embedded=false, library=false }: { onOpenRecipe: (recipe: string) => void; onSettings?: () => void; embedded?:boolean; library?: boolean }) {
  const { t, language, visit } = useApp();
  const { online } = useStatus();
  const [tab, setTab] = useState<'with' | 'by'>('with');
  const [withMe, setWithMe] = useState<Received[] | null>(null);
  const [byMe, setByMe] = useState<Made[] | null>(null);
  const [name, setName] = useState<string | null>(null);
  const [failed, setFailed] = useState('');
  const [open, setOpen] = useState<Received | null>(null);
  const [changing, setChanging] = useState<Made | null>(null);
  const [choosing, setChoosing] = useState(false);
  const [busy, setBusy] = useState(false);
  const waiting = useRef(new Map<string, string>()).current;
  const turn = useRef(0);

  // An answer for an earlier look, or for whoever was signed in before, is not shown.
  const load = useCallback(() => {
    const mine_ = ++turn.current;
    setBusy(true);
    Promise.all([received(), listMade(), mine()]).then(([found, sent, own]) => {
      if (mine_ !== turn.current || !isCurrent(visit)) return;
      setWithMe(found);
      setByMe(sent);
      setName(own.name);
      setFailed('');
    }, problem => { if (mine_ === turn.current && isCurrent(visit)) setFailed(explain(problem, t, 'shareLoadFailed')); })
      .finally(() => { if (mine_ === turn.current) setBusy(false); });
  }, [language, visit]);
  useEffect(() => { setWithMe(null); setByMe(null); setOpen(null); if (online) load(); return () => { turn.current += 1; }; }, [online, load]);

  const stop = async (share: Made) => {
    try { await end(share.id); load(); } catch (problem) { setFailed(explain(problem, t)); }
  };
  const active = byMe?.filter(share => share.state === 'active') ?? [];
  const ended = byMe?.filter(share => share.state === 'ended') ?? [];
  return (
    <div className={`projects-page shared-page${library ? ' library-frame' : ''}`} data-shared-patterns={library ? '' : undefined}>
      <header className="projects-head">
        <div>{embedded?<h2>{t('shareTitlePage')}</h2>:library ? <LibraryHeading>{t('navShared')}</LibraryHeading> : <h1>{t('shareTitlePage')}</h1>}<p>{t('shareIntro')}</p></div>
        {library && online && <div className="household-actions">
          <button type="button" className="project-button project-button--main" data-share-new onClick={() => setChoosing(true)}><Share2 size={16} aria-hidden="true" /> {t('shareNew')}</button>
          <button type="button" className="project-button" onClick={load} disabled={busy} data-refresh><RefreshCw size={16} aria-hidden="true" /> {t('refresh')}</button>
        </div>}
      </header>
      {name && <p className="project-hint">{fill(t('shareYourName'), { name })}</p>}
      <div className="shared-tabs" role="tablist">
        {(['with', 'by'] as const).map(value => (
          <button key={value} type="button" role="tab" aria-selected={tab === value} className={`project-button ${tab === value ? 'project-button--main' : ''}`} data-tab={value}
            onClick={() => setTab(value)}>{t(value === 'with' ? 'shareWithMe' : 'shareByMe')}</button>
        ))}
      </div>
      {!online && <p className="project-hint">{t('shareNeedsConnection')}</p>}
      {failed && <p className="project-error" role="alert">{failed} <button type="button" className="project-button" onClick={load}>{t('saveRetryNow')}</button></p>}
      {online && !failed && (tab === 'with' ? !withMe : !byMe) && <p role="status">{t('loading')}</p>}
      {tab === 'with' && withMe && (withMe.length ? (
        <div className="shared-with-me" data-with-me>
          {/* ST-188: patterns as the same cards as in My patterns, with their pictures; yarn and supplies as a short list */}
          {withMe.some(item => item.kind === 'pattern') && <div className="recipe-grid grid-medium">{withMe.filter(item => item.kind === 'pattern').map(item => (
            <RecipeCard key={item.id} fade={false} recipe={{ id: item.id, title: item.title, file_type: item.file_type }}
              picture={item.cover ? fileAddress(item.id, item.cover) : undefined}
              byline={<><Users size={13} aria-hidden="true" /> {fill(t('shareFrom'), { name: item.from })}</>}
              onClick={() => setOpen(item)} cardProps={{ 'data-share': item.id, 'aria-haspopup': 'dialog' }} />
          ))}</div>}
          {withMe.some(item => item.kind === 'item') && <ul className="shared-list">{withMe.filter(item => item.kind === 'item').map(item => (
            <li key={item.id}>
              <button type="button" className="shared-entry" onClick={() => setOpen(item)} data-share={item.id}>
                <strong>{item.title}</strong>
                <span>{fill(t('shareFrom'), { name: item.from })} · {t(`shareType_${item.type}`)}</span>
              </button>
            </li>
          ))}</ul>}
        </div>
      ) : <p className="project-hint" data-empty>{t('shareNothingWithMe')}</p>)}
      {tab === 'by' && byMe && <>
        {active.length ? <ul className="shared-list" data-by-me>{active.map(share => (
          <li key={share.id} className="shared-made" data-made={share.id}>
            <div><strong>{share.title}</strong><span>{toWhom(share.to, t)} · {share.kind === 'item'
              ? (share.fields?.length ? share.fields.map(field => t(`shareChoice_${field}`)).join(', ') : t('shareOnlyName'))
              : [t('shareRight_view'), ...(['copy', 'derive', 'republish'] as const).filter(right => share.rights?.[right]).map(right => t(`shareRight_${right}`))].join(', ')}
              {share.native && <> · <span data-made-native>{t('passWent')}</span></>}</span></div>
            {share.charts && <span>{fill(t('chartPassCount'), { count: share.charts })}</span>}
            <div className="household-actions">
              <button type="button" className="project-button" data-change onClick={() => setChanging(share)}><Share2 size={16} /> {t('shareChange')}</button>
              <button type="button" className="project-button" data-end onClick={() => void stop(share)}><Trash2 size={16} /> {t('shareEnd')}</button>
            </div>
          </li>
        ))}</ul> : <p className="project-hint" data-empty>{t('shareNothingByMe')}</p>}
        {ended.length > 0 && <details className="iw-details"><summary>{fill(t('shareEnded'), { count: ended.length })}</summary>
          <ul className="shared-list">{ended.map(share => <li key={share.id}><strong>{share.title}</strong> <span>{toWhom(share.to, t)} · {t(`shareEndedBy_${share.ended_by}`)}</span></li>)}</ul>
        </details>}
        <p className="project-hint"><BookCopy size={15} aria-hidden="true" /> {t('shareLimits')}</p>
      </>}
      {open && <SharedViewer key={open.id} item={open} waiting={waiting} onGone={() => { setWithMe(now => now?.filter(item => item.id !== open.id) ?? now); load(); }}
        onOpenRecipe={onOpenRecipe} onClose={() => setOpen(null)} onFiled={load} />}
      {choosing && <ShareChooser onClose={() => setChoosing(false)} onShared={() => { setTab('by'); load(); }} />}
      {changing && <ShareDialog kind={changing.kind} id={(changing.item_id ?? changing.recipe_id)!} title={changing.title} changing={changing}
        fixedBasis={changing.basis === 'community' || changing.basis === 'shared_copy' ? changing.basis : undefined}
        onShared={load} onClose={() => setChanging(null)} />}
    </div>
  );
}

/** What others share with this person, and what this person shares. Online only: a share can end at any moment, so nothing is kept. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { BookCopy, Check, Share2, Trash2 } from 'lucide-react';
import { newId } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { useStatus } from '../offline/Offline.tsx';
import { FormDialog } from '../stash/parts.tsx';
import { copy, end, explain, isUnsure, made as listMade, mine, open as openShare, received, remove, type Made, type Received, type Shown } from './api.ts';
import ShareDialog from './ShareDialog.tsx';
import ShownThing from './Shown.tsx';
import { BlockDialog, ReportDialog, SafetyButtons } from '../moderation/Dialogs.tsx';
import './sharing.css';

/** One share, read only. `waiting`: copy requests that nobody answered, so that a second try is the same request. */
function Viewer({ item, waiting, onGone, onOpenRecipe, onClose }: {
  item: Received; waiting: Map<string, string>; onGone: () => void; onOpenRecipe: (recipe: string) => void; onClose: () => void;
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

export default function SharedPage({ onOpenRecipe, onSettings }: { onOpenRecipe: (recipe: string) => void; onSettings: () => void }) {
  const { t, language } = useApp();
  const { online } = useStatus();
  const [tab, setTab] = useState<'with' | 'by'>('with');
  const [withMe, setWithMe] = useState<Received[] | null>(null);
  const [byMe, setByMe] = useState<Made[] | null>(null);
  const [name, setName] = useState<string | null>(null);
  const [failed, setFailed] = useState('');
  const [open, setOpen] = useState<Received | null>(null);
  const [changing, setChanging] = useState<Made | null>(null);
  const waiting = useRef(new Map<string, string>()).current;

  const load = useCallback(() => {
    Promise.all([received(), listMade(), mine()]).then(([found, sent, own]) => {
      setWithMe(found);
      setByMe(sent);
      setName(own.name);
      setFailed('');
    }, problem => setFailed(explain(problem, t, 'shareLoadFailed')));
  }, [language]);
  useEffect(() => { if (online) load(); }, [online, load]);

  const stop = async (share: Made) => {
    try { await end(share.id); load(); } catch (problem) { setFailed(explain(problem, t)); }
  };
  const active = byMe?.filter(share => share.state === 'active') ?? [];
  const ended = byMe?.filter(share => share.state === 'ended') ?? [];
  return (
    <div className="projects-page shared-page">
      <header className="projects-head">
        <div><h1>{t('shareTitlePage')}</h1><p>{t('shareIntro')}</p></div>
      </header>
      {name === '' && <p className="project-note" data-no-name>{t('shareNoName')} <button type="button" className="project-button" onClick={onSettings}>{t('shareToSettings')}</button></p>}
      {name && <p className="project-hint">{fill(t('shareYourName'), { name })}</p>}
      <div className="shared-tabs" role="tablist">
        {(['with', 'by'] as const).map(value => (
          <button key={value} type="button" role="tab" aria-selected={tab === value} className={`project-button ${tab === value ? 'project-button--main' : ''}`} data-tab={value}
            onClick={() => setTab(value)}>{t(value === 'with' ? 'shareWithMe' : 'shareByMe')}</button>
        ))}
      </div>
      {!online && <p className="project-hint">{t('shareNeedsConnection')}</p>}
      {failed && <p className="project-error" role="alert">{failed} <button type="button" className="project-button" onClick={load}>{t('saveRetryNow')}</button></p>}
      {tab === 'with' && withMe && (withMe.length ? (
        <ul className="shared-list" data-with-me>{withMe.map(item => (
          <li key={item.id}>
            <button type="button" className="shared-entry" onClick={() => setOpen(item)} data-share={item.id}>
              <strong>{item.title}</strong>
              <span>{fill(t('shareFrom'), { name: item.from })} · {item.kind === 'item' ? t(`shareType_${item.type}`) : fill(t('shareVersionOf'), { version: item.version ?? '' })}</span>
            </button>
          </li>
        ))}</ul>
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
      {open && <Viewer key={open.id} item={open} waiting={waiting} onGone={load} onOpenRecipe={onOpenRecipe} onClose={() => setOpen(null)} />}
      {changing && <ShareDialog kind={changing.kind} id={(changing.item_id ?? changing.recipe_id)!} title={changing.title} changing={changing}
        fixedBasis={changing.basis === 'community' || changing.basis === 'shared_copy' ? changing.basis : undefined}
        onShared={load} onClose={() => setChanging(null)} />}
    </div>
  );
}

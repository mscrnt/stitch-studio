/** One post with its comments: liking, commenting and, for its author, narrowing its audience, withdrawing or deleting it.
 * For a guest the same, read only. Every answer is the server's view now; a late one for an earlier look changes nothing. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Heart, Pencil, Trash2 } from 'lucide-react';
import { ApiError, newId } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { useStatus } from '../offline/Offline.tsx';
import { FormDialog } from '../stash/parts.tsx';
import {
  changeComment, changeWords, comment, explain, follows as listFollows, guestPost, isUnsure, like, narrow, post as loadPost, remove, removeComment, withdraw,
  type Audience, type Comment, type Full, type Mine, type Person,
} from './api.ts';
import { AudienceBadge, Avatar, Name, Pictures, when } from './parts.tsx';
import { named } from './api.ts';
import PostPatterns from './PostPatterns.tsx';
import { ReportDialog, SafetyButtons } from '../moderation/Dialogs.tsx';
import type { ReportKind } from '../moderation/api.ts';

/** What a comment is written for: the audience of the post now. */
function CommentNote({ shown, me }: { shown: Full; me: Mine | null }) {
  const { t } = useApp();
  return <p className="project-hint" data-comment-note>{fill(t('socialCommentAs'), { name: me?.profile ? named(me.profile) : '' })} {t(`socialCommentFor_${shown.audience}`)}</p>;
}

/** The narrower audiences a post can have in place. A wider one is a new post. */
function Narrow({ shown, onDone, onClose }: { shown: Full; onDone: (post: Full) => void; onClose: () => void }) {
  const { t } = useApp();
  const [audience, setAudience] = useState<Audience | ''>('');
  const [people, setPeople] = useState<Person[]>(shown.people ?? []);
  const [chosen, setChosen] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    if (shown.audience === 'selected') return;
    listFollows().then(found => setPeople(found.followers.map(item => item.person)), problem => setError(explain(problem, t)));
  }, [shown.audience]);
  const options: Audience[] = shown.audience === 'public' ? ['followers', 'selected', 'private'] : shown.audience === 'private' ? [] : ['selected', 'private'];
  const submit = async () => {
    if (!audience) return;
    setBusy(true);
    setError('');
    try { onDone(await narrow(shown.id, { version: shown.version ?? 1, audience, ...(audience === 'selected' ? { people: chosen } : {}) })); onClose(); } catch (problem) { setError(explain(problem, t)); }
    setBusy(false);
  };
  return (
    <FormDialog title={t('socialNarrow')} action={t('socialNarrowDo')} t={t} busy={busy} error={error} dirty={Boolean(audience)}
      disabled={!audience || (audience === 'selected' && !chosen.length)} onSubmit={() => void submit()} onClose={onClose}>
      <p>{t('socialNarrowText')}</p>
      {options.length ? (
        <fieldset className="social-choice" data-narrow>
          <legend>{t('socialAudience')}</legend>
          {options.map(value => (
            <label key={value}><input type="radio" name="narrow" value={value} checked={audience === value} onChange={() => setAudience(value)} /> {t(`socialAudience_${value}`)}
              <span className="project-hint">{t(`socialAudienceText_${value}`)}</span></label>
          ))}
        </fieldset>
      ) : <p className="project-hint">{t('socialNarrowNone')}</p>}
      {audience === 'selected' && (
        <fieldset className="social-choice" data-people>
          <legend>{t(shown.audience === 'selected' ? 'socialNarrowPeople' : 'socialChooseFollowers')}</legend>
          {people.length ? people.map(item => (
            <label key={item.id}><input type="checkbox" checked={chosen.includes(item.id)}
              onChange={event => setChosen(now => event.target.checked ? [...now, item.id] : now.filter(id => id !== item.id))} /> {named(item)}</label>
          )) : <p className="project-hint">{t('socialNobodyToChoose')}</p>}
        </fieldset>
      )}
    </FormDialog>
  );
}

/** The words of one's own post. Who sees it, its pictures and its conversation stay. Changed elsewhere meanwhile: the words now are shown, and
 * saving again replaces them on purpose. */
function EditWords({ shown, onDone, onClose }: { shown: Full; onDone: (post: Full) => void; onClose: () => void }) {
  const { t } = useApp();
  const [text, setText] = useState(shown.body);
  const [now, setNow] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [unsure, setUnsure] = useState(false);
  const [error, setError] = useState('');
  const base = useRef(shown.version ?? 1);
  const submit = async () => {
    setBusy(true);
    setError('');
    try { onDone(await changeWords(shown.id, { version: base.current, body: text.trim() })); onClose(); } catch (problem) {
      setUnsure(isUnsure(problem));
      const current = problem instanceof ApiError && problem.code === 'stale' ? problem.current as Full | undefined : undefined;
      if (current) { base.current = current.version ?? base.current; setNow(current.body); onDone(current); setError(t('socialWordsStale')); } else setError(explain(problem, t));
    }
    setBusy(false);
  };
  const words = text.trim();
  return (
    <FormDialog title={t('socialEditWords')} action={t('save')} t={t} wide busy={busy} unsure={unsure} error={error} dirty={words !== shown.body}
      disabled={(!words && !shown.media.length) || (words === shown.body && now === null)} onSubmit={() => void submit()} onClose={onClose}>
      <p>{t('socialEditWordsText')}</p>
      {now !== null && <div className="project-note" data-words-now><strong>{t('socialWordsNow')}</strong><p className="social-body">{now}</p></div>}
      <label className="project-field"><span>{t('socialWords')}</span>
        <textarea value={text} rows={6} maxLength={5000} onChange={event => setText(event.target.value)} data-words-box />
        <span className="project-hint">{fill(t('socialCharsLeft'), { count: 5000 - text.length })}</span></label>
    </FormDialog>
  );
}

export default function PostView({ id, me, guest = false, onClose, onChanged, onPerson, onWiden, onSignIn, onSettings }: {
  id: string; me: Mine | null; guest?: boolean; onClose: () => void; onChanged?: () => void; onPerson?: (who: Person) => void;
  onWiden?: (post: Full) => void; onSignIn?: () => void; onSettings?: () => void;
}) {
  const { t, language } = useApp();
  const { online } = useStatus();
  const [shown, setShown] = useState<Full | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState('');
  const [editing, setEditing] = useState<Comment | null>(null);
  const [narrowing, setNarrowing] = useState(false);
  const [wording, setWording] = useState(false);
  const [confirm, setConfirm] = useState<'withdraw' | 'delete' | null>(null);
  const [reporting, setReporting] = useState<{ kind: ReportKind; subject: string } | null>(null);
  // The comment that was sent and not answered keeps its id, so that sending it again makes no second one.
  const pending = useRef<{ op: string; body: string } | null>(null);
  const turn = useRef(0);
  const load = useCallback(async () => {
    const mine = ++turn.current;
    try {
      const found = await (guest ? guestPost(id) : loadPost(id));
      if (mine === turn.current) { setShown(found); setError(''); }
    } catch (problem) {
      if (mine === turn.current) { setShown(null); setError(explain(problem, t, 'socialLoadFailed')); }
    }
  }, [id, guest, language]);
  useEffect(() => { if (online || guest) void load(); return () => { turn.current += 1; }; }, [online, load]);

  const act = async (work: () => Promise<Full | null>) => {
    setBusy(true);
    setError('');
    const mine = ++turn.current;
    try {
      const found = await work();
      if (mine === turn.current && found) setShown(found);
      onChanged?.();
    } catch (problem) { if (mine === turn.current) setError(explain(problem, t)); }
    setBusy(false);
  };
  const taking = Boolean(me?.profile && me.profile.state === 'on');
  const send = () => act(async () => {
    const body = text.trim();
    if (pending.current?.body !== body) pending.current = { op: newId(), body };
    try {
      const found = await comment(id, pending.current.op, body);
      pending.current = null;
      setText('');
      return found;
    } catch (problem) {
      if (!isUnsure(problem)) pending.current = null;
      throw problem;
    }
  });
  const save = (item: Comment, body: string) => act(async () => { const found = await changeComment(item.id, item.version ?? 1, body); setEditing(null); return found; });
  const drop = (item: Comment) => act(async () => { await removeComment(item.id); return loadPost(id); });
  const toggle = () => act(async () => { if (!shown) return null; const found = await like(shown.id, !shown.liked); return { ...shown, ...found }; });
  const finish = async () => {
    if (confirm === 'delete') { await act(async () => { await remove(id); onClose(); return null; }); return; }
    await act(() => withdraw(id));
    setConfirm(null);
  };

  if (confirm) {
    return (
      <FormDialog title={t(confirm === 'delete' ? 'socialDelete' : 'socialWithdraw')} action={t(confirm === 'delete' ? 'socialDeleteDo' : 'socialWithdrawDo')} t={t}
        busy={busy} error={error} onSubmit={() => void finish()} onClose={() => setConfirm(null)}>
        <p data-confirm={confirm}>{t(confirm === 'delete' ? 'socialDeleteText' : 'socialWithdrawText')}</p>
      </FormDialog>
    );
  }
  return (
    <FormDialog title={shown ? fill(t('socialPostBy'), { name: named(shown.author) }) : t('socialPost')} t={t} wide local={guest} busy={busy}
      error={!online && !guest ? t('socialNeedsConnection') : error} onClose={onClose}
      action={guest ? t('signIn') : undefined} onSubmit={guest ? onSignIn : undefined}
      footer={shown?.mine && !guest ? <div className="household-actions" data-author-actions>
        {shown.state === 'published' && <button type="button" className="project-button" data-edit-post onClick={() => setWording(true)}><Pencil size={16} /> {t('socialEditWords')}</button>}
        {shown.state === 'published' && shown.audience !== 'private' && <button type="button" className="project-button" data-narrow-open onClick={() => setNarrowing(true)}>{t('socialNarrow')}</button>}
        {shown.state === 'published' && shown.audience !== 'public' && <button type="button" className="project-button" data-widen onClick={() => onWiden?.(shown)}>{t('socialWiden')}</button>}
        {shown.state === 'published' && <button type="button" className="project-button" data-withdraw onClick={() => setConfirm('withdraw')}>{t('socialWithdraw')}</button>}
        <button type="button" className="project-button" data-delete onClick={() => setConfirm('delete')}><Trash2 size={16} /> {t('socialDelete')}</button>
      </div> : shown && <div className="household-actions" data-post-safety>
        <SafetyButtons guest={guest} onSignIn={onSignIn} report={() => setReporting({ kind: 'post', subject: shown.id })} />
      </div>}>
      {!shown ? (!error && <p role="status">{t('loading')}</p>) : <div className="social-full" data-full={shown.id}>
        <header className="social-post-head">
          <button type="button" className="social-who" onClick={() => onPerson?.(shown.author)} disabled={!onPerson} data-person={shown.author.id}>
            <Avatar who={shown.author} guest={guest} size={44} /> <Name who={shown.author} />
          </button>
          <span className="social-meta">{when(shown.created_at, language)} · <AudienceBadge audience={shown.audience} />{shown.edited_at && <> · <span data-edited>{t('socialEdited')}</span></>}</span>
        </header>
        {shown.state === 'withdrawn' && <p className="project-note" data-withdrawn>{t('socialWithdrawnText')}</p>}
        {shown.held && <p className="project-note" data-held>{t('heldPost')}</p>}
        {shown.mine && shown.audience === 'selected' && <p className="project-hint" data-chosen>{fill(t('socialChosenPeople'), { names: (shown.people ?? []).map(named).join(', ') })}</p>}
        {shown.body && <p className="social-body">{shown.body}</p>}
        <Pictures media={shown.media} guest={guest} full />
        <PostPatterns post={shown.id} patterns={shown.patterns} guest={guest}/>
        <div className="social-post-foot">
          {guest || !taking ? <span><Heart size={16} aria-hidden="true" /> {fill(t('socialLikesCount'), { count: shown.likes })}</span>
            : <button type="button" className={`project-button ${shown.liked ? 'project-button--main' : ''}`} aria-pressed={Boolean(shown.liked)} onClick={() => void toggle()} data-like>
              <Heart size={16} aria-hidden="true" fill={shown.liked ? 'currentColor' : 'none'} /> {fill(t('socialLikesCount'), { count: shown.likes })}</button>}
        </div>
        <section className="social-thread" aria-label={t('socialComments')}>
          <h3>{fill(t('socialCommentsCount'), { count: shown.thread.length })}</h3>
          {shown.thread.map(item => (
            <div key={item.id} className="social-comment" data-comment={item.id}>
              <button type="button" className="social-who" onClick={() => onPerson?.(item.author)} disabled={!onPerson}><Avatar who={item.author} guest={guest} size={28} /> <Name who={item.author} /></button>
              <span className="social-meta">{when(item.created_at, language)}{item.updated_at !== item.created_at && ` · ${t('socialEdited')}`}</span>
              {item.held && <p className="project-note" data-held-comment>{t('heldComment')}</p>}
              {editing?.id === item.id ? <EditComment item={item} busy={busy} onSave={body => void save(item, body)} onCancel={() => setEditing(null)} />
                : <p className="social-body">{item.body}</p>}
              {item.mine && !guest && editing?.id !== item.id && <div className="household-actions">
                <button type="button" className="project-button" onClick={() => setEditing(item)} data-edit-comment><Pencil size={14} /> {t('socialEdit')}</button>
                <button type="button" className="project-button" onClick={() => void drop(item)} data-remove-comment><Trash2 size={14} /> {t('socialRemove')}</button>
              </div>}
              {!item.mine && !guest && <div className="household-actions" data-comment-safety>
                <SafetyButtons report={() => setReporting({ kind: 'comment', subject: item.id })} />
              </div>}
            </div>
          ))}
          {!guest && shown.state !== 'withdrawn' && (taking ? <div className="social-reply">
            <CommentNote shown={shown} me={me} />
            <label className="project-field"><span className="visually-hidden">{t('socialComment')}</span>
              <textarea value={text} maxLength={2000} rows={3} onChange={event => setText(event.target.value)} placeholder={t('socialCommentPlaceholder')} data-comment-box /></label>
            <button type="button" className="project-button project-button--main" disabled={busy || !text.trim() || !online} onClick={() => void send()} data-send-comment>{t('socialSend')}</button>
          </div> : <p className="project-note" data-needs-profile>{t('socialNeedProfile')} {onSettings && <button type="button" className="project-button" onClick={onSettings}>{t('shareToSettings')}</button>}</p>)}
          {guest && <p className="project-hint">{t('socialGuestReadOnly')}</p>}
        </section>
      </div>}
      {wording && shown && <EditWords shown={shown} onDone={found => { setShown(found); onChanged?.(); }} onClose={() => setWording(false)} />}
      {reporting && <ReportDialog kind={reporting.kind} subject={reporting.subject} onClose={() => setReporting(null)} />}
      {narrowing && shown && <Narrow shown={shown} onDone={found => { setShown(found); onChanged?.(); }} onClose={() => setNarrowing(false)} />}
    </FormDialog>
  );
}

function EditComment({ item, busy, onSave, onCancel }: { item: Comment; busy: boolean; onSave: (body: string) => void; onCancel: () => void }) {
  const { t } = useApp();
  const [body, setBody] = useState(item.body);
  return (
    <div className="social-reply">
      <label className="project-field"><span className="visually-hidden">{t('socialComment')}</span>
        <textarea value={body} maxLength={2000} rows={3} onChange={event => setBody(event.target.value)} data-edit-box /></label>
      <div className="household-actions">
        <button type="button" className="project-button project-button--main" disabled={busy || !body.trim()} onClick={() => onSave(body.trim())} data-save-comment>{t('save')}</button>
        <button type="button" className="project-button" onClick={onCancel}>{t('cancel')}</button>
      </div>
    </div>
  );
}

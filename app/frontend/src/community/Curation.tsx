/** What administrators do for the catalog. A change is a new version, and nobody's copy ever changes with it. */
import { useCallback, useEffect, useState } from 'react';
import { Archive, ArchiveRestore, Pencil, Plus } from 'lucide-react';
import { useDirty, useQuestions } from '../components/dialog.tsx';
import { useApp } from '../projects/app.ts';
import { ApiError, newId } from '../projects/api.ts';
import { fill, formatDate } from '../projects/text.ts';
import { useStatus } from '../offline/Offline.tsx';
import { Field, FormDialog } from '../stash/parts.tsx';
import DetailsFields from '../library/DetailsFields.tsx';
import { DETAIL_KEYS, type Details } from '../library/api.ts';
import {
  CRAFTS, LANGUAGES, NEEDED, create, edit, explain, isUnsure, manageAll, manageOne, setState as sendState, type Managed, type ManagedFull, type Written,
} from './api.ts';
import Pattern, { languageName } from './Pattern.tsx';

const EMPTY: Written = {
  title: '', summary: '', content: '', format: 'plain', craft: 'crochet', language: 'en', tested: false, attribution: '', permission: '', terms_name: '', terms: '',
  details: Object.fromEntries(DETAIL_KEYS.map(key => [key, ''])) as Details,
};
const written = (entry: ManagedFull): Written => ({
  title: entry.title, summary: entry.summary, content: entry.content, format: entry.format === 'plain' ? 'plain' : 'markdown', craft: entry.craft, language: entry.language,
  tested: entry.tested, attribution: entry.attribution, permission: entry.permission, terms_name: entry.terms_name, terms: entry.terms, details: entry.details,
});
const staleOf = (error: unknown) => (error instanceof ApiError && error.code === 'community_stale' ? error.current as ManagedFull : null);

function State({ entry }: { entry: Managed }) {
  const { t } = useApp();
  return <>
    <span className={`project-badge ${entry.state === 'published' ? 'project-badge--active' : ''}`}>{t(`communityState_${entry.state}`)}</span>{' '}
    {entry.state === 'published' && entry.published_version !== entry.version && fill(t('communityWaits'), { offered: entry.published_version!, newest: entry.version })}
  </>;
}

function EntryForm({ entry, onSaved, onClose }: { entry?: ManagedFull; onSaved: (saved: ManagedFull) => void; onClose: () => void }) {
  const { t, language } = useApp();
  const { online } = useStatus();
  const [key] = useState(newId);
  const [form, setForm] = useState(() => (entry ? written(entry) : { ...EMPTY, language }));
  const [revision, setRevision] = useState(entry?.revision ?? 0);
  const [other, setOther] = useState<ManagedFull | null>(null);
  const [busy, setBusy] = useState(false);
  const [unsure, setUnsure] = useState(false);
  const [error, setError] = useState('');
  const dirty = useDirty(form);
  const set = (change: Partial<Written>) => setForm(current => ({ ...current, ...change }));
  const words = (name: typeof NEEDED[number], longest: number, rows = 0, hint = '') => {
    const field = { value: form[name], maxLength: longest, 'data-field': name, onChange: (event: { target: { value: string } }) => set({ [name]: event.target.value }) };
    return (
      <div className="stash-wide"><Field label={t(`communityField_${name}`)} hint={hint && t(hint)}>
        {rows ? <textarea rows={rows} {...field} /> : <input autoComplete="off" {...field} />}</Field></div>
    );
  };
  const choice = (name: 'craft' | 'language' | 'format', title: string, choices: [string, string][]) => (
    <Field label={t(title)}>
      <select value={form[name]} data-field={name} onChange={event => set({ [name]: event.target.value })}>{choices.map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select>
    </Field>
  );
  const save = async () => {
    setBusy(true);
    setError('');
    try { onSaved(entry ? await edit(entry.id, revision, form) : await create(key, form)); return; } catch (reason) {
      const current = staleOf(reason);
      if (current) { setOther(current); setRevision(current.revision); }
      setUnsure(isUnsure(reason));
      setError(explain(reason, t));
    }
    setBusy(false);
  };
  return (
    <FormDialog title={entry ? `${t('communityEdit')}: ${entry.title}` : t('communityNew')} action={t(entry ? 'communitySaveVersion' : 'communitySaveDraft')} t={t} wide busy={busy} unsure={unsure} dirty={dirty}
      error={online ? error : t('communityNeedsConnection')} disabled={NEEDED.some(name => !form[name].trim()) || (Boolean(entry) && !dirty)} onSubmit={() => void save()} onClose={onClose}>
      <p className="project-hint">{t('communityEditHint')}</p>
      {other && (
        <details className="iw-details community-other" open>
          <summary>{t('communityOther')}</summary>
          <Pattern entry={other} />
        </details>
      )}
      <div className="stash-form">
        {words('title', 300)}
        {words('summary', 500, 2)}
        {choice('craft', 'communityCraft', CRAFTS.map(item => [item, t(`craft_${item}`)]))}
        {choice('language', 'communityLanguage', LANGUAGES.map(item => [item, languageName(item, language)]))}
        {choice('format', 'communityFormat', [['plain', t('communityFormat_plain')], ['markdown', 'Markdown']])}
        {words('content', 1_000_000, 14)}
        <label className="project-check stash-wide"><input type="checkbox" checked={form.tested} onChange={event => set({ tested: event.target.checked })} /><span>{t('communityTested')}</span></label>
        {words('attribution', 300)}
        {words('permission', 1000, 2, 'communityPermissionHint')}
        {words('terms_name', 200)}
        {words('terms', 20_000, 5, 'communityTermsHint')}
      </div>
      <details className="iw-details">
        <summary>{t('detailsTitle')}</summary>
        <DetailsFields value={form.details} onChange={details => set({ details })} />
      </details>
    </FormDialog>
  );
}

/** The newest version in full, so that nobody offers something they have not seen. */
function EntryDialog({ id, title, onChanged, onEdit, onClose }: { id: string; title: string; onChanged: () => void; onEdit: (entry: ManagedFull) => void; onClose: () => void }) {
  const { t, language } = useApp();
  const { ask } = useQuestions();
  const { online } = useStatus();
  const [entry, setEntry] = useState<ManagedFull | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    if (online && !entry) manageOne(id).then(found => { setEntry(found); setError(''); }, reason => setError(explain(reason, t, 'communityLoadFailed')));
  }, [id, online, entry]);

  const change = async (action: 'publish' | 'archive' | 'restore') => {
    if (!entry || (action === 'archive' && !await ask({ title: t('communityArchive'), text: t('communityArchiveText'), confirm: t('communityArchive') }))) return;
    setBusy(true);
    setError('');
    try {
      setEntry(await sendState(id, { revision: entry.revision, action, ...(action === 'publish' ? { version: entry.version } : {}) }));
      onChanged();
    } catch (reason) {
      const current = staleOf(reason);
      if (current) { setEntry(current); onChanged(); }   // shown before anybody decides again
      setError(explain(reason, t));
    }
    setBusy(false);
  };
  const waits = entry && entry.state !== 'archived' && entry.published_version !== entry.version;
  return (
    <FormDialog title={entry?.title ?? title} action={t('communityPublish')} t={t} wide busy={busy} error={online ? error : t('communityNeedsConnection')}
      onSubmit={waits ? () => void change('publish') : undefined} onClose={onClose}
      footer={entry && <>
        {!entry.contributed && <button type="button" className="project-button" disabled={busy || !online} onClick={() => onEdit(entry)}><Pencil size={16} /> {t('communityEdit')}</button>}
        {!(entry.author_withdrawn && entry.state === 'archived') && <button type="button" className="project-button" data-archive disabled={busy || !online} onClick={() => void change(entry.state === 'archived' ? 'restore' : 'archive')}>
          {entry.state === 'archived' ? <ArchiveRestore size={16} /> : <Archive size={16} />} {t(entry.state === 'archived' ? 'communityRestore' : 'communityArchive')}</button>}
      </>}>
      {!entry && !error && <p role="status">{t('loading')}</p>}
      {entry && <>
        <p className="project-note" role="status"><State entry={entry} /></p>
        {entry.contributed && <p className="project-hint" data-contributed>{t(entry.author_withdrawn ? 'communityAuthorWithdrawn' : 'communityContributed')}</p>}
        <Pattern entry={entry} />
        <details className="iw-details">
          <summary>{t('historyVersions')}</summary>
          <ul className="community-versions">{entry.versions.map(item => (
            <li key={item.number}>{item.number}. <strong>{item.title}</strong> · {formatDate(item.created_at, language)} · {item.created_by || (item.seed_version ? 'Stitch Studio' : '–')}</li>))}</ul>
        </details>
      </>}
    </FormDialog>
  );
}

export default function Curation() {
  const { t, language } = useApp();
  const { online } = useStatus();
  const [entries, setEntries] = useState<Managed[] | null>(null);
  const [failed, setFailed] = useState('');
  const [open, setOpen] = useState<{ id: string; title: string } | null>(null);
  const [form, setForm] = useState<{ entry?: ManagedFull } | null>(null);
  const load = useCallback(() => {
    manageAll().then(found => { setEntries(found); setFailed(''); }, reason => setFailed(explain(reason, t, 'communityLoadFailed')));
  }, [language]);
  useEffect(() => { if (online) load(); }, [online, load]);
  return (
    <>
      <button type="button" className="project-button project-button--main community-new" disabled={!online} onClick={() => setForm({})}><Plus size={18} /> {t('communityNew')}</button>
      {failed && <p className="project-error" role="alert">{failed} <button type="button" onClick={load} disabled={!online}>{t('saveRetryNow')}</button></p>}
      {!entries && !failed && <p role="status">{t('loading')}</p>}
      <ul className="projects-grid community-list">
        {entries?.map(entry => (
          <li key={entry.id}>
            <button type="button" className="community-card" data-entry={entry.id} onClick={() => setOpen(entry)}>
              <strong lang={entry.language}>{entry.title}</strong>
              <span>{entry.attribution} · {t('communityVersion')} {entry.version}</span>
              <span><State entry={entry} /></span>
            </button>
          </li>
        ))}
      </ul>
      {open && !form && <EntryDialog key={open.id} id={open.id} title={open.title} onChanged={load} onEdit={entry => setForm({ entry })} onClose={() => setOpen(null)} />}
      {form && <EntryForm entry={form.entry} onClose={() => setForm(null)} onSaved={saved => { setForm(null); setOpen({ id: saved.id, title: saved.title }); load(); }} />}
    </>
  );
}

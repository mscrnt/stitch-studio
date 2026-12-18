/** Settings: the sharing name, which others type to share something with this person. Off until the person chooses one. */
import { useCallback, useEffect, useState } from 'react';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { Field, FormDialog } from '../stash/parts.tsx';
import { chooseName, explain, giveUpName, mine, type Mine } from './api.ts';
import './sharing.css';

export default function SharingName({ onChanged }: { onChanged?: (mine: Mine) => void }) {
  const { t, language } = useApp();
  const [own, setOwn] = useState<Mine | null>(null);
  const [failed, setFailed] = useState('');
  const [open, setOpen] = useState<'choose' | 'off' | null>(null);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const load = useCallback(() => { mine().then(found => { setOwn(found); setFailed(''); onChanged?.(found); }, problem => setFailed(explain(problem, t, 'shareLoadFailed'))); }, [language]);
  useEffect(load, [load]);

  const submit = async () => {
    setBusy(true);
    setError('');
    try {
      const found = await (open === 'off' ? giveUpName() : chooseName(name.trim()));
      setOwn(found);
      onChanged?.(found);
      setOpen(null);
    } catch (problem) { setError(explain(problem, t)); }
    setBusy(false);
  };
  return (
    <section className="sharing-name" data-sharing-name>
      <h4 className="subsection-heading">{t('shareName')}</h4>
      <p className="settings-row-sub">{t('shareNameText')}</p>
      {failed && <p className="project-error" role="alert">{failed} <button type="button" className="project-button" onClick={load}>{t('saveRetryNow')}</button></p>}
      {own && <>
        {own.name ? <p className="email-address"><strong data-name>{own.name}</strong> <span className="project-badge project-badge--active">{t('shareNameOn')}</span></p>
          : <p className="project-hint" data-name-off>{t('shareNameOff')}</p>}
        <div className="household-actions">
          <button type="button" className="project-button" data-share-name="choose" onClick={() => { setOpen('choose'); setName(own.name); setError(''); }}>
            {t(own.name ? 'shareNameChange' : 'shareNameChoose')}</button>
          {own.name && <button type="button" className="project-button" data-share-name="off" onClick={() => { setOpen('off'); setError(''); }}>{t('shareNameStop')}</button>}
        </div>
      </>}
      {open && own && (
        <FormDialog title={t(open === 'off' ? 'shareNameStop' : own.name ? 'shareNameChange' : 'shareNameChoose')} action={t(open === 'off' ? 'shareNameStop' : 'save')} t={t}
          busy={busy} dirty={open === 'choose' && name.trim() !== own.name} error={error} disabled={open === 'choose' && !name.trim()}
          onSubmit={() => void submit()} onClose={() => setOpen(null)}>
          {open === 'off'
            ? <p>{fill(t('shareNameStopText'), { sharing: own.sharing, shared: own.shared_with_me })}</p>
            : <>
              <p>{t('shareNameWho')}</p>
              <Field label={t('shareName')} hint={t('shareNameHint')}>
                <input value={name} maxLength={30} autoComplete="off" autoCapitalize="none" spellCheck={false} onChange={event => setName(event.target.value)} />
              </Field>
            </>}
        </FormDialog>
      )}
    </section>
  );
}

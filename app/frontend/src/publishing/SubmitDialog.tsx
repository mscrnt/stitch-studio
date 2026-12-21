/** Offering one's own pattern to Community: choose what to send and how to be credited, look at exactly that, confirm, and send it for review.
 * Nothing is published until an administrator approves exactly what was sent. */
import { useEffect, useRef, useState } from 'react';
import { Check, TriangleAlert } from 'lucide-react';
import { newId } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { useStatus } from '../offline/Offline.tsx';
import { Field, FormDialog } from '../stash/parts.tsx';
import { CRAFTS, LANGUAGES } from '../community/api.ts';
import { languageName } from '../community/Pattern.tsx';
import {
  check, contributed, explain, isUnsure, preview, resubmit, submit, type Check as Checked, type Choices, type Contributed, type Snapshot as Sent,
} from './api.ts';
import Snapshot from './Snapshot.tsx';
import { NativeChoice, nativeBody, type NativeChosen } from '../library/PassedOn.tsx';
import { ChartChoice, type ChartChosen } from '../library/PassedCharts.tsx';

export interface Again { id: string; version: number }

export default function SubmitDialog({ recipe, title, again, onClose, onSent }: {
  recipe: string; title: string;
  /** Sending a submission again after changes were asked for. */
  again?: Again; onClose: () => void; onSent?: () => void;
}) {
  const { t, language } = useApp();
  const { online } = useStatus();
  const [found, setFound] = useState<Checked | null>(null);
  const [mine, setMine] = useState<Contributed[]>([]);
  const [basis, setBasis] = useState<'' | 'own_work' | 'permitted'>('');
  const [statement, setStatement] = useState('');
  const [credit, setCredit] = useState('');
  const [summary, setSummary] = useState('');
  const [craft, setCraft] = useState<string>('crochet');
  const [lang, setLang] = useState<string>(LANGUAGES.includes(language as typeof LANGUAGES[number]) ? language : 'en');
  const [termsName, setTermsName] = useState('');
  const [terms, setTerms] = useState('');
  const [remixes, setRemixes] = useState(false);
  const [publishes, setPublishes] = useState(false);
  const [target, setTarget] = useState('');
  const [native, setNative] = useState<NativeChosen | null>(null);
  const [charts, setCharts] = useState<ChartChosen[]>([]);
  const [looked, setLooked] = useState<{ expect: string; shown: Sent; guests: boolean } | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [unsure, setUnsure] = useState(false);
  const [error, setError] = useState('');
  const [loadVersion, setLoadVersion] = useState(0);
  const operation = useRef<string | null>(null);

  useEffect(() => {
    if (!online || found) return;
    let current = true;
    check({ recipe }).then(answer => { if (current) setFound(answer); }, problem => { if (current) setError(explain(problem, t, 'publishLoadFailed')); });
    contributed().then(entries => { if (current) setMine(entries); }, () => undefined);
    return () => { current = false; };
  }, [online, found, loadVersion]);

  const unknown = found?.basis === 'unknown';
  const allowed = Boolean(found && (unknown || found.publish));
  const changed = <T,>(set: (value: T) => void) => (value: T) => { set(value); setLooked(null); setConfirmed(false); operation.current = null; setError(''); setUnsure(false); };
  const choices = (): Choices => ({
    recipe, credit: credit.trim(), summary: summary.trim(), craft, language: lang, terms_name: termsName.trim(), terms: terms.trim(),
    others_may: { remix: remixes, publish: remixes && publishes }, ...(target ? { target_entry: target } : {}),
    ...(unknown && basis ? { basis, ...(basis === 'permitted' ? { statement: statement.trim() } : {}) } : {}),
    ...(native ? { native: nativeBody(native) } : {}), charts,
  });
  const look = async () => {
    setBusy(true);
    setError('');
    try {
      const answer = await preview(choices());
      setLooked({ expect: answer.expect, shown: answer.shown, guests: answer.audience.guests });
    } catch (problem) { setError(explain(problem, t, 'publishLoadFailed')); }
    setBusy(false);
  };
  const send = async () => {
    if (!looked) return;
    operation.current ??= newId();
    setBusy(true);
    setError('');
    try {
      await (again ? resubmit(again.id, operation.current, again.version, looked.expect, choices()) : submit(operation.current, looked.expect, choices()));
      setSent(true);
      setUnsure(false);
      onSent?.();
    } catch (problem) {
      const lost = isUnsure(problem);
      setUnsure(lost);
      setError(explain(problem, t));
      if (!lost) { operation.current = null; setLooked(null); setConfirmed(false); }
    }
    setBusy(false);
  };
  const ready = Boolean(allowed && credit.trim() && summary.trim() && termsName.trim() && terms.trim() && (!unknown || basis === 'own_work' || statement.trim()));
  const missing = [unknown && !basis && t('publishBasis'), !credit.trim() && t('publishCredit'), !summary.trim() && t('publishSummary'),
    !termsName.trim() && t('publishTermsName'), !terms.trim() && t('publishTerms'), unknown && basis === 'permitted' && !statement.trim() && t('publishStatement')].filter(Boolean).join(', ');
  const action = sent ? t('close') : looked ? t(again ? 'publishSendAgain' : 'publishSend') : t('publishPreview');
  return (
    <FormDialog title={`${t(again ? 'publishAgainTitle' : 'publishTitle')}: ${title}`} action={action} t={t} wide busy={busy} unsure={unsure} done={sent}
      dirty={Boolean(credit.trim() || summary.trim()) && !sent} error={error} disabled={!sent && (looked ? !confirmed : !ready)}
      why={found && allowed && !looked && !sent && !ready ? fill(t('publishNeeded'), { fields: missing }) : undefined}
      onSubmit={() => { if (sent) onClose(); else if (looked) void send(); else void look(); }} onClose={onClose}>
      {sent ? <p className="project-note" role="status" data-submitted><Check size={18} aria-hidden="true" /> {t('publishDone')}</p> : !found ? (error
        ? <button type="button" className="project-button" onClick={() => { setError(''); setLoadVersion(value => value + 1); }}>{t('saveRetryNow')}</button>
        : <p role="status">{t('loading')}</p>) : <>
        <p className="project-hint">{t('publishIntro')}</p>
        {!allowed && <p className="project-note" data-publish-refused><TriangleAlert size={18} aria-hidden="true" /> <span>{t('publishError_publication_not_permitted')}</span></p>}
        {allowed && <>
          {unknown ? (
            <fieldset className="shared-choices" data-publish-basis>
              <legend>{t('publishBasis')}</legend>
              {(['own_work', 'permitted'] as const).map(value => (
                <label key={value} className="project-check">
                  <input type="radio" name="publish-basis" value={value} checked={basis === value} onChange={() => changed(setBasis)(value)} />
                  <span>{t(`publishBasis_${value}`)}</span>
                </label>
              ))}
              {basis === 'permitted' && (
                <Field label={t('publishStatement')} hint={t('shareNotChecked')}>
                  <textarea rows={2} maxLength={1000} value={statement} data-publish-statement onChange={event => changed(setStatement)(event.target.value)} />
                </Field>
              )}
            </fieldset>
          ) : <p className="project-note" data-publish-basis-fixed>{t(`publishFrom_${found.basis}`)}</p>}
          <Field label={t('publishCredit')} hint={t('publishCreditHint')}>
            <input value={credit} maxLength={300} autoComplete="off" required data-publish-credit onChange={event => changed(setCredit)(event.target.value)} />
          </Field>
          <Field label={t('publishSummary')}>
            <textarea rows={2} maxLength={500} value={summary} required data-publish-summary onChange={event => changed(setSummary)(event.target.value)} />
          </Field>
          <div className="stash-row">
            <Field label={t('communityCraft')}>
              <select value={craft} onChange={event => changed(setCraft)(event.target.value)}>{CRAFTS.map(value => <option key={value} value={value}>{t(`craft_${value}`)}</option>)}</select>
            </Field>
            <Field label={t('communityLanguage')}>
              <select value={lang} onChange={event => changed(setLang)(event.target.value)}>{LANGUAGES.map(value => <option key={value} value={value}>{languageName(value, language)}</option>)}</select>
            </Field>
          </div>
          <Field label={t('publishTermsName')} hint={t('publishTermsHint')}>
            <input value={termsName} maxLength={120} required data-publish-terms-name onChange={event => changed(setTermsName)(event.target.value)} />
          </Field>
          <Field label={t('publishTerms')}>
            <textarea rows={3} maxLength={20000} value={terms} required data-publish-terms onChange={event => changed(setTerms)(event.target.value)} />
          </Field>
          <fieldset className="shared-choices" data-publish-others>
            <legend>{t('publishOthersMay')}</legend>
            <label className="project-check"><input type="checkbox" checked={remixes} onChange={event => changed(setRemixes)(event.target.checked)} /><span>{t('publishOthersChoice_remix')}</span></label>
            <label className="project-check"><input type="checkbox" checked={remixes && publishes} disabled={!remixes} onChange={event => changed(setPublishes)(event.target.checked)} /><span>{t('publishOthersChoice_publish')}</span></label>
          </fieldset>
          <NativeChoice recipe={recipe} value={native} onChange={changed(setNative)} />
          <ChartChoice recipe={recipe} value={charts} onChange={changed(setCharts)} />
          {!again && mine.length > 0 && (
            <Field label={t('publishTarget')} hint={t('publishTargetHint')}>
              <select value={target} data-publish-target onChange={event => changed(setTarget)(event.target.value)}>
                <option value="">{t('publishTargetNew')}</option>
                {mine.map(entry => <option key={entry.id} value={entry.id}>{entry.title}</option>)}
              </select>
            </Field>
          )}
        </>}
        {looked && (
          <section className="publish-preview" aria-live="polite" data-publish-preview>
            <h3>{t('publishPreviewTitle')}</h3>
            <Snapshot shown={looked.shown} />
            <p className="project-hint" data-audience>{t(looked.guests ? 'publishAudienceGuests' : 'publishAudienceMembers')}</p>
            <p className="project-hint">{t('publishReviewed')}</p>
            <label className="project-check" data-publish-confirm>
              <input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />
              <span>{t('publishConfirm')}{charts.length > 0 && <> {t('chartPassConfirm')}</>}</span>
            </label>
          </section>
        )}
      </>}
    </FormDialog>
  );
}

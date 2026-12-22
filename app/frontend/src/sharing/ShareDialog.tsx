/** Sharing one's own stock item or pattern with one person: whom, what of it, a look at exactly that, and then sharing it.
 * Changing a share is the same dialog for the same person; the server ends the old share and makes the new one together. */
import { useRef, useState } from 'react';
import { Check } from 'lucide-react';
import { newId } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { Field, FormDialog } from '../stash/parts.tsx';
import { explain, isUnsure, ITEM_FIELDS, preview, replace, RIGHTS, share, type Basis, type Choice, type ItemField, type Made, type Rights, type Shown } from './api.ts';
import ShownThing from './Shown.tsx';
import { NativeChoice, nativeBody, type NativeChosen } from '../library/PassedOn.tsx';
import { ChartChoice, type ChartChosen } from '../library/PassedCharts.tsx';
import { isCurrent } from '../offline/visit.ts';

const CHOSEN_BASES: Basis[] = ['unknown', 'own_work', 'permitted'];

export default function ShareDialog({ kind, id, title, fixedBasis, changing, onClose, onShared }: {
  kind: 'item' | 'pattern'; id: string; title: string;
  /** A Community copy or a copy shared with this person brings its own terms. */
  fixedBasis?: 'community' | 'shared_copy' | 'remix';
  /** The share that this one replaces. */
  changing?: Made; onClose: () => void; onShared?: (made: Made) => void;
}) {
  const { t, visit } = useApp();
  const [recipient, setRecipient] = useState(changing?.to ?? '');
  const [fields, setFields] = useState<ItemField[]>(changing?.fields ?? []);
  const [basis, setBasis] = useState<Basis>(changing?.basis ?? fixedBasis ?? 'unknown');
  const [statement, setStatement] = useState(changing?.statement ?? '');
  const [rights, setRights] = useState<Rights>({ copy: false, derive: false, republish: false, publish: false, ...changing?.rights });
  const [publicCredit, setPublicCredit] = useState(changing?.public_credit ?? '');
  const [conditions, setConditions] = useState('');
  // A written pattern goes only when chosen here, also when changing a share that had one.
  const [native, setNative] = useState<NativeChosen | null>(null);
  const [charts, setCharts] = useState<ChartChosen[]>([]);
  const [sourceConfirmed, setSourceConfirmed] = useState(false);
  const [looked, setLooked] = useState<{ recipient: string; expect: number | string; shown: Shown } | null>(null);
  const [made, setMade] = useState<Made | null>(null);
  const [busy, setBusy] = useState(false);
  const [unsure, setUnsure] = useState(false);
  const [error, setError] = useState('');
  const [options, setOptions] = useState(kind === 'item');
  // One request for as long as the choice stays the same, so that asking again after a lost answer makes one share.
  const operation = useRef<string | null>(null);

  const limited: string[] = fixedBasis === 'community' ? ['copy'] : fixedBasis ? [...RIGHTS] : basis === 'unknown' ? [] : [...RIGHTS];
  // Publishing on Community is for remixes, so it needs remixing too, and the credit to show there.
  const given = (right: typeof RIGHTS[number]) => limited.includes(right) && rights[right] && (right !== 'publish' || rights.derive);
  // A stated permission stays private; its conditions that go with a published remix are said separately, and are then needed.
  const stated = !fixedBasis && basis !== 'unknown' && Boolean(statement.trim());
  const missing = given('publish') && (!publicCredit.trim() || (stated && !conditions.trim()));
  const choice = (): Choice => kind === 'item'
    ? { kind, id, recipient: recipient.trim(), fields }
    : { kind, id, recipient: recipient.trim(), rights: Object.fromEntries(RIGHTS.map(right => [right, given(right)])) as Rights,
      ...(fixedBasis ? {} : { basis, statement: basis === 'unknown' ? '' : statement.trim() }), ...(given('publish') ? { public_credit: publicCredit.trim(), ...(conditions.trim() ? { public_conditions: conditions.trim() } : {}) } : {}),
      ...(native ? { native: nativeBody(native) } : {}), charts };
  const changed = () => { setLooked(null); setSourceConfirmed(false); operation.current = null; setError(''); setUnsure(false); };

  const look = async () => {
    setBusy(true);
    setError('');
    try { setLooked(await preview(choice())); } catch (problem) { setError(explain(problem, t, 'shareLoadFailed')); }
    setBusy(false);
  };
  const send = async () => {
    setBusy(true);
    setError('');
    try {
      const chosen = choice();
      const ready = looked ?? await preview(chosen);
      if (!isCurrent(visit)) return;
      setLooked(ready);
      operation.current ??= newId();
      const answer = changing
        ? await replace(changing.id, operation.current, ready.expect, { fields: chosen.fields, rights: chosen.rights, basis: chosen.basis, statement: chosen.statement, public_credit: chosen.public_credit, public_conditions: chosen.public_conditions, native: chosen.native, charts: chosen.charts })
        : await share(operation.current, ready.expect, chosen);
      if (!isCurrent(visit)) return;
      setMade(answer.share);
      setUnsure(false);
      onShared?.(answer.share);
    } catch (problem) {
      const unknown = isUnsure(problem);
      setUnsure(unknown);
      setError(explain(problem, t));
      if (!unknown) {
        operation.current = null;
        setLooked(null);   // what it would show has changed or is not allowed: look again first
      }
    }
    setBusy(false);
  };

  const detailed = options || charts.length > 0;
  const action = made ? t('close') : looked ? fill(t(changing ? 'shareChangeNow' : 'shareNow'), { name: looked.recipient }) : t(detailed ? 'sharePreview' : 'shareSimpleAction');
  return (
    <FormDialog title={t(changing ? 'shareSimpleChange' : kind === 'item' ? 'shareSimpleItem' : 'shareSimpleTitle')} action={action} t={t} wide busy={busy} unsure={unsure} done={Boolean(made)}
      dirty={Boolean(recipient.trim()) && !made} error={error} disabled={!made && (!recipient.trim() || missing || Boolean(looked && charts.length && !sourceConfirmed))}
      onSubmit={() => { if (made) onClose(); else if (looked || !detailed) void send(); else void look(); }} onClose={onClose}>
      {made ? <p className="project-note" role="status" data-shared><Check size={18} aria-hidden="true" /> {fill(t('shareDone'), { name: made.to })}</p> : <>
        <p className="sharing-pattern-name">{title.replace(/_/g, ' ')}</p>
        <p className="project-hint">{t(kind === 'item' ? 'shareItemIntro' : 'shareSimpleIntro')}</p>
        <Field label={t('shareRecipient')} hint={t('shareRecipientHint')}>
          <input value={recipient} maxLength={80} autoComplete="off" autoCapitalize="none" spellCheck={false} disabled={Boolean(changing)} data-recipient
            onChange={event => { setRecipient(event.target.value); changed(); }} />
        </Field>
        {kind === 'item' ? (
          <fieldset className="shared-choices" data-fields>
            <legend>{t('shareFields')}</legend>
            <p className="project-hint">{t('shareFieldsAlways')}</p>
            {ITEM_FIELDS.map(field => (
              <label key={field} className="project-check">
                <input type="checkbox" value={field} checked={fields.includes(field)}
                  onChange={event => { setFields(now => event.target.checked ? [...now, field] : now.filter(item => item !== field)); changed(); }} />
                <span>{t(`shareChoice_${field}`)}</span>
              </label>
            ))}
            <p className="project-hint">{t('shareFieldsNever')}</p>
          </fieldset>
        ) : <><p className="project-hint" data-sharing-reminder>{t('sharingReminder')}</p>
          <details className="sharing-options" data-share-options open={options} onToggle={event => setOptions(event.currentTarget.open)}>
          <summary>{t('sharingMoreOptions')}</summary>
          {fixedBasis ? <p className="project-note" data-basis={fixedBasis}>{t(`shareBasis_${fixedBasis}`)}</p> : (
            <fieldset className="shared-choices" data-basis-choice>
              <legend>{t('shareBasis')}</legend>
              {CHOSEN_BASES.map(value => (
                <label key={value} className="project-check">
                  <input type="radio" name="basis" value={value} checked={basis === value} onChange={() => { setBasis(value); changed(); }} />
                  <span>{t(`shareBasisChoice_${value}`)}</span>
                </label>
              ))}
              {basis !== 'unknown' && (
                <Field label={t(basis === 'permitted' ? 'shareStatementPermitted' : 'shareStatementOwn')} hint={t('shareNotChecked')}>
                  <textarea rows={2} maxLength={1000} value={statement} data-statement onChange={event => { setStatement(event.target.value); changed(); }} />
                </Field>
              )}
            </fieldset>
          )}
          <fieldset className="shared-choices" data-rights-choice>
            <legend>{t('shareRights')}</legend>
            <label className="project-check"><input type="checkbox" checked disabled /><span>{t('shareRight_view')}</span></label>
            {RIGHTS.map(right => (
              <label key={right} className="project-check">
                <input type="checkbox" value={right} checked={given(right)} disabled={!limited.includes(right) || (right === 'publish' && !rights.derive)}
                  onChange={event => { setRights(now => ({ ...now, [right]: event.target.checked })); changed(); }} />
                <span>{t(`shareRightChoice_${right}`)}</span>
              </label>
            ))}
            {given('publish') && (
              <Field label={t('sharePublicCredit')} hint={t('sharePublicCreditHint')}>
                <input value={publicCredit} maxLength={300} autoComplete="off" data-public-credit onChange={event => { setPublicCredit(event.target.value); changed(); }} />
              </Field>
            )}
            {given('publish') && (
              <Field label={t(stated ? 'sharePublicConditionsNeeded' : 'sharePublicConditions')} hint={t('sharePublicConditionsHint')}>
                <textarea value={conditions} maxLength={2000} rows={3} data-public-conditions onChange={event => { setConditions(event.target.value); changed(); }} />
              </Field>
            )}
            {!limited.length && <p className="project-hint">{t('shareRightsUnknown')}</p>}
            <p className="project-hint">{t('shareRightsLater')}</p>
          </fieldset>
          <NativeChoice recipe={id} value={native} onChange={next => { setNative(next); changed(); }} />
          <ChartChoice recipe={id} value={charts} onChange={next => { setCharts(next); changed(); }} />
          </details>
        </>}
        {looked && (
          <section className="shared-preview" aria-live="polite" data-preview>
            <h3>{fill(t('sharePreviewTitle'), { name: looked.recipient })}</h3>
            <ShownThing shown={looked.shown} />
            {charts.length > 0 && <label className="project-check"><input type="checkbox" checked={sourceConfirmed} data-chart-source-confirm
              onChange={event => setSourceConfirmed(event.target.checked)} /><span>{t('chartPassConfirm')}</span></label>}
            <p className="project-hint">{t('shareLimits')}</p>
          </section>
        )}
      </>}
    </FormDialog>
  );
}

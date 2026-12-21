/**
 * Suggesting a product for everyone's catalog, a correction of an approved description, or a change to one's own waiting
 * suggestion. The person sees exactly the facts that are sent and that administrators who review can read them, and
 * confirms; adding stock never suggests anything. A lot's details are copied only when they ask, and only the catalog's facts.
 */
import { useRef, useState } from 'react';
import { Copy, Send } from 'lucide-react';
import { useDirty } from '../components/dialog.tsx';
import { useApp } from '../projects/app.ts';
import { ApiError } from '../projects/api.ts';
import { fill } from '../projects/text.ts';
import type { Lot, LotType } from './api.ts';
import { TYPE_NAMES, type Barcode } from './barcode.ts';
import {
  FACT_LABELS, change, cleaned, differences, emptyFacts, explain, factsOf, fromLot, isUnsure, operations, suggest,
  type Fact, type Facts, type Reference, type Suggestion,
} from './catalog.ts';
import { WEIGHT_CLASSES } from './LotForm.tsx';
import { CATEGORIES, Field, FormDialog } from './parts.tsx';

const NUMBER = /^\d{1,9}([.,]\d{1,3})?$/;

export default function SuggestDialog({ barcode, base: first, editing, lot, onClose, onSent }: {
  barcode: Barcode; base?: Reference; editing?: Suggestion; lot?: Lot; onClose: () => void; onSent: (suggestion: Suggestion) => void;
}) {
  const { t } = useApp();
  const [base, setBase] = useState(first);
  const [facts, setFacts] = useState<Facts>(() => (editing?.fields ? factsOf(editing.fields) : first ? factsOf(first) : emptyFacts(lot?.type ?? 'yarn')));
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [unsure, setUnsure] = useState(false);
  const [error, setError] = useState('');
  const ops = useRef(operations()).current;
  const dirty = useDirty([facts]);
  const correction = editing ? editing.kind === 'correction' : Boolean(base);
  const set = (key: Fact) => (value: string) => { setFacts(current => ({ ...current, [key]: value })); setConfirmed(false); };
  const kind = facts.kind as LotType;
  const sent = cleaned(facts);
  const changed = correction ? differences(base ? factsOf(base) : null, sent) : [];
  const measures: Fact[] = kind === 'yarn' ? ['package_weight_g', 'package_length_m', 'gauge_stitches_10cm', 'gauge_rows_10cm'] : kind === 'tool' ? ['hook_size_mm'] : ['package_weight_g'];
  const wrong = measures.some(key => (facts[key] ?? '').trim() && !NUMBER.test((facts[key] ?? '').trim()));
  const revision = base?.revision ?? editing?.base_revision ?? undefined;

  const submit = async () => {
    const key = editing ? `edit:${editing.id}:${editing.version}` : 'new';
    setBusy(true);
    setError('');
    try {
      const body = { barcode: editing?.barcode || barcode.digits, barcode_type: editing?.barcode_type || barcode.type, fields: sent };
      const answer = editing
        ? await change(editing.id, ops.of(key), { ...body, version: editing.version, ...(correction ? { base_revision: revision } : {}) })
        : await suggest(ops.of(key), { ...body, kind: correction ? 'correction' : 'new',
          ...(correction && base ? { entry_id: base.entry_id, base_revision: base.revision } : {}) });
      ops.done(key);
      setUnsure(false);
      onSent(answer.submission);
    } catch (problem) {
      const unknown = isUnsure(problem);
      if (!unknown) ops.done(key);
      setUnsure(unknown);
      // A newer approved description: show it, and let the person look again before anything is sent.
      if (problem instanceof ApiError && problem.code === 'catalog_stale' && problem.detail.current) {
        setBase(problem.detail.current as Reference);
        setConfirmed(false);
      }
      setError(explain(problem, t));
    }
    setBusy(false);
  };

  const text = (key: Fact) => (
    <Field key={key} label={t(FACT_LABELS[key])}>
      <input value={facts[key] ?? ''} maxLength={key==='image_url'?2000:key === 'product_code' ? 100 : 200} required={key === 'name'} data-fact={key}
        inputMode={measures.includes(key) ? 'decimal' : undefined} onChange={event => set(key)(event.target.value)} />
    </Field>
  );
  const choice = (key: Fact, label: string, values: readonly string[], name: (value: string) => string) => (
    <Field key={key} label={t(label)}>
      <select value={facts[key] ?? ''} data-fact={key} onChange={event => set(key)(event.target.value)}>
        <option value="">{t('stashUnknown')}</option>
        {values.map(value => <option key={value} value={value}>{name(value)}</option>)}
      </select>
    </Field>
  );

  return (
    <FormDialog title={t(correction ? 'catalogCorrectTitle' : editing ? 'catalogChangeTitle' : 'catalogSuggestTitle')} action={t('catalogSend')} t={t}
      busy={busy} unsure={unsure} dirty={dirty} error={error} wide onClose={onClose} onSubmit={() => void submit()}
      disabled={!confirmed || !sent.name || Boolean(wrong) || (correction && !changed.length)}>
      <p className="found-code"><strong>{editing?.barcode || barcode.digits}</strong> {TYPE_NAMES[(editing?.barcode_type || barcode.type) as Barcode['type']]}</p>
      {correction && base && <p className="project-hint" data-correcting={base.revision}>{fill(t('catalogCorrecting'), { revision: base.revision })}</p>}
      {lot && !editing && !correction && (
        <button type="button" className="project-button" data-copy-lot onClick={() => { setFacts(fromLot(lot)); setConfirmed(false); }}>
          <Copy size={16} /> {t('catalogCopyLot')}
        </button>
      )}
      <div className="projects-filter stash-types" role="group" aria-label={t('stashType')}>
        {(['yarn', 'tool', 'supply'] as const).map(item => (
          <button type="button" key={item} aria-pressed={kind === item} onClick={() => set('kind')(item)}>{t(`lotType_${item}`)}</button>
        ))}
      </div>
      <div className="stash-form" data-suggest-form>
        {text('name')}
        {text('brand')}
        {text('line')}
        {kind !== 'tool' && text('colour')}
        {text('product_code')}
        {text('image_url')}
        {kind !== 'yarn' && choice('category', 'inventoryCategory', CATEGORIES[kind as 'tool' | 'supply'] ?? [], value => t(`lotCategory_${value}`))}
        {kind === 'yarn' && text('fibre')}
        {kind === 'yarn' && choice('weight_class', 'stashWeightClass', WEIGHT_CLASSES, value => t(`weightClass_${value}`))}
        {kind === 'tool' && choice('hook_type', 'stashHookType', ['standard', 'steel', 'tunisian'], value => t(`hookType_${value}`))}
        {measures.map(text)}
      </div>
      <p className="project-hint">{t('catalogUnknownHint')}</p>
      {correction && <p className="project-hint" data-changed={changed.length}>{changed.length ? fill(t('catalogChanged'), { count: changed.length }) : t('catalogNoChange')}</p>}
      <div className="project-note catalog-notice" data-review-notice><Send size={18} aria-hidden="true" /> <span>{t('catalogReviewNotice')}</span></div>
      <label className="catalog-confirm">
        <input type="checkbox" checked={confirmed} data-confirm onChange={event => setConfirmed(event.target.checked)} />
        <span>{t('catalogConfirm')}</span>
      </label>
    </FormDialog>
  );
}

import { useEffect, useState } from 'react';
import { useApp } from '../projects/app.ts';
import { ApiError } from '../projects/api.ts';
import { fetchYarns } from '../utils/api.js';
import { CURRENCIES, createLot, updateLot, useSaving, type Lot, type LotType, type Unit } from './api.ts';
import { AmountInput, CATEGORIES, Field, FormDialog, UnitSelect, isAmount, plain } from './parts.tsx';

interface Label { id: string; name: string; colours: { id: string; name: string }[] }
export const WEIGHT_CLASSES = ['0', '1', '2', '3', '4', '5', '6', '7'];
const TEXTS = ['name', 'brand', 'colour', 'dye_lot', 'fibre', 'location', 'barcode', 'purchase_date', 'notes'] as const;
const MEASURES = ['skein_weight', 'skein_length', 'gauge_stitches', 'gauge_rows', 'hook_size'] as const;
const PRICE = /^\d{1,9}([.,]\d{1,2})?$/;

/** Adds a lot, or changes how one is described. Its quantity changes through the stock actions only. */
export default function LotForm({ lot, type: first = 'yarn', onClose, onSaved }: {
  lot?: Lot; type?: LotType; onClose: () => void; onSaved: (lot: Lot) => void;
}) {
  const { t } = useApp();
  const { save, busy, unsure, error, setError } = useSaving(t);
  const [type, setType] = useState<LotType>(lot?.type ?? first);
  const [unit, setUnit] = useState<Unit>(lot?.unit ?? (first === 'yarn' ? 'skein' : 'each'));
  const [quantity, setQuantity] = useState('');
  const [values, setValues] = useState<Record<string, string>>(() => Object.fromEntries(
    [...TEXTS, ...MEASURES, 'price', 'currency', 'category', 'hook_type', 'weight_class', 'yarn_id', 'yarn_colour_id']
      .map(key => [key, String(lot?.[key as keyof Lot] ?? '')])));
  const [labels, setLabels] = useState<Label[]>([]);
  const set = (key: string) => (value: string) => setValues(current => ({ ...current, [key]: value }));

  useEffect(() => {
    if (type === 'yarn') fetchYarns().then(setLabels, () => undefined);   // only a shortcut for what can be typed
  }, [type]);

  const chooseType = (next: LotType) => {
    setType(next);
    setUnit(next === 'yarn' ? 'skein' : 'each');
    setValues(current => ({ ...current, category: next === 'tool' ? 'hook' : next === 'supply' ? 'stuffing' : '' }));
  };
  useEffect(() => { if (!lot && first !== 'yarn') chooseType(first); }, []);

  const chooseLabel = (id: string) => {
    const label = labels.find(item => item.id === id);
    setValues(current => ({ ...current, yarn_id: id, yarn_colour_id: '', name: current.name || label?.name || '' }));
  };

  const isHook = type === 'tool' && values.category === 'hook';
  const measures = type === 'yarn' ? ['skein_weight', 'skein_length', 'gauge_stitches', 'gauge_rows'] : isHook ? ['hook_size'] : [];
  const wrong = measures.some(key => values[key]!.trim() && !isAmount(values[key]!, 'g')) || (values.price!.trim() && !PRICE.test(values.price!.trim()))
    || Boolean(values.price!.trim()) !== Boolean(values.currency) || (!lot && quantity.trim() && !isAmount(quantity, unit, true));

  const submit = async () => {
    const body: Record<string, unknown> = {
      category: type === 'yarn' ? '' : values.category, unit, price: plain(values.price!) || null, currency: values.currency || null,
      ...Object.fromEntries(TEXTS.map(key => [key, values[key]])),
      ...Object.fromEntries(MEASURES.map(key => [key, measures.includes(key) ? plain(values[key]!) || null : null])),
      hook_type: isHook ? values.hook_type : '', weight_class: type === 'yarn' ? values.weight_class : '',
      yarn_id: type === 'yarn' ? values.yarn_id || null : null, yarn_colour_id: type === 'yarn' ? values.yarn_colour_id || null : null,
    };
    const saved = await save(operation_id => (lot ? updateLot(lot.id, { ...body, version: lot.version })
      : createLot({ ...body, type, operation_id, quantity: plain(quantity) || '0' })),
    { onRefused: (reason: ApiError) => { if (reason.code !== 'stale') return false; setError(t('stashChanged')); return true; } });
    if (saved) onSaved(saved);
  };

  const text = (key: typeof TEXTS[number], label: string, more: object = {}) => (
    <Field label={t(label)}><input value={values[key]} maxLength={key === 'dye_lot' ? 100 : key === 'barcode' ? 64 : 200}
      onChange={event => set(key)(event.target.value)} {...more} /></Field>
  );
  const measure = (key: string, label: string) => <AmountInput label={t(label)} value={values[key]!} onChange={set(key)} t={t} />;
  const label = labels.find(item => item.id === values.yarn_id);

  return (
    <FormDialog title={t(lot ? 'stashEdit' : 'stashAdd')} action={t('save')} t={t} busy={busy} unsure={unsure} error={error} wide
      disabled={!values.name!.trim() || Boolean(wrong)} onSubmit={() => void submit()} onClose={onClose}>
      {!lot && (
        <div className="projects-filter stash-types" role="group" aria-label={t('stashType')}>
          {(['yarn', 'tool', 'supply'] as const).map(item => (
            <button type="button" key={item} aria-pressed={type === item} onClick={() => chooseType(item)}>{t(`lotType_${item}`)}</button>
          ))}
        </div>
      )}
      <div className="stash-form">
        {type === 'yarn' && labels.length > 0 && (
          <Field label={t('stashLabel')} hint={t('stashLabelHint')}>
            <select value={values.yarn_id} onChange={event => chooseLabel(event.target.value)}>
              <option value="">{t('stashNone')}</option>
              {labels.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
          </Field>
        )}
        {type === 'yarn' && Boolean(label?.colours.length) && (
          <Field label={t('stashLabelColour')}>
            <select value={values.yarn_colour_id} onChange={event => set('yarn_colour_id')(event.target.value)}>
              <option value="">{t('stashNone')}</option>
              {label!.colours.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
          </Field>
        )}
        {text('name', 'inventoryItemName', { required: true })}
        {type !== 'yarn' && (
          <Field label={t('inventoryCategory')}>
            <select value={values.category} onChange={event => set('category')(event.target.value)}>
              {[...new Set([...CATEGORIES[type], values.category || 'other'])].map(item => <option key={item} value={item}>{t(`lotCategory_${item}`)}</option>)}
            </select>
          </Field>
        )}
        {(!lot || lot.type !== 'tool') && type !== 'tool' && (
          <UnitSelect value={unit} onChange={setUnit} t={t} units={type === 'yarn' ? ['skein', 'g', 'm'] : ['each', 'g', 'm']} />
        )}
        {!lot && <AmountInput label={t('stashNow')} unit={unit} value={quantity} onChange={setQuantity} t={t} hint={t(type === 'yarn' ? 'stashNowHint' : 'stashNowHintOther')} />}
        {text('brand', 'stashBrand')}
        {type !== 'tool' && text('colour', 'stashColour')}
        {type === 'yarn' && text('dye_lot', 'stashDyeLot')}
        {type === 'yarn' && text('fibre', 'stashFibre')}
        {type === 'yarn' && (
          <Field label={t('stashWeightClass')}>
            <select value={values.weight_class} onChange={event => set('weight_class')(event.target.value)}>
              <option value="">{t('stashUnknown')}</option>
              {WEIGHT_CLASSES.map(item => <option key={item} value={item}>{t(`weightClass_${item}`)}</option>)}
            </select>
          </Field>
        )}
        {type === 'yarn' && <>
          {measure('skein_weight', 'stashSkeinWeight')}
          {measure('skein_length', 'stashSkeinLength')}
          {measure('gauge_stitches', 'stashGaugeStitches')}
          {measure('gauge_rows', 'stashGaugeRows')}
        </>}
        {isHook && <>
          {measure('hook_size', 'stashHookSize')}
          <Field label={t('stashHookType')}>
            <select value={values.hook_type} onChange={event => set('hook_type')(event.target.value)}>
              <option value="">{t('stashUnknown')}</option>
              {['standard', 'steel', 'tunisian'].map(item => <option key={item} value={item}>{t(`hookType_${item}`)}</option>)}
            </select>
          </Field>
        </>}
        <Field label={t(type === 'yarn' ? 'pricePerSkein' : 'stashPriceEach')} hint={lot?.purchase_price ? `${t('stashOldPrice')} ${lot.purchase_price}` : undefined}>
          <span className="stash-pair">
            <input inputMode="decimal" maxLength={12} value={values.price} onChange={event => set('price')(event.target.value)} />
            <select value={values.currency} aria-label={t('stashCurrency')} onChange={event => set('currency')(event.target.value)}>
              <option value="">–</option>
              {CURRENCIES.map(item => <option key={item}>{item}</option>)}
            </select>
          </span>
        </Field>
        {text('location', 'stashLocation')}
        {text('barcode', 'stashBarcode', { inputMode: 'numeric' })}
        {text('purchase_date', 'purchaseDate', { type: 'date' })}
        <div className="stash-wide">
          <Field label={t('inventoryNotes')}><textarea rows={3} maxLength={10000} value={values.notes} onChange={event => set('notes')(event.target.value)} /></Field>
        </div>
      </div>
      <p className="project-hint">{t('stashUnknownHint')}</p>
    </FormDialog>
  );
}

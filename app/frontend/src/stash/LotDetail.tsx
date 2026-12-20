import { useCallback, useEffect, useState } from 'react';
import { Archive, ArchiveRestore, ExternalLink, Pencil, Plus, Scale, Share2, ShoppingBasket, Trash2, Undo2 } from 'lucide-react';
import { useQuestions } from '../components/dialog.tsx';
import { useApp } from '../projects/app.ts';
import { fill, formatDate, type Translate } from '../projects/text.ts';
import {
  CURRENCIES, addEntry, archive, buy, correct, deleteLot, history, loadLot, matches, review, undo, useSaving, type Lot, type Match, type Movement,
} from './api.ts';
import { TYPE_NAMES } from './barcode.ts';
import LotForm from './LotForm.tsx';
import ShareDialog from '../sharing/ShareDialog.tsx';
import { AmountInput, Field, FormDialog, Picture, amount, describe, isAmount, money, number, plain } from './parts.tsx';

/** A quantity with its sign, so that nobody has to guess what a correction does. */
export function StockDialog({ lot, kind, onClose, onSaved }: { lot: Lot; kind: 'purchase' | 'correction'; onClose: () => void; onSaved: (lot: Lot) => void }) {
  const { t, language } = useApp();
  const { save, busy, unsure, error } = useSaving(t);
  const [quantity, setQuantity] = useState('');
  const [less, setLess] = useState(true);
  const [reason, setReason] = useState('');
  const [price, setPrice] = useState('');
  const [currency, setCurrency] = useState(lot.currency);
  const purchase = kind === 'purchase';
  const dirty = Boolean(quantity.trim() || reason.trim() || price.trim());
  const submit = async () => {
    const saved = await save(operation_id => (purchase
      ? buy(lot.id, { operation_id, quantity: plain(quantity), note: reason, ...(price.trim() ? { price: plain(price), currency } : {}) })
      : correct(lot.id, { operation_id, change: `${less ? '-' : ''}${plain(quantity)}`, reason })));
    if (saved) onSaved(saved);
  };
  return (
    <FormDialog title={t(purchase ? 'stockBought' : 'stockCorrect')} action={t('save')} t={t} busy={busy} unsure={unsure} dirty={dirty} error={error}
      disabled={!isAmount(quantity, lot.unit) || (!purchase && !reason.trim()) || (purchase && Boolean(price.trim()) && !currency)} onSubmit={() => void submit()} onClose={onClose}>
      <p className="project-hint">{describe(lot, t)} · {t('stockOnHand')}: {amount(lot.on_hand, lot.unit, t, language)}</p>
      {!purchase && (
        <div className="projects-filter stash-types" role="group" aria-label={t('stockCorrect')}>
          <button type="button" aria-pressed={less} onClick={() => setLess(true)}>{t('stockLess')}</button>
          <button type="button" aria-pressed={!less} onClick={() => setLess(false)}>{t('stockMore')}</button>
        </div>
      )}
      <AmountInput label={t('inventoryQuantity')} unit={lot.unit} value={quantity} onChange={setQuantity} t={t} autoFocus />
      <Field label={t(purchase ? 'inventoryNotes' : 'stockReason')} hint={purchase ? undefined : t('stockReasonHint')}>
        <input value={reason} maxLength={200} onChange={event => setReason(event.target.value)} /></Field>
      {purchase && (
        <Field label={t('stockPricePaid')}>
          <span className="stash-pair">
            <input inputMode="decimal" maxLength={12} value={price} onChange={event => setPrice(event.target.value)} />
            <select value={currency} aria-label={t('stashCurrency')} onChange={event => setCurrency(event.target.value)}>
              <option value="">–</option>{CURRENCIES.map(item => <option key={item}>{item}</option>)}
            </select>
          </span>
        </Field>
      )}
    </FormDialog>
  );
}

function Entry({ entry, lot, onUndo, t, language }: { entry: Movement; lot: Lot; onUndo: () => void; t: Translate; language: string }) {
  const sign = entry.change.startsWith('-') ? '−' : '+';
  return (
    <li className={entry.reversed ? 'lot-entry lot-entry--undone' : 'lot-entry'} data-kind={entry.kind}>
      <strong>{sign}{amount(entry.change.replace('-', ''), entry.unit ?? lot.unit, t, language)}</strong>
      <span>
        {t(entry.reason === 'migration' ? 'move_migration' : `move_${entry.kind}`)}
        {entry.project && `: ${entry.project.name}`}
        {entry.reason && entry.reason !== 'migration' && entry.kind !== 'legacy' && ` · ${entry.reason}`}
        {entry.note && ` · ${entry.note}`}
        {entry.earlier && ` · ${t('moveEarlier')}`}
        {entry.price && ` · ${money(entry.price, entry.currency ?? '', language)}`}
        <small>{formatDate(entry.created_at, language)}{entry.actor && ` · ${entry.actor}`}{entry.reversed && ` · ${t('moveUndone')}`}</small>
      </span>
      {entry.can_reverse && <button type="button" className="project-button" onClick={onUndo}><Undo2 size={16} /> {t('moveUndo')}</button>}
    </li>
  );
}

function UndoDialog({ entry, lot, onClose, onSaved }: { entry: Movement; lot: Lot; onClose: () => void; onSaved: (lot: Lot) => void }) {
  const { t, language } = useApp();
  const { save, busy, unsure, error } = useSaving(t);
  return (
    <FormDialog title={t('moveUndo')} action={t('moveUndo')} t={t} busy={busy} unsure={unsure} error={error} onClose={onClose}
      onSubmit={() => void save(operation_id => undo(entry.id, { operation_id })).then(saved => { if (saved) onSaved(saved); })}>
      <p>{fill(t('moveUndoText'), { what: t(`move_${entry.kind}`), amount: amount(entry.change, lot.unit, t, language) })}</p>
    </FormDialog>
  );
}

const CHECKS: [string, string][] = [['weight_class', 'stashWeightClass'], ['fibre', 'stashFibre'], ['length_per_weight', 'matchLength'],
  ['gauge_stitches', 'stashGaugeStitches'], ['gauge_rows', 'stashGaugeRows']];

function Matches({ lot, onOpen }: { lot: Lot; onOpen: (id: string) => void }) {
  const { t, language } = useApp();
  const [found, setFound] = useState<Match[] | 'failed' | null>(null);
  useEffect(() => {
    let current = true;
    matches(lot.id).then(value => { if (current) setFound(value); }, () => { if (current) setFound('failed'); });
    return () => { current = false; };
  }, [lot.id, lot.version]);
  return (
    <section>
      <h3>{t('matchTitle')}</h3>
      <p className="project-hint">{t('matchHint')}</p>
      {found === 'failed' && <p className="project-error" role="alert">{t('projectActionFailed')}</p>}
      {Array.isArray(found) && !found.length && <p>{t('matchNone')}</p>}
      <ul className="lot-matches">
        {Array.isArray(found) && found.map(({ item, checks }) => (
          <li key={item.id}>
            <button type="button" onClick={() => onOpen(item.id)}>{describe(item, t)}</button>
            <span>{t('stockAvailable')}: {amount(item.available, item.unit, t, language)}</span>
            <span className="match-checks">
              {CHECKS.map(([key, label]) => <small key={key} data-check={checks[key]}>{t(label)}: {t(`match_${checks[key]}`)}</small>)}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The shop's page, and what it said on one day. That is kept apart from what the person recorded. */
function ProductPage({ product: { url, read_at, page }, t, language }: { product: NonNullable<Lot['product']>; t: Translate; language: string }) {
  const said = [page.name, page.variant, page.sku].filter(Boolean).join(' · ');
  return (
    <section className="lot-page">
      <h3>{t('pageTitle')}</h3>
      {/^https?:/i.test(url) && (
        <a href={url} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer"><ExternalLink size={16} /> {fill(t('pageOpen'), { site: page.site || new URL(url).hostname })}</a>
      )}
      {read_at ? <p>{fill(t('pageSaid'), { date: formatDate(read_at, language) })} {said}{page.price && ` · ${money(page.price, page.currency ?? '', language)}`}</p>
        : <p className="project-hint">{t('pageNeverRead')}</p>}
      {page.price && <p className="project-hint">{t('pagePriceNote')}</p>}
    </section>
  );
}

export default function LotDetail({ id, onClose, onChanged, onOpen }: {
  id: string; onClose: () => void; onChanged: () => void; onOpen: (id: string) => void;
}) {
  const { t, language } = useApp();
  const { ask } = useQuestions();
  const { save, busy, error } = useSaving(t);
  const [lot, setLot] = useState<Lot | null>(null);
  const [log, setLog] = useState<Movement[]>([]);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState<'' | 'purchase' | 'correction' | 'edit' | 'share' | Movement>('');
  const [note, setNote] = useState('');

  const load = useCallback(() => {
    setFailed(false);
    return Promise.all([loadLot(id), history(id)]).then(([next, entries]) => { setLot(next); setLog(entries); }, () => setFailed(true));
  }, [id]);
  useEffect(() => { setLot(null); setNote(''); void load(); }, [load]);

  const saved = () => { setOpen(''); void load(); onChanged(); };
  // Closing a form whose answer was lost: the change may have arrived, so look again.
  const closed = () => { setOpen(''); void load(); };
  const act = (key: string, action: (operationId: string) => Promise<unknown>, done?: () => void) =>
    void save(action, { key }).then(answer => { if (answer !== null) { saved(); done?.(); } });

  if (!lot) return (
    <FormDialog title={t('tabInventory')} t={t} onClose={onClose} error={failed ? t('projectActionFailed') : ''}><p role="status">{failed ? '' : t('loading')}</p></FormDialog>
  );
  const facts: [string, string | null][] = [
    ['stashBrand', lot.brand], ['stashColour', lot.colour || lot.colour_name], ['stashDyeLot', lot.dye_lot], ['stashFibre', lot.fibre],
    ['stashWeightClass', lot.weight_class && t(`weightClass_${lot.weight_class}`)],
    ['stashSkeinWeight', lot.skein_weight && number(lot.skein_weight, language)], ['stashSkeinLength', lot.skein_length && number(lot.skein_length, language)],
    ['stashGaugeStitches', lot.gauge_stitches && number(lot.gauge_stitches, language)], ['stashGaugeRows', lot.gauge_rows && number(lot.gauge_rows, language)],
    ['stashHookSize', lot.hook_size && number(lot.hook_size, language)], ['stashHookType', lot.hook_type && t(`hookType_${lot.hook_type}`)],
    [lot.type === 'yarn' ? 'pricePerSkein' : 'stashPriceEach', lot.price && money(lot.price, lot.currency, language)], ['stashOldPrice', lot.purchase_price],
    ['purchaseDate', lot.purchase_date], ['purchaseNote', lot.purchase_note], ['stashLocation', lot.location], ['stashBarcode', lot.barcode && lot.barcode + (lot.barcode_type ? ` (${TYPE_NAMES[lot.barcode_type]})` : '')],
  ];
  const missing = lot.type === 'yarn' ? facts.filter(([label, value]) => !value && /Skein|Fibre|WeightClass|Gauge/.test(label)) : [];
  const empty = Number(lot.on_hand) === 0;

  return (
    <>
      <FormDialog title={lot.name} t={t} onClose={onClose} wide busy={busy} error={error}
        footer={<button type="button" className="project-button" onClick={() => setOpen('edit')} disabled={busy}><Pencil size={16} /> {t('edit')}</button>}>
        <div className="lot-head">
          <Picture lot={lot} />
          <dl className="lot-levels" data-lot-levels>
            <div><dt>{t('stockAvailable')}</dt><dd>{amount(lot.available, lot.unit, t, language)}</dd></div>
            <div><dt>{t('stockOnHand')}</dt><dd>{amount(lot.on_hand, lot.unit, t, language)}</dd></div>
            <div><dt>{t('stockReserved')}</dt><dd>{amount(lot.reserved, lot.unit, t, language)}</dd></div>
          </dl>
        </div>
        {lot.review && (
          <div className="project-question">
            <p>{fill(t(`review_${lot.review.issue}`), { n: lot.review.recorded, sum: lot.review.log_total })}</p>
            <div><button type="button" className="project-button" onClick={() => act('review', () => review(lot.id))}>{t('reviewDone')}</button></div>
          </div>
        )}
        {lot.archived_at ? <p className="project-note">{t('stockError_item_archived')}</p> : (
          <div className="lot-actions">
            <button type="button" className="project-button project-button--main" onClick={() => setOpen('purchase')}><Plus size={16} /> {t('stockBought')}</button>
            <button type="button" className="project-button" onClick={() => setOpen('correction')}><Scale size={16} /> {t('stockCorrect')}</button>
            <button type="button" className="project-button" onClick={() => act('shop', operation_id => addEntry({
              operation_id, name: lot.name, unit: lot.unit, basis: 'unknown', item_id: lot.id }), () => setNote(t('shoppingAdded')))}>
              <ShoppingBasket size={16} /> {t('shoppingAddTo')}</button>
          </div>
        )}
        {note && <p className="project-note" role="status">{note}</p>}
        <p className="project-hint">{t(lot.reusable ? 'stashReusableHint' : 'stashReserveHint')}</p>
        <dl className="lot-facts">
          {facts.filter(([, value]) => value).map(([label, value]) => <div key={label}><dt>{t(label)}</dt><dd>{value}</dd></div>)}
        </dl>
        {missing.length > 0 && <p className="project-hint">{t('stashMissing')} {missing.map(([label]) => t(label)).join(', ')}</p>}
        {lot.notes && <p className="lot-notes">{lot.notes}</p>}
        {lot.product && <ProductPage product={lot.product} t={t} language={language} />}
        <section>
          <h3>{t('inventoryLog')}</h3>
          {!log.length && <p>{t('logEmpty')}</p>}
          <ul className="lot-log">{log.map(entry => <Entry key={entry.id} entry={entry} lot={lot} t={t} language={language} onUndo={() => setOpen(entry)} />)}</ul>
        </section>
        {lot.type === 'yarn' && <Matches lot={lot} onOpen={onOpen} />}
        <div className="lot-actions">
          {lot.archived_at
            ? <button type="button" className="project-button" onClick={() => act('archive', () => archive(lot.id, false))}><ArchiveRestore size={16} /> {t('stashUnarchive')}</button>
            : <button type="button" className="project-button" disabled={!empty} title={empty ? undefined : t('stockError_stock_remaining')} onClick={() => act('archive', () => archive(lot.id, true))}><Archive size={16} /> {t('stashArchive')}</button>}
          {!lot.archived_at && <button type="button" className="project-button" data-share-item onClick={() => setOpen('share')}><Share2 size={16} /> {t('shareAction')}</button>}
          {!log.length && !lot.review && <button type="button" className="project-button" onClick={() => void (async () => {
            if (!await ask({ text: fill(t('stashDeleteConfirm'), { name: lot.name }), confirm: t('delete'), danger: true })) return;
            if (await save(() => deleteLot(lot.id)) !== null) { onChanged(); onClose(); }
          })()}><Trash2 size={16} /> {t('delete')}</button>}
        </div>
      </FormDialog>
      {(open === 'purchase' || open === 'correction') && <StockDialog lot={lot} kind={open} onClose={closed} onSaved={saved} />}
      {open === 'edit' && <LotForm lot={lot} onClose={closed} onSaved={saved} />}
      {open === 'share' && <ShareDialog kind="item" id={lot.id} title={lot.name} onClose={closed} />}
      {typeof open === 'object' && <UndoDialog entry={open} lot={lot} onClose={closed} onSaved={saved} />}
    </>
  );
}

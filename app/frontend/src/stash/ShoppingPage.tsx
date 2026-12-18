import { useCallback, useEffect, useState } from 'react';
import { Check, Download, PackageCheck, Pencil, Plus, Trash2 } from 'lucide-react';
import { useDirty } from '../components/dialog.tsx';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { useStatus } from '../offline/Offline.tsx';
import { CURRENCIES, addEntry, deleteEntry, exportUrl, listLots, listShopping, receive, updateEntry, useSaving, type Basis, type Entry, type Lot, type Unit } from './api.ts';
import LotForm from './LotForm.tsx';
import { StashTabs, type StashView } from './StashPage.tsx';
import { AmountInput, BasisSelect, Field, FormDialog, UnitSelect, amount, describe, isAmount, plain } from './parts.tsx';

function EntryForm({ entry, onClose, onSaved }: { entry?: Entry; onClose: () => void; onSaved: (entries: Entry[]) => void }) {
  const { t } = useApp();
  const { save, busy, unsure, error } = useSaving(t);
  const [name, setName] = useState(entry?.name ?? '');
  const [quantity, setQuantity] = useState(entry?.quantity ?? '');
  const [unit, setUnit] = useState<Unit>(entry?.unit ?? 'skein');
  const [basis, setBasis] = useState<Basis>(entry?.basis ?? 'estimated');
  const [note, setNote] = useState(entry?.note ?? '');
  const dirty = useDirty([name, quantity, unit, basis, note]);
  // Said before anybody presses anything: what is still needed, and what is wrong with what was typed.
  const needed = basis !== 'unknown';
  const wrong = needed && quantity.trim() !== '' && !isAmount(quantity, unit);
  const why = !name.trim() ? t('shoppingNeedName') : needed && !quantity.trim() ? t('shoppingNeedQuantity') : wrong ? t(unit === 'each' ? 'shoppingWholeNumber' : 'shoppingPositiveNumber') : '';
  const submit = async () => {
    const body = { name, unit, basis, note, quantity: basis === 'unknown' ? null : plain(quantity), item_id: entry?.item?.id ?? null };
    const saved = await save(operation_id => (entry ? updateEntry(entry.id, { ...body, version: entry.version, checked: entry.checked })
      : addEntry({ ...body, operation_id })));
    if (saved) onSaved(saved);
  };
  return (
    <FormDialog title={t(entry ? 'shoppingEdit' : 'shoppingAdd')} action={t('save')} t={t} busy={busy} unsure={unsure} dirty={dirty} error={error}
      disabled={!name.trim() || (basis !== 'unknown' && !isAmount(quantity, unit))} why={why} onSubmit={() => void submit()} onClose={onClose}>
      <Field label={t('shoppingWhat')}><input value={name} maxLength={200} aria-required="true" onChange={event => setName(event.target.value)} /></Field>
      <div className="stash-form">
        {needed && <AmountInput label={t('inventoryQuantity')} unit={unit} value={quantity} onChange={setQuantity} t={t} required invalid={wrong}
          hint={wrong ? t(unit === 'each' ? 'shoppingWholeNumber' : 'shoppingPositiveNumber') : t('shoppingQuantityHint')} />}
        <UnitSelect value={unit} onChange={setUnit} t={t} />
        <BasisSelect value={basis} onChange={setBasis} t={t} />
      </div>
      <Field label={t('inventoryNotes')}><textarea rows={2} maxLength={2000} value={note} onChange={event => setNote(event.target.value)} /></Field>
    </FormDialog>
  );
}

/** Puts what was bought into the stash. Until this is saved, nothing in the stash changes. */
function ReceiveForm({ entry, onClose, onSaved }: { entry: Entry; onClose: () => void; onSaved: (entries: Entry[]) => void }) {
  const { t, language } = useApp();
  const { save, busy, unsure, error } = useSaving(t);
  const [lots, setLots] = useState<Lot[]>([]);
  const [lotId, setLotId] = useState(entry.item && !entry.item.archived_at ? entry.item.id : '');
  const [quantity, setQuantity] = useState('');
  const [price, setPrice] = useState('');
  const [currency, setCurrency] = useState('');
  const [creating, setCreating] = useState(false);
  const load = useCallback(() => { listLots().then(setLots, () => undefined); }, []);
  useEffect(load, [load]);
  const lot = lots.find(item => item.id === lotId);
  useEffect(() => { if (lot && entry.quantity && lot.unit === entry.unit) setQuantity(current => current || entry.quantity!); }, [lot, entry]);
  const submit = async () => {
    const saved = await save(operation_id => receive(entry.id, {
      operation_id, item_id: lotId, quantity: plain(quantity), ...(price.trim() ? { price: plain(price), currency } : {}) }));
    if (saved) onSaved(saved);
  };
  return (
    <>
      <FormDialog title={t('shoppingReceive')} action={t('shoppingReceiveSave')} t={t} busy={busy} unsure={unsure} error={error}
        dirty={Boolean(price.trim() || (quantity.trim() && quantity !== entry.quantity))}
        disabled={!lot || !isAmount(quantity, lot.unit) || (Boolean(price.trim()) && !currency)} onSubmit={() => void submit()} onClose={onClose}>
        <p>{entry.name}{entry.quantity && ` — ${amount(entry.quantity, entry.unit, t, language)}`}</p>
        <Field label={t('shoppingInto')} hint={t('shoppingIntoHint')}>
          <select value={lotId} onChange={event => { setLotId(event.target.value); setQuantity(''); }}>
            <option value="">{t('shoppingChooseLot')}</option>
            {lots.map(item => <option key={item.id} value={item.id}>{describe(item, t)} ({t(`unit_${item.unit}`)})</option>)}
          </select>
        </Field>
        <button type="button" className="project-button" onClick={() => setCreating(true)}><Plus size={16} /> {t('shoppingNewLot')}</button>
        {lot && <AmountInput label={t('shoppingReceived')} unit={lot.unit} value={quantity} onChange={setQuantity} t={t} />}
        {lot && (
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
      {creating && <LotForm onClose={() => setCreating(false)} onSaved={created => { setCreating(false); setLots(current => [created, ...current]); setLotId(created.id); setQuantity(''); }} />}
    </>
  );
}

export default function ShoppingPage({ onNavigate }: { onNavigate: (view: StashView) => void }) {
  const { t, language } = useApp();
  const { online } = useStatus();
  const { save, busy, error } = useSaving(t);
  const [entries, setEntries] = useState<Entry[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState<'' | 'new' | { edit: Entry } | { receive: Entry }>('');
  const load = useCallback(() => {
    setFailed(false);
    listShopping().then(setEntries, () => setFailed(true));
  }, []);
  useEffect(() => { if (online) load(); }, [load, online]);

  const change = (send: () => Promise<Entry[]>) => void save(send).then(next => { if (next) setEntries(next); else if (navigator.onLine) load(); });
  const toggle = (entry: Entry) => change(() => updateEntry(entry.id, {
    version: entry.version, name: entry.name, unit: entry.unit, basis: entry.basis, quantity: entry.quantity, note: entry.note,
    item_id: entry.item?.id ?? null, checked: !entry.checked,
  }));
  const closed = () => { setOpen(''); load(); };   // a lost answer may have arrived after all
  const take = (next: Entry[]) => { setEntries(next); setOpen(''); };

  return (
    <div className="projects-page stash-page">
      <StashTabs view="shopping" onNavigate={onNavigate} />
      <header className="projects-head">
        <div><h1>{t('shoppingTitle')}</h1><p>{t('shoppingIntro')}</p></div>
        <button type="button" className="project-button project-button--main" disabled={!online} onClick={() => setOpen('new')}><Plus size={18} /> {t('shoppingAdd')}</button>
      </header>
      {!online && <p className="project-note">{t('stockNeedsConnection')}</p>}
      {error && <p className="project-error" role="alert">{error}</p>}
      {failed && online && <p className="project-error" role="alert">{t('stashLoadFailed')} <button type="button" onClick={load}>{t('saveRetryNow')}</button></p>}
      {entries && !entries.length && <div className="projects-empty"><p>{t('shoppingEmpty')}</p></div>}
      <ul className="shopping-list">
        {entries?.map(entry => (
          <li key={entry.id} data-entry={entry.id} className={entry.checked ? 'shopping-entry shopping-entry--checked' : 'shopping-entry'}>
            <label className="project-check">
              <input type="checkbox" checked={entry.checked} disabled={busy || !online} onChange={() => toggle(entry)} aria-label={fill(t('shoppingTick'), { name: entry.name })} />
            </label>
            <div className="shopping-copy">
              <strong>{entry.name}</strong>
              <span>{entry.quantity ? `${amount(entry.quantity, entry.unit, t, language)} (${t(`basis_${entry.basis}`)})` : t('basis_unknown')}</span>
              {entry.item && <span>{t('shoppingFor')} {describe(entry.item, t)}</span>}
              {entry.project && <span>{t('shoppingProject')} {entry.project.name}</span>}
              {entry.note && <span>{entry.note}</span>}
              {entry.received && <span className="project-badge"><Check size={14} /> {fill(t('shoppingReceivedDone'), { amount: amount(entry.received.quantity, entry.received.unit, t, language) })}</span>}
            </div>
            <div className="shopping-actions">
              {!entry.received && <button type="button" className="project-button" disabled={!online} onClick={() => setOpen({ receive: entry })}><PackageCheck size={16} /> {t('shoppingReceive')}</button>}
              <button type="button" className="project-icon-button" disabled={!online} aria-label={fill(t('shoppingEditNamed'), { name: entry.name })} onClick={() => setOpen({ edit: entry })}><Pencil size={17} /></button>
              <button type="button" className="project-icon-button" disabled={busy || !online} aria-label={fill(t('shoppingRemove'), { name: entry.name })} onClick={() => change(() => deleteEntry(entry.id))}><Trash2 size={17} /></button>
            </div>
          </li>
        ))}
      </ul>
      <p className="project-hint">{t('shoppingTickHint')}</p>
      {online && <a className="project-button" href={exportUrl.shopping} download><Download size={16} /> {t('stashExport')}</a>}
      {open === 'new' && <EntryForm onClose={closed} onSaved={take} />}
      {typeof open === 'object' && 'edit' in open && <EntryForm entry={open.edit} onClose={closed} onSaved={take} />}
      {typeof open === 'object' && 'receive' in open && <ReceiveForm entry={open.receive} onClose={closed} onSaved={take} />}
    </div>
  );
}

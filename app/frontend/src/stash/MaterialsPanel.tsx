import { useCallback, useEffect, useState } from 'react';
import { Download, Link2, Pencil, Plus, ShoppingBasket, Trash2 } from 'lucide-react';
import { useDirty } from '../components/dialog.tsx';
import { useApp } from '../projects/app.ts';
import { ApiError } from '../projects/api.ts';
import { fill } from '../projects/text.ts';
import { useStatus } from '../offline/Offline.tsx';
import {
  addEntry, addNeed, deleteNeed, exportUrl, giveBack, listLots, loadMaterials, recordUse, reserve, updateNeed, useSaving,
  type Basis, type Lot, type Materials, type Need, type Unit,
} from './api.ts';
import { AmountInput, BasisSelect, Field, FormDialog, UnitSelect, amount, describe, isAmount, plain } from './parts.tsx';

type Held = Materials['lots'][number];
type Action = 'hold' | 'use' | 'return';
interface FormProps { projectId: string; onClose: () => void; onSaved: (next: Materials) => void }

function LotSelect({ value, onChange, lots, none }: { value: string; onChange: (id: string) => void; lots: Lot[]; none: string }) {
  const { t, language } = useApp();
  return (
    <select value={value} onChange={event => onChange(event.target.value)}>
      <option value="">{none}</option>
      {lots.map(lot => <option key={lot.id} value={lot.id}>{describe(lot, t)} · {amount(lot.available, lot.unit, t, language)} {t('stockAvailableShort')}</option>)}
    </select>
  );
}

function useLots() {
  const [lots, setLots] = useState<Lot[]>([]);
  useEffect(() => {
    let current = true;
    listLots().then(next => { if (current) setLots(next); }, () => undefined);
    return () => { current = false; };
  }, []);
  return lots;
}

/** Hold, use or give back material of one lot. */
function AmountForm({ projectId, action, held, onClose, onSaved }: FormProps & { action: Action; held?: Held }) {
  const { t, language } = useApp();
  const { save, busy, unsure, error } = useSaving(t);
  const lots = useLots();
  const [lotId, setLotId] = useState(held?.item.id ?? '');
  const [quantity, setQuantity] = useState(action === 'hold' && held ? held.reserved : '');
  const [note, setNote] = useState('');
  const [beyond, setBeyond] = useState('');   // what the server says is not held, waiting for a yes
  const lot = held?.item ?? lots.find(item => item.id === lotId);
  const reserved = held?.reserved ?? '0';
  const change = (value: string) => { setQuantity(value); setBeyond(''); };
  const dirty = useDirty([lotId, quantity, note]);

  const submit = async () => {
    if (!lot) return;
    const saved = await save(operation_id => {
      if (action === 'hold') return reserve(projectId, lot.id, { operation_id, quantity: plain(quantity), expected: reserved });
      if (action === 'return') return giveBack(projectId, lot.id, { operation_id, quantity: plain(quantity), note });
      return recordUse(projectId, lot.id, { operation_id, quantity: plain(quantity), beyond_reservation: beyond || '0', note });
    }, { onRefused: (reason: ApiError) => {
      if (reason.code !== 'confirm_beyond_reservation') return false;
      setBeyond(String(reason.detail.beyond_reservation));
      return true;
    } });
    if (saved) onSaved(saved);
  };
  return (
    <FormDialog title={t(`material_${action}`)} action={t(beyond ? 'materialUseBeyond' : 'save')} t={t} busy={busy} unsure={unsure} dirty={dirty} error={error}
      disabled={!lot || !isAmount(quantity, lot.unit, action === 'hold' && Boolean(held))} onSubmit={() => void submit()} onClose={onClose}>
      {held ? <p>{describe(held.item, t)}</p>
        : <Field label={t('materialLot')}><LotSelect value={lotId} onChange={setLotId} lots={lots.filter(item => Number(item.available) > 0 && (action === 'hold' || !item.reusable))} none={t('shoppingChooseLot')} /></Field>}
      {lot && <AmountInput label={t(`materialAmount_${action}`)} unit={lot.unit} value={quantity} onChange={change} t={t}
        hint={fill(t(`materialHint_${action}`), { held: amount(reserved, lot.unit, t, language), free: amount(lot.available, lot.unit, t, language), used: amount(held?.used ?? '0', lot.unit, t, language) })} />}
      {action !== 'hold' && <Field label={t('inventoryNotes')}><input value={note} maxLength={2000} onChange={event => setNote(event.target.value)} /></Field>}
      {beyond && lot && <p className="project-question" role="alert">{fill(t('materialBeyond'), { amount: amount(beyond, lot.unit, t, language) })}</p>}
    </FormDialog>
  );
}

function NeedForm({ projectId, need, onClose, onSaved }: FormProps & { need?: Need }) {
  const { t } = useApp();
  const { save, busy, unsure, error } = useSaving(t);
  const lots = useLots();
  const [name, setName] = useState(need?.name ?? '');
  const [quantity, setQuantity] = useState(need?.quantity ?? '');
  const [unit, setUnit] = useState<Unit>(need?.unit ?? 'g');
  const [basis, setBasis] = useState<Basis>(need?.basis ?? 'estimated');
  const [lotId, setLotId] = useState(need?.item_id ?? '');
  const dirty = useDirty([name, quantity, unit, basis, lotId]);
  const submit = async () => {
    const body = { name, unit, basis, quantity: basis === 'unknown' ? null : plain(quantity), item_id: lotId || null, note: need?.note ?? '' };
    const saved = await save(operation_id => (need ? updateNeed(projectId, need.id, { ...body, version: need.version }) : addNeed(projectId, { ...body, operation_id })));
    if (saved) onSaved(saved);
  };
  return (
    <FormDialog title={t('needTitle')} action={t('save')} t={t} busy={busy} unsure={unsure} dirty={dirty} error={error}
      disabled={!name.trim() || (basis !== 'unknown' && !isAmount(quantity, unit))} onSubmit={() => void submit()} onClose={onClose}>
      <Field label={t('needWhat')}><input value={name} maxLength={200} onChange={event => setName(event.target.value)} /></Field>
      <div className="stash-form">
        {basis !== 'unknown' && <AmountInput label={t('inventoryQuantity')} unit={unit} value={quantity} onChange={setQuantity} t={t} />}
        <UnitSelect value={unit} onChange={setUnit} t={t} />
        <BasisSelect value={basis} onChange={setBasis} t={t} />
      </div>
      <Field label={t('needLot')} hint={t('needLotHint')}><LotSelect value={lotId} onChange={setLotId} lots={lots} none={t('stashNone')} /></Field>
    </FormDialog>
  );
}

/** What this project holds, has used and still needs. `stamp` changes when the project does, for example when it ends. */
export default function MaterialsPanel({ projectId, stamp }: { projectId: string; stamp: string }) {
  const { t, language } = useApp();
  const { online } = useStatus();
  const { save, busy, error } = useSaving(t);
  const [state, setState] = useState<Materials | null>(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState<{ action: Action; held?: Held } | { need?: Need } | null>(null);
  const [note, setNote] = useState('');

  const load = useCallback(() => {
    setFailed(false);
    loadMaterials(projectId).then(setState, () => setFailed(true));
  }, [projectId]);
  useEffect(() => { if (online) load(); }, [load, online, stamp]);

  const take = (next: Materials) => { setState(next); setOpen(null); setNote(''); };
  const shop = (need: Need) => void save(operation_id => addEntry({
    operation_id, name: need.name, unit: need.to_buy!.unit, quantity: need.to_buy!.quantity, basis: need.basis, item_id: need.item_id, project_id: projectId,
  }), { key: `shop:${need.id}` }).then(answer => { if (answer) setNote(t('shoppingAdded')); });
  const props = { projectId, onClose: () => { setOpen(null); load(); }, onSaved: take };
  const name = (value: string, unit: Unit) => amount(value, unit, t, language);

  return (
    <div className="materials-panel">
      {!online && <p className="project-note">{t('stockNeedsConnection')}</p>}
      {failed && online && <p className="project-error" role="alert">{t('stashLoadFailed')} <button type="button" onClick={load}>{t('saveRetryNow')}</button></p>}
      {error && <p className="project-error" role="alert">{error}</p>}
      {note && <p className="project-note" role="status">{note}</p>}
      {state?.ended && <p className="project-note">{t('materialsEnded')}</p>}
      {state && !state.lots.length && !state.earlier.length && <p className="project-hint">{t('materialsNone')}</p>}
      {state?.lots.map(held => (
        <article key={held.item.id} className="material" data-material={held.item.id}>
          <strong>{describe(held.item, t)}</strong>
          <dl className="lot-levels">
            <div><dt>{t('materialHeld')}</dt><dd>{name(held.reserved, held.item.unit)}</dd></div>
            {!held.item.reusable && <div><dt>{t('materialUsed')}</dt><dd>{name(held.used, held.item.unit)}</dd></div>}
            <div><dt>{t('stockAvailable')}</dt><dd>{name(held.item.available, held.item.unit)}</dd></div>
          </dl>
          <div className="lot-actions">
            {!state.ended && <button type="button" className="project-button" disabled={!online} onClick={() => setOpen({ action: 'hold', held })}>{t('materialChangeHold')}</button>}
            {!held.item.reusable && <button type="button" className="project-button" disabled={!online} onClick={() => setOpen({ action: 'use', held })}>{t('material_use')}</button>}
            {Number(held.used) > 0 && <button type="button" className="project-button" disabled={!online} onClick={() => setOpen({ action: 'return', held })}>{t('material_return')}</button>}
            {Number(held.reserved) > 0 && <button type="button" className="project-button" disabled={!online || busy} onClick={() =>
              void save(operation_id => reserve(projectId, held.item.id, { operation_id, quantity: '0', expected: held.reserved }), { key: `release:${held.item.id}` }).then(next => { if (next) take(next); else load(); })}>{t('materialRelease')}</button>}
          </div>
        </article>
      ))}
      {state?.earlier.map(({ unit, reserved, used }) => <p key={unit} className="project-note" data-earlier={unit}>{fill(t('materialsEarlier'), { held: name(reserved, unit), used: name(used, unit) })}</p>)}
      <div className="lot-actions">
        {!state?.ended && <button type="button" className="project-button" disabled={!online || !state} onClick={() => setOpen({ action: 'hold' })}><Link2 size={16} /> {t('material_hold')}</button>}
        <button type="button" className="project-button" disabled={!online || !state} onClick={() => setOpen({ action: 'use' })}><Plus size={16} /> {t('material_use')}</button>
      </div>
      <h3>{t('needsTitle')}</h3>
      {state && !state.needs.length && <p className="project-hint">{t('needsNone')}</p>}
      {state?.needs.map(need => (
        <article key={need.id} className="material" data-need={need.id}>
          <strong>{need.name}</strong>
          <span>{need.quantity ? `${name(need.quantity, need.unit)} (${t(`basis_${need.basis}`)})` : t('basis_unknown')}</span>
          <span data-shortage={need.shortage ?? need.problem}>
            {need.problem ? t(`need_${need.problem}`) : need.shortage === '0' ? t('needCovered') : fill(t('needShort'), { amount: name(need.shortage!, need.unit) })}
          </span>
          <div className="lot-actions">
            {need.to_buy && <button type="button" className="project-button" disabled={!online || busy} onClick={() => shop(need)}><ShoppingBasket size={16} /> {fill(t('needBuy'), { amount: name(need.to_buy.quantity, need.to_buy.unit) })}</button>}
            <button type="button" className="project-icon-button" disabled={!online} aria-label={fill(t('shoppingEditNamed'), { name: need.name })} onClick={() => setOpen({ need })}><Pencil size={17} /></button>
            <button type="button" className="project-icon-button" disabled={!online || busy} aria-label={fill(t('shoppingRemove'), { name: need.name })}
              onClick={() => void save(() => deleteNeed(projectId, need.id)).then(next => { if (next) take(next); })}><Trash2 size={17} /></button>
          </div>
        </article>
      ))}
      <div className="lot-actions">
        <button type="button" className="project-button" disabled={!online || !state} onClick={() => setOpen({})}><Plus size={16} /> {t('needAdd')}</button>
        {online && <a className="project-button" href={exportUrl.materials(projectId)} download><Download size={16} /> {t('stashExport')}</a>}
      </div>
      <p className="project-hint">{t('materialsPrivate')}</p>
      {open && 'action' in open && <AmountForm {...props} {...open} />}
      {open && !('action' in open) && <NeedForm {...props} need={open.need} />}
    </div>
  );
}

/** What ending the project will do to its material, or an empty text when there is nothing to say. */
export async function endingText(projectId: string, status: string, t: (key: string) => string, language: string): Promise<string> {
  const { lots, earlier } = await loadMaterials(projectId);
  const list = [
    ...lots.filter(held => Number(held.reserved) > 0).map(held => `• ${describe(held.item, t)}: ${amount(held.reserved, held.item.unit, t, language)}`),
    ...earlier.filter(held => Number(held.reserved) > 0).map(held => `• ${amount(held.reserved, held.unit, t, language)}`),
  ];
  const used = [...lots, ...earlier].some(held => Number(held.used) > 0);
  return [list.length && `${t('endingReleases')}\n${list.join('\n')}`, status === 'frogged' && used && t('endingFrogged')].filter(Boolean).join('\n\n');
}

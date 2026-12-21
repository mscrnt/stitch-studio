/** Small pieces that the stash, the shopping list and a project's materials share. */
import { useId, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { Package, Scissors, X } from 'lucide-react';
import { yarnColourImageUrl, yarnImageUrl } from '../utils/api.js';
import { getLanguageLocale } from '../utils/translations.js';
import { useDialog } from '../components/dialog.tsx';
import { EndedNotice } from '../offline/Ended.tsx';
import { useStatus } from '../offline/Offline.tsx';
import type { Translate } from '../projects/text.ts';
import { pictureUrl, type Amount, type Basis, type Lot, type Unit } from './api.ts';
import './stash.css';

/** What the server can read. Phones turn their own formats into one of these when a page asks for them. */
export const PHOTO_TYPES = 'image/jpeg,image/png,image/webp';
export const UNITS: Unit[] = ['g', 'm', 'skein', 'each'];
export const CATEGORIES = { tool: ['hook', 'needle', 'tool'], supply: ['stuffing', 'eyes', 'notion', 'other'] } as const;

export function number(value: string, language: string): string {
  return Number(value).toLocaleString(getLanguageLocale(language), { maximumFractionDigits: 3 });
}
/** "2.5 skeins": the unit is always there, because numbers of different units look alike. */
export const amount = (value: Amount, unit: Unit, t: Translate, language: string) =>
  `${number(value, language)} ${t(Math.abs(Number(value)) === 1 ? `unitOne_${unit}` : `unit_${unit}`)}`;
export const money = (value: string, currency: string, language: string) =>
  `${Number(value).toLocaleString(getLanguageLocale(language), { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${currency}`;

/** People type a comma or a point; the server takes a point. */
export const plain = (text: string) => text.trim().replace(',', '.');
export const same = (a: string, b: string) => Number(a) === Number(b);
const LIMIT = { whole: /^\d{1,7}$/, decimal: /^\d{1,7}(\.\d{1,3})?$/ };
export const isAmount = (text: string, unit: Unit, zero = false) =>
  LIMIT[unit === 'each' ? 'whole' : 'decimal'].test(plain(text)) && (zero || Number(plain(text)) > 0);

/** Which lot exactly: name, brand, colour and dye lot. */
export const describe = (lot: { name: string; brand?: string; colour?: string; colour_name?: string; dye_lot?: string }, t: Translate) =>
  [lot.name, lot.brand, lot.colour || lot.colour_name, lot.dye_lot && `${t('stashDyeLot')} ${lot.dye_lot}`].filter(Boolean).join(' · ');

export function Picture({ lot }: { lot: Lot }) {
  const [failed, setFailed] = useState(false);
  const source = lot.picture ? pictureUrl(lot.picture) : lot.yarn_id && lot.yarn_colour_id && lot.colour_image_path ? yarnColourImageUrl(lot.yarn_id, lot.yarn_colour_id)
    : lot.yarn_id && lot.yarn_image ? yarnImageUrl(lot.yarn_id) : null;
  return (
    <span className="lot-picture" aria-hidden="true">
      {source && !failed ? <img src={source} alt="" loading="lazy" onError={() => setFailed(true)} />
        : lot.type === 'tool' ? <Scissors size={26} /> : <Package size={26} />}
    </span>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return <label className="project-field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>;
}

export function AmountInput({ label, value, unit, onChange, t, hint, autoFocus, invalid = false, required = false }: {
  label: string; value: string; unit?: Unit; onChange: (value: string) => void; t: Translate; hint?: string; autoFocus?: boolean;
  /** Shown as wrong, with the hint saying why. */
  invalid?: boolean; required?: boolean;
}) {
  return (
    <Field label={unit ? `${label} (${t(`unit_${unit}`)})` : label} hint={hint}>
      <input inputMode={unit === 'each' ? 'numeric' : 'decimal'} autoComplete="off" maxLength={14} value={value} autoFocus={autoFocus}
        aria-invalid={invalid || undefined} aria-required={required || undefined} onChange={event => onChange(event.target.value)} />
    </Field>
  );
}

export function UnitSelect({ value, onChange, t, units = UNITS }: { value: Unit; onChange: (unit: Unit) => void; t: Translate; units?: Unit[] }) {
  return (
    <Field label={t('stashUnit')}>
      <select value={value} onChange={event => onChange(event.target.value as Unit)}>
        {units.map(unit => <option key={unit} value={unit}>{t(`unitLong_${unit}`)}</option>)}
      </select>
    </Field>
  );
}

/** A quantity that may be unknown, and whether it was measured or guessed. */
export function BasisSelect({ value, onChange, t }: { value: Basis; onChange: (basis: Basis) => void; t: Translate }) {
  return (
    <Field label={t('stashBasis')}>
      <select value={value} onChange={event => onChange(event.target.value as Basis)}>
        {(['estimated', 'measured', 'unknown'] as const).map(basis => <option key={basis} value={basis}>{t(`basis_${basis}`)}</option>)}
      </select>
    </Field>
  );
}

/**
 * A dialog with one form. While nobody knows whether a change arrived, its fields stay as they were sent, because
 * only the same change again is sure to count once. `dirty`: something was typed or chosen that closing would lose.
 */
export function FormDialog({ title, action, t, busy = false, unsure = false, dirty = false, error, disabled = false, why = '', wide = false, done = false, local = false, onSubmit, onClose, children, footer, className='', headerActions,editorScope=false }: {
  /** Why the main button cannot be pressed yet, said beside it rather than left to a grey button. */
  why?: string;
  /** There is nothing to cancel any more, although there is still a button to press. */
  done?: boolean;
  /** It is stored in this browser first, so it needs no connection. */
  local?: boolean; title: string; action?: string; t: Translate; busy?: boolean; unsure?: boolean; dirty?: boolean; error?: string; disabled?: boolean; wide?: boolean;
  onSubmit?: () => void; onClose: () => void; children: ReactNode; footer?: ReactNode; className?:string;headerActions?:ReactNode;editorScope?:boolean;
}) {
  const id = useId();
  const { online } = useStatus();
  const dialog = useRef<HTMLFormElement>(null);
  const { request, backdrop } = useDialog(dialog, { onClose, busy, dirty });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    event.stopPropagation();
    if (!busy && !disabled && (online || local)) onSubmit?.();
  };
  return createPortal(
    <div className="modal-overlay" {...backdrop}>
      <form ref={dialog} className={`project-dialog ${wide ? 'stash-dialog--wide' : ''} ${className}`} role="dialog" aria-modal="true" aria-labelledby={`${id}-title`}
        tabIndex={-1} onSubmit={submit} data-recipe-editor-scope={editorScope?'':undefined}>
        <EndedNotice />
        <header>
          <h2 id={`${id}-title`}>{title}</h2>
          {headerActions}
          <button type="button" className="project-icon-button" onClick={request} disabled={busy} aria-label={t('close')}><X size={20} /></button>
        </header>
        <fieldset className="stash-fieldset" disabled={busy || unsure}><div className="project-dialog-body stash-fields">{children}</div></fieldset>
        {(error || (!online && !local)) && <p className="project-error stash-dialog-error" role="alert">{error || t('stockNeedsConnection')}</p>}
        {disabled && why && <p className="form-why" id={`${id}-why`} role="status" data-form-why>{why}</p>}
        <footer>
          {footer}
          <button type="button" className="project-button" onClick={request} disabled={busy}>{t(onSubmit && !done ? 'cancel' : 'close')}</button>
          {onSubmit && <button type="submit" className="project-button project-button--main" disabled={busy || disabled || (!online && !local)}
            aria-describedby={disabled && why ? `${id}-why` : undefined}>{unsure ? t('saveRetryNow') : action}</button>}
        </footer>
      </form>
    </div>,
    document.body,
  );
}

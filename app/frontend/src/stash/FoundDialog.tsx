import { useCallback, useEffect, useState } from 'react';
import { BookCheck, Pencil, Plus, ScanBarcode, Send } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { findBarcode, type Lot } from './api.ts';
import { TYPE_NAMES, type Barcode } from './barcode.ts';
import type { Reference, Suggestion } from './catalog.ts';
import { StockDialog } from './LotDetail.tsx';
import { FormDialog, Picture, amount, describe } from './parts.tsx';
import SuggestDialog from './SuggestDialog.tsx';

type Found = { matches: Lot[]; references: Reference[]; mine: Suggestion[] };
type Suggesting = { base?: Reference; editing?: Suggestion } | null;

/** The facts of an approved description that say which product it is. */
export const productLine = (fields: Partial<Reference>, t: (key: string) => string) => [
  fields.brand, fields.line, fields.colour, fields.weight_class && t(`weightClass_${fields.weight_class}`),
  fields.package_weight_g && `${fields.package_weight_g} g`, fields.package_length_m && `${fields.package_length_m} m`,
  fields.hook_size_mm && `${fields.hook_size_mm} mm`,
].filter(Boolean).join(' · ');

/**
 * What is already in the stash under a barcode, and then what the shared catalog says of the product. Looking changes
 * nothing: each way to add stock, and suggesting a product for everyone, is a separate, confirmed step.
 */
export default function FoundDialog({ barcode, onClose, onOpen, onAdd, onScanAgain }: {
  barcode: Barcode; onClose: () => void; onOpen?: (id: string) => void; onAdd: (like?: Lot, suggestion?: Reference) => void; onScanAgain: () => void;
}) {
  const { t, language } = useApp();
  const [found, setFound] = useState<Found | null>(null);
  const [failed, setFailed] = useState(false);
  const [buying, setBuying] = useState<Lot | null>(null);
  const [suggesting, setSuggesting] = useState<Suggesting>(null);
  const [sent, setSent] = useState(false);

  const load = useCallback(() => {
    setFailed(false);
    return findBarcode(barcode).then(setFound, () => setFailed(true));
  }, [barcode]);
  useEffect(() => { void load(); }, [load]);

  const lots = found?.matches;
  // Of eight digits that are valid two ways, only the reading the person chose.
  const reference = found?.references.find(item => !item.reading || item.reading === barcode.type);
  const waiting = found?.mine.find(item => !item.reading || item.reading === barcode.type);

  return (
    <>
      <FormDialog title={t('foundTitle')} t={t} onClose={onClose}
        footer={<button type="button" className="project-button" onClick={onScanAgain}><ScanBarcode size={16} /> {t('scanAgain')}</button>}>
        <p className="found-code"><strong>{barcode.digits}</strong> {TYPE_NAMES[barcode.type]}</p>
        {failed && <p className="project-error" role="alert">{t('stashLoadFailed')} <button type="button" onClick={() => void load()}>{t('saveRetryNow')}</button></p>}
        {!lots && !failed && <p role="status">{t('loading')}</p>}
        {lots && <p role="status">{t(lots.length ? 'foundSome' : 'foundNone')}</p>}
        <ul className="lot-matches">
          {lots?.map(lot => (
            <li key={lot.id} className="found-lot" data-found={lot.id}>
              <Picture lot={lot} />
              <div>
                <strong>{describe(lot, t)}</strong>
                <span>{lot.archived_at ? t('stashState_archived') : `${t('stockAvailable')}: ${amount(lot.available, lot.unit, t, language)}`}{lot.location && ` · ${lot.location}`}</span>
                <div className="lot-actions">
                  {onOpen&&<button type="button" className="project-button" onClick={() => onOpen(lot.id)}>{t('foundOpen')}</button>}
                  {!lot.archived_at && <button type="button" className="project-button" onClick={() => setBuying(lot)}><Plus size={16} /> {t('stockBought')}</button>}
                </div>
              </div>
            </li>
          ))}
        </ul>
        {lots && (
          <button type="button" className={lots.length || reference ? 'project-button' : 'project-button project-button--main'} onClick={() => onAdd(lots[0])}>
            <Plus size={16} /> {t(lots.length ? 'foundOtherLot' : 'stashAdd')}
          </button>
        )}
        {lots && <p className="project-hint">{t(lots.length ? 'foundOtherLotHint' : 'foundNoneHint')}</p>}
        {found && (
          <section className="catalog-found" data-catalog aria-label={t('catalogTitle')}>
            <h3>{t('catalogTitle')}</h3>
            {reference && (
              <div className="catalog-card" data-reference={reference.entry_id}>
                <BookCheck size={20} aria-hidden="true" />
                <div>
                  <strong>{reference.name}</strong>
                  <span>{productLine(reference, t)}</span>
                  <small className="project-hint">{t('catalogReferenceHint')}</small>
                  <div className="lot-actions">
                    <button type="button" className={`project-button ${lots?.length ? '' : 'project-button--main'}`} data-use-reference
                      onClick={() => onAdd(undefined, reference)}><Plus size={16} /> {t('catalogUse')}</button>
                    {!waiting && <button type="button" className="project-button" data-correct onClick={() => setSuggesting({ base: reference })}>
                      <Pencil size={16} /> {t('catalogCorrect')}</button>}
                  </div>
                </div>
              </div>
            )}
            {waiting && (
              <div className="catalog-card" data-waiting={waiting.id}>
                <Send size={20} aria-hidden="true" />
                <div>
                  <strong>{waiting.name}</strong>
                  <span>{t(waiting.kind === 'correction' ? 'catalogWaitingCorrection' : 'catalogWaiting')}</span>
                  <div className="lot-actions">
                    <button type="button" className="project-button" data-change onClick={() => setSuggesting({ editing: waiting, base: reference })}>
                      <Pencil size={16} /> {t('catalogChange')}</button>
                  </div>
                </div>
              </div>
            )}
            {!reference && !waiting && <>
              <p className="project-hint">{t('catalogNone')}</p>
              <button type="button" className="project-button" data-suggest onClick={() => setSuggesting({})}><Send size={16} /> {t('catalogSuggest')}</button>
            </>}
            {sent && <p role="status" className="status-success">{t('catalogSent')}</p>}
          </section>
        )}
      </FormDialog>
      {buying && <StockDialog lot={buying} kind="purchase" onClose={() => { setBuying(null); void load(); }} onSaved={lot => {setBuying(null);if(onOpen)onOpen(lot.id);else void load();}} />}
      {suggesting && <SuggestDialog barcode={barcode} base={suggesting.editing?.kind === 'new' ? undefined : suggesting.base} editing={suggesting.editing}
        lot={lots?.[0]} onClose={() => setSuggesting(null)} onSent={() => { setSuggesting(null); setSent(true); void load(); }} />}
    </>
  );
}

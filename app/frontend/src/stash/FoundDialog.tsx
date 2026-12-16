import { useCallback, useEffect, useState } from 'react';
import { Plus, ScanBarcode } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { findBarcode, type Lot } from './api.ts';
import { TYPE_NAMES, type Barcode } from './barcode.ts';
import { StockDialog } from './LotDetail.tsx';
import { FormDialog, Picture, amount, describe } from './parts.tsx';

/** What is already in the stash under a barcode. Looking changes nothing: each way to add stock is a separate, confirmed step. */
export default function FoundDialog({ barcode, onClose, onOpen, onAdd, onScanAgain }: {
  barcode: Barcode; onClose: () => void; onOpen: (id: string) => void; onAdd: (like?: Lot) => void; onScanAgain: () => void;
}) {
  const { t, language } = useApp();
  const [lots, setLots] = useState<Lot[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [buying, setBuying] = useState<Lot | null>(null);

  const load = useCallback(() => {
    setFailed(false);
    return findBarcode(barcode).then(answer => setLots(answer.matches), () => setFailed(true));
  }, [barcode]);
  useEffect(() => { void load(); }, [load]);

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
                  <button type="button" className="project-button" onClick={() => onOpen(lot.id)}>{t('foundOpen')}</button>
                  {!lot.archived_at && <button type="button" className="project-button" onClick={() => setBuying(lot)}><Plus size={16} /> {t('stockBought')}</button>}
                </div>
              </div>
            </li>
          ))}
        </ul>
        {lots && (
          <button type="button" className={lots.length ? 'project-button' : 'project-button project-button--main'} onClick={() => onAdd(lots[0])}>
            <Plus size={16} /> {t(lots.length ? 'foundOtherLot' : 'stashAdd')}
          </button>
        )}
        {lots && <p className="project-hint">{t(lots.length ? 'foundOtherLotHint' : 'foundNoneHint')}</p>}
      </FormDialog>
      {buying && <StockDialog lot={buying} kind="purchase" onClose={() => { setBuying(null); void load(); }} onSaved={lot => onOpen(lot.id)} />}
    </>
  );
}

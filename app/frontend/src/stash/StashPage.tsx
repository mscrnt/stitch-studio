import { useCallback, useEffect, useRef, useState } from 'react';
import { Calculator, Download, Package, Plus, ScanBarcode, Send, ShoppingBasket } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { StudioHeading } from '../projects/WorkshopNav.tsx';
import { useStatus } from '../offline/Offline.tsx';
import { fetchYarns, yarnImageUrl } from '../utils/api.js';
import { exportUrl, listLots, type Lot, type LotType } from './api.ts';
import type { Barcode } from './barcode.ts';
import type { Reference } from './catalog.ts';
import FoundDialog from './FoundDialog.tsx';
import LotDetail from './LotDetail.tsx';
import LotForm from './LotForm.tsx';
import MySuggestions from './MySuggestions.tsx';
import ScanDialog from './ScanDialog.tsx';
import RavelrySearch from '../ravelry/RavelrySearch.tsx';
import { CATEGORIES, Picture, amount } from './parts.tsx';

export type StashView = 'inventory' | 'shopping' | 'calculators';

export function StashTabs({ view, onNavigate }: { view: StashView; onNavigate: (view: StashView) => void }) {
  const { t } = useApp();
  const tabs = [['inventory', Package, 'tabInventory'], ['shopping', ShoppingBasket, 'shoppingTitle'], ['calculators', Calculator, 'calcTitle']] as const;
  return (
    <nav className="stash-tabs" aria-label={t('tabInventory')}>
      {tabs.map(([key, Icon, label]) => (
        <button type="button" key={key} aria-current={view === key ? 'page' : undefined} onClick={() => onNavigate(key)}><Icon size={18} /> {t(label)}</button>
      ))}
    </nav>
  );
}

export function LotCard({ lot, onOpen }: { lot: Lot; onOpen: (id: string) => void }) {
  const { t, language } = useApp();
  const what = [lot.brand, lot.colour || lot.colour_name, lot.dye_lot && `${t('stashDyeLot')} ${lot.dye_lot}`, lot.hook_size && `${Number(lot.hook_size)} mm`,
    lot.type !== 'yarn' && lot.category && t(`lotCategory_${lot.category}`)].filter(Boolean);
  return (
    <button type="button" className="lot-card" data-lot={lot.id} onClick={() => onOpen(lot.id)}>
      <Picture lot={lot} />
      <span className="lot-card-copy">
        <strong>{lot.name}</strong>
        <span>{what.join(' · ')}</span>
        {lot.location && <span>{t('stashLocation')}: {lot.location}</span>}
        <span className="lot-card-stock">
          <b>{amount(lot.available, lot.unit, t, language)} {t('stockAvailableShort')}</b>
          {Number(lot.reserved) > 0 && <small>{amount(lot.on_hand, lot.unit, t, language)} {t('stockOnHandShort')}, {amount(lot.reserved, lot.unit, t, language)} {t('stockReservedShort')}</small>}
        </span>
        {lot.review && <span className="project-badge">{t('stashState_review')}</span>}
      </span>
    </button>
  );
}

interface YarnLabel { id: string; name: string; wool_type: string; image_path: string }

export default function StashPage({ onRequestAddYarn, addRequest, refreshKey, onYarnClick, onNavigate }: {
  onRequestAddYarn: () => void; addRequest: { type?: string; nonce: number } | null; refreshKey: number;
  onYarnClick: (id: string) => void; onNavigate: (view: StashView) => void;
}) {
  const { t } = useApp();
  const { online } = useStatus();
  const [lots, setLots] = useState<Lot[] | null>(null);
  const [labels, setLabels] = useState<YarnLabel[]>([]);
  const [failed, setFailed] = useState(false);
  const [search, setSearch] = useState('');
  const [type, setType] = useState<'' | LotType>('');
  const [category, setCategory] = useState('');
  const [state, setState] = useState('');
  const [opened, setOpened] = useState('');
  const [adding, setAdding] = useState<LotType | null>(null);
  const [scanning, setScanning] = useState(false);
  const [scanned, setScanned] = useState<Barcode>();
  const [like, setLike] = useState<Lot>();
  const [suggestion, setSuggestion] = useState<Reference>();
  const [suggestions, setSuggestions] = useState(false);
  const turn = useRef(0);

  useEffect(() => { if (addRequest) setAdding(addRequest.type === 'yarn' ? 'yarn' : 'tool'); }, [addRequest]);

  const load = useCallback(() => {
    const mine = ++turn.current;   // an answer for an earlier search must not replace a later one
    setFailed(false);
    Promise.all([listLots({ search, type, category, state }), type && type !== 'yarn' ? [] : fetchYarns({ search })]).then(
      ([next, yarns]) => { if (mine === turn.current) { setLots(next); setLabels(yarns as YarnLabel[]); } },
      () => { if (mine === turn.current) setFailed(true); });
  }, [search, type, category, state]);
  useEffect(() => {
    const timer = setTimeout(load, 200);
    return () => clearTimeout(timer);
  }, [load, refreshKey, online]);
  useEffect(() => () => { turn.current = -1; }, []);

  /** Leaves scanning and adding behind. The list is read again, because an answer that was lost may have added something. */
  const done = () => { setAdding(null); setScanned(undefined); setLike(undefined); setSuggestion(undefined); load(); };
  const show = (id: string) => { done(); setOpened(id); };
  const stocked = new Set(lots?.map(lot => lot.yarn_id));
  const onlyLabels = state || category ? [] : labels.filter(label => !stocked.has(label.id));
  const filtered = Boolean(search || type || category || state);

  return (
    <div className="projects-page stash-page">
      <StashTabs view="inventory" onNavigate={onNavigate} />
      <header className="projects-head">
        <div><StudioHeading>{t('inventoryViewTitle')}</StudioHeading><p>{t('stashIntro')}</p></div>
        <div className="lot-actions">
          {online && <RavelrySearch />}
          <button type="button" className="project-button" disabled={!online} onClick={() => setScanning(true)}><ScanBarcode size={18} /> {t('scanTitle')}</button>
          <button type="button" className="project-button project-button--main" disabled={!online} onClick={() => setAdding(type || 'yarn')}><Plus size={18} /> {t('stashAdd')}</button>
        </div>
      </header>
      <div className="stash-filters">
        <input type="search" value={search} placeholder={t('stashSearch')} aria-label={t('stashSearch')} onChange={event => setSearch(event.target.value)} />
        <select value={state} aria-label={t('stashShow')} onChange={event => setState(event.target.value)}>
          {['', 'available', 'empty', 'review', 'archived'].map(item => <option key={item} value={item}>{t(`stashState_${item || 'all'}`)}</option>)}
        </select>
        {type && type !== 'yarn' && (
          <select value={category} aria-label={t('inventoryCategory')} onChange={event => setCategory(event.target.value)}>
            <option value="">{t('stashEveryCategory')}</option>
            {CATEGORIES[type].map(item => <option key={item} value={item}>{t(`lotCategory_${item}`)}</option>)}
          </select>
        )}
      </div>
      <div className="projects-filter" role="group" aria-label={t('stashType')}>
        {(['', 'yarn', 'tool', 'supply'] as const).map(item => (
          <button type="button" key={item} aria-pressed={type === item} onClick={() => { setType(item); setCategory(''); }}>{t(item ? `lotType_${item}` : 'all')}</button>
        ))}
        {online && <a className="project-button" href={exportUrl.stock} download><Download size={16} /> {t('stashExport')}</a>}
        {online && <button type="button" className="project-button" data-my-suggestions onClick={() => setSuggestions(true)}><Send size={16} /> {t('catalogMine')}</button>}
      </div>
      {!online && <p className="project-note">{t('stockNeedsConnection')}</p>}
      {failed && online && <p className="project-error" role="alert">{t('stashLoadFailed')} <button type="button" onClick={load}>{t('saveRetryNow')}</button></p>}
      {!lots && !failed && <p role="status">{t('loading')}</p>}
      {lots && !lots.length && !onlyLabels.length && <div className="projects-empty"><p>{t(filtered ? 'noResults' : 'inventoryEmpty')}</p></div>}
      <div className="projects-grid">{lots?.map(lot => <LotCard key={lot.id} lot={lot} onOpen={setOpened} />)}</div>
      {(onlyLabels.length > 0 || (!filtered && lots)) && (
        <section className="stash-labels">
          <h2>{t('inventoryYarnSamplesTitle')}</h2>
          <p className="project-hint">{t('stashLabelsHint')}</p>
          <button type="button" className="project-button" disabled={!online} onClick={onRequestAddYarn}><Plus size={16} /> {t('addYarn')}</button>
          <div className="projects-grid">
            {onlyLabels.map(label => (
              <button type="button" className="lot-card" key={label.id} onClick={() => onYarnClick(label.id)}>
                <span className="lot-picture">{label.image_path ? <img src={yarnImageUrl(label.id)} alt="" loading="lazy" /> : <Package size={26} />}</span>
                <span className="lot-card-copy"><strong>{label.name}</strong><span>{label.wool_type}</span></span>
              </button>
            ))}
          </div>
        </section>
      )}
      {opened && <LotDetail key={opened} id={opened} onClose={() => setOpened('')} onChanged={load} onOpen={setOpened} />}
      {scanning && <ScanDialog onClose={() => setScanning(false)} onFound={barcode => { setScanning(false); setScanned(barcode); }} />}
      {scanned && !adding && <FoundDialog barcode={scanned} onClose={done} onScanAgain={() => { done(); setScanning(true); }} onOpen={show}
        onAdd={(lot, offered) => { setLike(lot); setSuggestion(offered); setAdding(lot?.type ?? (offered?.kind || type || 'yarn') as LotType); }} />}
      {suggestions && <MySuggestions onClose={() => setSuggestions(false)} />}
      {adding && <LotForm type={adding} like={like} barcode={scanned} suggestion={suggestion} onClose={done} onSaved={lot => show(lot.id)} onOpen={show} />}
    </div>
  );
}

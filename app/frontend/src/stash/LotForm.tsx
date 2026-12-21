import { useEffect, useRef, useState, type ChangeEvent } from 'react';
import { ImagePlus, Trash2 } from 'lucide-react';
import { useDirty } from '../components/dialog.tsx';
import { useApp } from '../projects/app.ts';
import { ApiError } from '../projects/api.ts';
import { fill } from '../projects/text.ts';
import { fetchYarns } from '../utils/api.js';
import {
  CURRENCIES, createLot, explain, pictureUrl, sendPicture, updateLot, useSaving, type Choice, type Lot, type LotType, type Page, type Unit,
} from './api.ts';
import { TYPE_NAMES, readings, type Barcode, type BarcodeType } from './barcode.ts';
import { catalogPicture, type Reference } from './catalog.ts';
import PageImport from './PageImport.tsx';
import BarcodeLookup from './BarcodeLookup.tsx';
import { AmountInput, CATEGORIES, Field, FormDialog, PHOTO_TYPES, UnitSelect, isAmount, plain } from './parts.tsx';

interface Label { id: string; name: string; colours: { id: string; name: string }[] }
export const WEIGHT_CLASSES = ['0', '1', '2', '3', '4', '5', '6', '7'];
const TEXTS = ['name', 'brand', 'colour', 'dye_lot', 'fibre', 'location', 'barcode', 'purchase_date', 'notes'] as const;
const MEASURES = ['skein_weight', 'skein_length', 'gauge_stitches', 'gauge_rows', 'hook_size'] as const;
/** What a page can suggest, under the names that this form uses. Its price is not among them: nobody has paid it. */
const SUGGESTED = ['name', 'brand', 'colour', 'fibre', 'weight_class', 'skein_weight', 'skein_length', 'hook_size', 'barcode'] as const;
/** What another lot of the same product shares with this one. The rest, like its dye lot, has to be looked at. */
const SHARED = ['name', 'brand', 'colour', 'fibre', ...MEASURES, 'category', 'hook_type', 'weight_class', 'yarn_id', 'yarn_colour_id', 'barcode', 'barcode_type'];
const CATEGORY: Record<LotType, string> = { yarn: '', tool: 'hook', supply: 'stuffing' };
const PRICE = /^\d{1,9}([.,]\d{1,2})?$/;

/** Adds a lot, or changes how one is described. Its quantity changes through the stock actions only. A description from the
 *  shared catalog (`suggestion`) only fills in a new lot's form, marked as suggested: the person checks and saves it as their own. */
export default function LotForm({ lot, type: first = 'yarn', like, barcode, suggestion, onClose, onSaved, onOpen }: {
  lot?: Lot; type?: LotType; like?: Lot; barcode?: Barcode; suggestion?: Reference; onClose: () => void; onSaved: (lot: Lot) => void; onOpen?: (id: string) => void;
}) {
  const { t } = useApp();
  const { save, busy, unsure, error, setError } = useSaving(t);
  const [type, setType] = useState<LotType>(lot?.type ?? first);
  const [unit, setUnit] = useState<Unit>(lot?.unit ?? like?.unit ?? (first === 'yarn' ? 'skein' : 'each'));
  const [quantity, setQuantity] = useState('');
  /** taken: the fields that hold a page's suggestion. Whatever a person does to a field makes it theirs, also when the value is the same. */
  const offered = lot ? undefined : suggestion?.lot;
  const [{ values, taken }, setForm] = useState<{ values: Record<string, string>; taken: string[] }>(() => ({
    taken: Object.keys(offered ?? {}).filter(key => !['type', 'barcode', 'barcode_type'].includes(key) && offered?.[key as keyof Lot]),
    values: Object.fromEntries(
      [...TEXTS, ...MEASURES, 'price', 'currency', 'category', 'hook_type', 'weight_class', 'yarn_id', 'yarn_colour_id', 'barcode_type']
        .map(key => [key, String((lot ?? (SHARED.includes(key) ? like : undefined))?.[key as keyof Lot] ?? offered?.[key as keyof Lot]
          ?? (key === 'barcode' ? barcode?.digits : key === 'barcode_type' ? barcode?.type : key === 'category' ? CATEGORY[first] : undefined) ?? '')])) }));
  /** Whose suggestion the marked fields hold: the catalog's, until a page is read. */
  const [origin, setOrigin] = useState(offered ? 'catalog' : 'page');
  const [link, setLink] = useState(lot?.product?.url ?? like?.product?.url ?? '');
  const [page, setPage] = useState<Page | null>(null);
  const [choice, setChoice] = useState<number | null>(null);
  const [picture, setPicture] = useState(lot?.picture ?? '');
  const [pagePicture, setPagePicture] = useState('');
  const [pictureNote, setPictureNote] = useState('');
  const [readingPhoto,setReadingPhoto]=useState(false);
  const photoTurn=useRef(0),alive=useRef(true);
  const touched=useRef(new Set<string>());
  useEffect(()=>{alive.current=true;return()=>{alive.current=false;photoTurn.current++;};},[]);
  const loadCatalogPhoto=(reference:Reference)=>{
    if(!reference.image_url||lot)return;
    const ticket=++photoTurn.current;setReadingPhoto(true);setPictureNote(t('loading'));
    void catalogPicture(reference).then(answer=>{
      if(alive.current&&ticket===photoTurn.current){setPicture(now=>now||answer.picture);setPictureNote(t('catalogSuggested'));}
    },()=>{if(alive.current&&ticket===photoTurn.current)setPictureNote(t('catalogImageUnavailable'));})
      .finally(()=>{if(alive.current&&ticket===photoTurn.current)setReadingPhoto(false);});
  };
  useEffect(()=>{if(suggestion)loadCatalogPhoto(suggestion);},[suggestion?.entry_id,suggestion?.revision]);
  const applyBarcode=(like?:Lot,reference?:Reference)=>{
    const source:Record<string,unknown>=reference?.lot??{...like};
    setForm(current=>{
      const filled=SHARED.filter(key=>!current.values[key]&&!touched.current.has(key)&&source[key]);
      return {values:{...current.values,...Object.fromEntries(filled.map(key=>[key,String(source[key])]))},taken:[...new Set([...current.taken,...(reference?filled:[])])]};
    });
    if(!lot&&typeof source.type==='string'&&['yarn','tool','supply'].includes(source.type)&&source.type!==type){setType(source.type as LotType);setUnit(source.type==='yarn'?'skein':'each');}
    if(reference)setOrigin('catalog');
    if(like?.picture)setPicture(now=>now||like.picture);
    if(reference)loadCatalogPhoto(reference);
  };
  const [labels, setLabels] = useState<Label[]>([]);
  const write = (changes: Record<string, string>) => {
    Object.keys(changes).forEach(key=>touched.current.add(key));
    setForm(current => ({values: { ...current.values, ...changes }, taken: current.taken.filter(key => !(key in changes)) }));
  };
  const set = (key: string) => (value: string) => write({ [key]: value });

  useEffect(() => {
    if (type === 'yarn') fetchYarns().then(setLabels, () => undefined);   // only a shortcut for what can be typed
  }, [type]);

  const chooseType = (next: LotType) => {
    setType(next);
    setUnit(next === 'yarn' ? 'skein' : 'each');
    write({ category: CATEGORY[next] });
  };

  const chooseLabel = (id: string) => {
    const label = labels.find(item => item.id === id);
    write({ yarn_id: id, yarn_colour_id: '', ...(!values.name && label ? { name: label.name } : {}) });
  };

  const said: Partial<Choice> = page && choice !== null ? page.choices[choice]! : {};
  /** Fills what is empty or what a page filled before. What a person wrote stays, and the page's word is shown next to it. */
  const choose = (next: number, from: Page) => {
    const now = from.choices[next]!;
    setChoice(next);
    setOrigin('page');
    setForm(current => {
      const open = SUGGESTED.filter(key => !current.values[key] || current.taken.includes(key));
      const filled = { ...current.values, ...Object.fromEntries(open.map(key => [key, now[key] ?? ''])) };
      if (open.includes('barcode')) filled.barcode_type = now.barcode_type ?? '';
      return { values: filled, taken: open.filter(key => now[key]) };
    });
    setPicture(current => (current === pagePicture ? '' : current));
    setPagePicture('');
  };
  const pageRead = (next: Page) => { setPage(next); setChoice(null); if (next.chosen !== null) choose(next.chosen, next); };
  const addPhoto = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    const ticket=++photoTurn.current;setReadingPhoto(false);
    setPictureNote(t('loading'));
    sendPicture(file).then(answer => { if(alive.current&&ticket===photoTurn.current){setPicture(answer.picture);setPictureNote('');} }, reason => {if(alive.current&&ticket===photoTurn.current)setPictureNote(explain(reason, t, 'pageNoAnswer'));});
  };
  /** Says that a value is only suggested, or what the page says instead. */
  const hint = (key: string) => {
    const word = said[key as keyof Choice];
    return taken.includes(key) ? t(origin === 'catalog' ? 'catalogSuggested' : 'pageSuggested') : !word || key === 'variant' || word === values[key] ? undefined : fill(t('pageSays'), { value: word });
  };
  const digits = values.barcode!.replace(/[ -]/g, '');
  const readAs = readings(digits, (values.barcode_type || undefined) as BarcodeType | undefined);
  const barcodeHint = hint('barcode') ?? (readAs.length === 1 ? TYPE_NAMES[readAs[0]!.type]
    : !readAs.length && /^(\d{8}|\d{12,13})$/.test(digits) ? t('barcodeUnusual') : undefined);

  const isHook = type === 'tool' && values.category === 'hook';
  const measures = type === 'yarn' ? ['skein_weight', 'skein_length', 'gauge_stitches', 'gauge_rows'] : isHook ? ['hook_size'] : [];
  const wrong = measures.some(key => values[key]!.trim() && !isAmount(values[key]!, 'g')) || (values.price!.trim() && !PRICE.test(values.price!.trim()))
    || Boolean(values.price!.trim()) !== Boolean(values.currency) || (!lot && quantity.trim() && !isAmount(quantity, unit, true));

  const dirty = useDirty([type, unit, quantity, values, link, picture]);

  const submit = async () => {
    const body: Record<string, unknown> = {
      category: type === 'yarn' ? '' : values.category, unit, price: plain(values.price!) || null, currency: values.currency || null,
      ...Object.fromEntries(TEXTS.map(key => [key, values[key]])),
      ...Object.fromEntries(MEASURES.map(key => [key, measures.includes(key) ? plain(values[key]!) || null : null])),
      hook_type: isHook ? values.hook_type : '', weight_class: type === 'yarn' ? values.weight_class : '',
      barcode_type: readAs.length === 1 ? readAs[0]!.type : '', picture,
      product: link.trim() ? { url: link.trim(), ...(page && choice !== null ? { draft_id: page.draft_id, choice } : {}) } : null,
      yarn_id: type === 'yarn' ? values.yarn_id || null : null, yarn_colour_id: type === 'yarn' ? values.yarn_colour_id || null : null,
    };
    const saved = await save(operation_id => (lot ? updateLot(lot.id, { ...body, version: lot.version })
      : createLot({ ...body, type, operation_id, quantity: plain(quantity) || '0' })),
    { onRefused: (reason: ApiError) => { if (reason.code !== 'stale') return false; setError(t('stashChanged')); return true; } });
    if (saved) onSaved(saved);
  };

  const text = (key: typeof TEXTS[number], label: string, more: object = {}) => (
    <Field label={t(label)} hint={key === 'barcode' ? barcodeHint : hint(key)}><input value={values[key]} maxLength={key === 'dye_lot' ? 100 : key === 'barcode' ? 64 : 200}
      onChange={event => set(key)(event.target.value)} {...more} /></Field>
  );
  const measure = (key: string, label: string) => <AmountInput label={t(label)} value={values[key]!} onChange={set(key)} t={t} hint={hint(key)} />;
  const label = labels.find(item => item.id === values.yarn_id);

  return (
    <FormDialog title={t(lot ? 'stashEdit' : 'stashAdd')} action={t('save')} t={t} busy={busy} unsure={unsure} dirty={dirty} error={error} wide
      disabled={!values.name!.trim() || Boolean(wrong) || readingPhoto} onSubmit={() => void submit()} onClose={onClose}>
      {!lot && (
        <div className="projects-filter stash-types" role="group" aria-label={t('stashType')}>
          {(['yarn', 'tool', 'supply'] as const).map(item => (
            <button type="button" key={item} aria-pressed={type === item} onClick={() => chooseType(item)}>{t(`lotType_${item}`)}</button>
          ))}
        </div>
      )}
      <BarcodeLookup value={values.barcode!} type={values.barcode_type} hint={barcodeHint} onChange={(barcode,barcode_type)=>write({barcode,barcode_type})} onAdd={applyBarcode} onOpen={onOpen}/>
      <div className="stash-form">
        <PageImport url={link} page={page} choice={choice} onUrl={url => { setLink(url); setPage(null); setChoice(null); }} onPage={pageRead}
          onChoice={next => choose(next, page!)} onPicture={name => {photoTurn.current++;setReadingPhoto(false);setPictureNote('');setPagePicture(name);setPicture(current=>current||name);}}
          onName={set('name')} onOpen={onOpen} />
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
          <Field label={t('stashWeightClass')} hint={hint('weight_class')}>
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
        {text('purchase_date', 'purchaseDate', { type: 'date' })}
        <div className="stash-wide lot-photo">
          {picture && <img src={pictureUrl(picture)} alt={t('stashPicture')} />}
          <div>
            <strong>{t('stashPicture')}</strong>
            {(pictureNote || (picture && picture === pagePicture)) && <small role="status">{pictureNote || t('pageSuggested')}</small>}
            <div className="lot-actions">
              <label className="project-button scan-file"><ImagePlus size={16} /> {t('stashPhoto')}<input type="file" accept={PHOTO_TYPES} onChange={addPhoto} /></label>
              {picture && <button type="button" className="project-button" onClick={() => {photoTurn.current++;setReadingPhoto(false);setPictureNote('');setPicture('');}}><Trash2 size={16} /> {t('stashPhotoRemove')}</button>}
            </div>
          </div>
        </div>
        <div className="stash-wide">
          <Field label={t('inventoryNotes')}><textarea rows={3} maxLength={10000} value={values.notes} onChange={event => set('notes')(event.target.value)} /></Field>
        </div>
      </div>
      <p className="project-hint">{t('stashUnknownHint')}</p>
    </FormDialog>
  );
}

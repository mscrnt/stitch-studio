/**
 * YarnUploadModal.js
 * Modal for adding or editing a yarn entry.
 * Supports image upload, all yarn fields, and edit mode.
 */

import React, { useState, useRef, useEffect } from 'react';
import { X, Upload, ImagePlus, Link, Loader } from 'lucide-react';
import { useApp } from '../utils/AppContext';
import { createInventoryItem, createYarn, updateYarn, yarnImageUrl, scrapeYarnUrl } from '../utils/api';
import CurrencyInput from './CurrencyInput';
import { explain } from '../stash/api.ts';
import { Dialog, useDirty } from './dialog.tsx';
import { isCurrent } from '../offline/visit.ts';
import BarcodeLookup from '../stash/BarcodeLookup.tsx';
import {catalogPicture} from '../stash/catalog.ts';
import {fetchFile} from '../projects/api.ts';
import './YarnUploadModal.css';

const EMPTY = {
  name: '', wool_type: '', yardage: '', needles: '',
  tension: '', origin: '', seller: '', price_per_skein: '', product_info: '',
};

export default function YarnUploadModal({ onClose, onSuccess, editYarn, allowStockQuantity = false }) {
  const { t, visit } = useApp();
  const isEdit = !!editYarn;

  const [fields, setFields]       = useState(isEdit ? { ...editYarn } : { ...EMPTY });
  const [imageFile, setImageFile] = useState(null);
  const [imagePreview, setImagePreview] = useState(isEdit && editYarn.image_path ? yarnImageUrl(editYarn.id) : null);
  const [imageObjectURL,setImageObjectURL]=useState(null);
  useEffect(()=>{if(!imageFile){setImageObjectURL(null);return;}const url=URL.createObjectURL(imageFile);setImageObjectURL(url);return()=>URL.revokeObjectURL(url);},[imageFile]);
  const [saving, setSaving]       = useState(false);
  const [error, setError]         = useState('');
  const [dragOver, setDragOver]   = useState(false);
  const [stockQuantity, setStockQuantity] = useState(0);
  const created = useRef('');
  const [barcode,setBarcode]=useState({digits:'',type:''});
  const [catalogLot,setCatalogLot]=useState(null);
  const [photoLoading,setPhotoLoading]=useState(false),[catalogNote,setCatalogNote]=useState('');
  const photoTurn=useRef(0),touched=useRef(new Set());
  useEffect(()=>()=>{photoTurn.current++;},[]);
  const fromBarcode=async(like,reference)=>{
    const source=reference?.lot??like??{};
    const lot=Object.fromEntries(['brand','colour','fibre','weight_class','skein_weight','skein_length','gauge_stitches','gauge_rows','picture'].filter(key=>source[key]).map(key=>[key,source[key]]));
    setCatalogLot(lot);
    const suggested={name:source.name,wool_type:lot.fibre,yardage:lot.skein_length?`${lot.skein_length} m`:'',
      tension:[lot.gauge_stitches&&`${t('stashGaugeStitches')}: ${lot.gauge_stitches}`,lot.gauge_rows&&`${t('stashGaugeRows')}: ${lot.gauge_rows}`].filter(Boolean).join(' / '),
      product_info:[lot.brand,reference?.line,lot.colour,lot.skein_weight&&`${lot.skein_weight} g`,reference?.product_code].filter(Boolean).join('\n')};
    setFields(now=>({...now,...Object.fromEntries(Object.entries(suggested).filter(([key,value])=>value&&!now[key]&&!touched.current.has(key)))}));
    setCatalogNote(t('catalogSuggested'));
    if(imageFile||(!reference?.image_url&&!like?.picture))return;
    const ticket=++photoTurn.current;setPhotoLoading(true);
    try{
      const photo=reference?await catalogPicture(reference):{picture:like.picture};
      const {data}=await fetchFile(`/inventory/pictures/${encodeURIComponent(photo.picture)}`);
      if(ticket===photoTurn.current&&isCurrent(visit)){
        setImageFile(new File([data],'catalog-yarn.jpg',{type:'image/jpeg'}));
        setImagePreview('catalog-yarn.jpg');
        setCatalogLot(now=>({...now,picture:photo.picture}));
      }
    }catch{if(ticket===photoTurn.current&&isCurrent(visit))setCatalogNote(t('catalogImageUnavailable'));}
    finally{if(ticket===photoTurn.current&&isCurrent(visit))setPhotoLoading(false);}
  };

  // URL import state
  const [urlInput, setUrlInput]     = useState('');
  const [urlLoading, setUrlLoading] = useState(false);
  const [urlError, setUrlError]     = useState('');
  const [urlSuccess, setUrlSuccess] = useState(false);

  const dirty = useDirty([fields, stockQuantity, urlInput, imageFile?.name,barcode]);
  const hasExistingImage = isEdit && !!editYarn.image_path && !imageFile;

  const set = (k, v) => {touched.current.add(k);setFields(f => ({ ...f, [k]: v }));};

  const handleImage = (file) => {
    if (!file) return;
    photoTurn.current++;setPhotoLoading(false);setCatalogLot(now=>now?{...now,picture:''}:now);
    if (!file.type?.startsWith('image/')) {
      setError(t('invalidImageFile'));
      return;
    }
    setImageFile(file);
    setImagePreview(file.name || 'image');
    setError('');
  };

  const onDrop = (e) => {
    e.preventDefault(); setDragOver(false);
    const f = e.dataTransfer.files[0];
    if (f && f.type.startsWith('image/')) handleImage(f);
  };

  const handleSubmit = async () => {
    if (!fields.name.trim()) { setError(t('fieldRequired').replace('{FIELD}', t('yarnName'))); return; }
    setSaving(true); setError('');
    try {
      const fd = new FormData();
      Object.entries(fields).forEach(([k, v]) => {
        if (k !== 'id' && k !== 'created_date' && k !== 'image_path' && k !== 'colour' && k !== 'colours') fd.append(k, v);
      });
      if (imageFile) fd.append('image', imageFile);
      // When only the answer about the stock is missing, the yarn exists already. Adding it again would count the stock twice.
      const result = isEdit ? await updateYarn(editYarn.id, fd) : created.current ? await updateYarn(created.current, fd) : await createYarn(fd);
      if (!isCurrent(visit)) return;
      if (!isEdit) created.current = result.id;
      let stockItem = null;
      const quantity = Math.max(0, Number(stockQuantity) || 0);
      if (!isEdit && allowStockQuantity && (quantity > 0 || barcode.digits)) {
        stockItem = await createInventoryItem({
          ...(catalogLot??{}),
          type: 'yarn',
          name: result.name,
          unit: 'skein',
          quantity: String(quantity),
          yarn_id: result.id,
          barcode:barcode.digits,barcode_type:barcode.type,
          operation_id: `label-${result.id}`,   // once per label, however often it is sent
        });
      }
      onSuccess(result, stockItem);
    } catch (e) {
      setError(explain(e, t));
    } finally {
      setSaving(false);
    }
  };

  const handleUrlImport = async () => {
    if (!urlInput.trim()) return;
    setUrlLoading(true);
    setUrlError('');
    setUrlSuccess(false);
    try {
      const data = await scrapeYarnUrl(urlInput.trim());
      // Merge scraped data into fields — only fill empty fields so user edits aren't overwritten
      setFields(prev => {
        const merged = { ...prev };
        const fieldKeys = ['name','wool_type','yardage','needles','tension','origin','seller','price_per_skein','product_info'];
        fieldKeys.forEach(key => {
          if (data[key] && !prev[key]) merged[key] = data[key];
          else if (data[key] && prev[key] === '') merged[key] = data[key];
        });
        return merged;
      });
      // If the scraper found an image URL and no image has been set yet, fetch and use it
      if (data.image_url && !imageFile) {
        try {
          const imgResp = await fetch(data.image_url);
          const blob = await imgResp.blob();
          const ext = blob.type.includes('png') ? 'png' : blob.type.includes('webp') ? 'webp' : 'jpg';
          const file = new File([blob], `yarn-import.${ext}`, { type: blob.type });
          handleImage(file);
        } catch (_) {
          // Image fetch failed silently — user can add manually
        }
      }
      setUrlSuccess(true);
    } catch (e) {
      setUrlError(t('importUrlFailed'));
    } finally {
      setUrlLoading(false);
    }
  };

  // Clipboard paste — listen anywhere in the modal while it's open
  useEffect(() => {
    const handlePaste = (e) => {
      const items = e.clipboardData?.items;
      if (!items) return;
      for (const item of items) {
        if (item.type.startsWith('image/')) {
          const file = item.getAsFile();
          if (file) { handleImage(file); break; }
        }
      }
    };
    window.addEventListener('paste', handlePaste);
    return () => window.removeEventListener('paste', handlePaste);
  }, []);

  return (
    <Dialog label={isEdit ? t('editYarn') : t('addYarn')} className="yum-modal" onClose={onClose} dirty={dirty} busy={saving}>
      {close => <>
        {/* Header */}
        <div className="yum-header">
          <h2 className="yum-title">{isEdit ? t('editYarn') : t('addYarn')}</h2>
          <button className="yum-close" onClick={close} aria-label={t('close')}><X size={20} /></button>
        </div>

        <div className="yum-body">
          {!isEdit&&<><BarcodeLookup value={barcode.digits} type={barcode.type} onChange={(digits,type)=>setBarcode({digits,type})} onAdd={(lot,reference)=>void fromBarcode(lot,reference)}/>
            {catalogNote&&<p className="yum-field-hint" role="status">{catalogNote}</p>}</>}
          {/* Image upload */}
          <label
            className={`yum-image-drop ${dragOver ? 'dragover' : ''}`}
            onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
            onDragLeave={() => setDragOver(false)}
            onDrop={onDrop}
          >
            {hasExistingImage ? (
              <img src={yarnImageUrl(editYarn.id)} alt={editYarn.name} className="yum-image-preview" />
            ) : imageObjectURL ? <img src={imageObjectURL} alt={fields.name||t('stashPicture')} className="yum-image-preview"/> : imagePreview ? (
              <div className="yum-image-placeholder">
                <ImagePlus size={32} />
                <span>{t('uploadImage')}</span>
                <span className="yum-image-hint">{imagePreview}</span>
              </div>
            ) : (
              <div className="yum-image-placeholder">
                <ImagePlus size={32} />
                <span>{t('uploadImage')}</span>
                <span className="yum-image-hint">{t('imageUploadHint')}</span>
              </div>
            )}
            {imagePreview && (
              <div className="yum-image-overlay">
                <Upload size={18} />
                <span>{t('changeImage')}</span>
              </div>
            )}
            <input
              type="file" accept="image/*" className="unseen" aria-label={t(imagePreview ? 'changeImage' : 'uploadImage')}
              onChange={(e) => handleImage(e.target.files[0])}
            />
          </label>

          {/* URL Import */}
          {!isEdit && (
            <div className="yum-url-import">
              <div className="yum-url-row">
                <div className="yum-url-input-wrap">
                  <Link size={15} className="yum-url-icon" />
                  <input
                    type="url"
                    className="yum-url-input"
                    placeholder={t('importFromUrl')}
                    aria-label={t('importFromUrl')}
                    value={urlInput}
                    onChange={e => { setUrlInput(e.target.value); setUrlSuccess(false); setUrlError(''); }}
                    onKeyDown={e => e.key === 'Enter' && handleUrlImport()}
                  />
                </div>
                <button
                  className="yum-url-btn"
                  onClick={handleUrlImport}
                  disabled={urlLoading || !urlInput.trim()}
                >
                  {urlLoading ? <Loader size={15} className="spin" /> : t('importBtn')}
                </button>
              </div>
              {urlError   && <p className="yum-url-msg error">{urlError}</p>}
              {urlSuccess && <p className="yum-url-msg success">{imagePreview ? t('importSuccessWithImage') : t('importSuccess')}</p>}
            </div>
          )}

          {/* Fields */}
          <div className="yum-fields">
            <div className="yum-row">
              <Field label={t('yarnName')} required>
                <input
                  type="text" value={fields.name} placeholder={t('yarnName')}
                  onChange={(e) => set('name', e.target.value)}
                  className="yum-input"
                />
              </Field>
            </div>

            <Field label={t('woolType')}>
              <input
                type="text" value={fields.wool_type}
                placeholder={t('woolTypePlaceholder')}
                onChange={(e) => set('wool_type', e.target.value)}
                className="yum-input"
              />
            </Field>

            <div className="yum-row">
              <Field label={t('yardage')}>
                <input
                  type="text" value={fields.yardage}
                  placeholder={t('yardagePlaceholder')}
                  onChange={(e) => set('yardage', e.target.value)}
                  className="yum-input"
                />
              </Field>
              <Field label={t('needles')}>
                <input
                  type="text" value={fields.needles}
                  placeholder={t('needlesPlaceholder')}
                  onChange={(e) => set('needles', e.target.value)}
                  className="yum-input"
                />
              </Field>
            </div>

            <div className="yum-row">
              <Field label={t('tension')}>
                <input
                  type="text" value={fields.tension}
                  placeholder={t('tensionPlaceholder')}
                  onChange={(e) => set('tension', e.target.value)}
                  className="yum-input"
                />
              </Field>
              <Field label={t('origin')}>
                <input
                  type="text" value={fields.origin}
                  placeholder={t('originPlaceholder')}
                  onChange={(e) => set('origin', e.target.value)}
                  className="yum-input"
                />
              </Field>
            </div>

            <div className="yum-row">
              <Field label={t('seller')}>
                <input
                  type="text" value={fields.seller}
                  placeholder={t('sellerPlaceholder')}
                  onChange={(e) => set('seller', e.target.value)}
                  className="yum-input"
                />
              </Field>
              <Field label={t('pricePerSkein')}>
                <CurrencyInput
                  value={fields.price_per_skein}
                  onChange={val => set('price_per_skein', val)}
                />
              </Field>
            </div>

            <Field label={t('productInfo')}>
              <textarea
                value={fields.product_info}
                placeholder={t('productInfoPlaceholder')}
                onChange={(e) => set('product_info', e.target.value)}
                className="yum-textarea"
                rows={5}
              />
            </Field>

            {!isEdit && allowStockQuantity && (
              <Field label={t('initialStockQuantity')}>
                <input
                  type="number"
                  min="0"
                  value={stockQuantity}
                  onChange={(e) => setStockQuantity(Math.max(0, parseInt(e.target.value, 10) || 0))}
                  className="yum-input"
                />
                <p className="yum-field-hint">{t('initialStockQuantityHint')}</p>
              </Field>
            )}
          </div>
        </div>

        {error && <p className="yum-error" role="alert">{error}</p>}

        <div className="yum-footer">
          <button className="yum-btn-cancel" onClick={close} disabled={saving}>
            {t('cancel')}
          </button>
          <button className="yum-btn-save" onClick={handleSubmit} disabled={saving||photoLoading}>
            {saving ? '…' : isEdit ? t('save') : t('addYarn')}
          </button>
        </div>
      </>}
    </Dialog>
  );
}

function Field({ label, required, children }) {
  return (
    <label className="yum-field">
      <span className="yum-label">
        {label}{required && <span className="yum-required">*</span>}
      </span>
      {children}
    </label>
  );
}

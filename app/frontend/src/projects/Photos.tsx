/** Progress photos. Adding one needs the server, and until it has answered nothing here says that a photo is saved. */
import { useEffect, useState, useSyncExternalStore } from 'react';
import { Camera, HardDriveDownload, ImageOff, Plus, X } from 'lucide-react';
import { Dialog, useDirty, useQuestions } from '../components/dialog.tsx';
import { cancelPhotos, dropPhotos, keepPhotos, usePhoto, usePhotoCopies } from '../offline/keep.ts';
import { megabytes, useStatus } from '../offline/Offline.tsx';
import { useSaving } from '../stash/api.ts';
import { Field, FormDialog, PHOTO_TYPES } from '../stash/parts.tsx';
import { ApiError, addPhoto, changePhoto, removePhoto } from './api.ts';
import { useApp } from './app.ts';
import type { RecordSync } from './records.ts';
import { fill, formatDate, localField } from './text.ts';
import type { Photo, Records } from './types.ts';

const FIRST = 24;
const LARGEST = 20 * 1024 * 1024;
const ERRORS = ['unreadable_photo', 'photo_too_large', 'too_many_photos', 'stale', 'photo_not_found'];
const day = (time: number) => localField(new Date(time).toISOString()).slice(0, 10);

function explain(error: ApiError): string {
  const code = error.status === 413 ? 'photo_too_large' : error.code;
  return ERRORS.includes(code) ? `photoError_${code}` : 'projectActionFailed';
}

export function PhotoImage({ projectId, photo, side }: { projectId: string; photo: Photo; side: 'full' | 'small' }) {
  const { t } = useApp();
  const { source, missing } = usePhoto(projectId, photo, side);
  if (missing) return <span className="photo-missing"><ImageOff size={22} /> {t('photoNotHere')}</span>;
  return source ? <img src={source} alt={photo.caption || t('photoNoCaption')} /> : <span className="photo-missing" aria-hidden="true" />;
}

/** For a new photo and for the words of one that is there. After a failure the photo stays in the form, and trying again never adds it twice. */
function PhotoForm({ projectId, photo, onSaved, onClose }: { projectId: string; photo?: Photo; onSaved: (records: Records) => void; onClose: () => void }) {
  const { t } = useApp();
  const { save, busy, unsure, error, setError } = useSaving(t);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState('');
  const [caption, setCaption] = useState(photo?.caption ?? '');
  const [date, setDate] = useState(photo ? photo.taken_on : day(Date.now()));
  const dirty = useDirty([file?.name, caption, date]);
  useEffect(() => {
    if (!file) return undefined;
    const address = URL.createObjectURL(file);
    setPreview(address);
    return () => URL.revokeObjectURL(address);
  }, [file]);
  const choose = (next: File | undefined) => {
    if (!next) return;
    if (next.size > LARGEST) { setError(t('photoError_photo_too_large')); return; }
    setError('');
    setFile(next);
    if (!photo && next.lastModified) setDate(day(Math.min(next.lastModified, Date.now())));
  };
  const submit = async () => {
    const saved = await save(id => (photo ? changePhoto(projectId, photo, { op_id: id, caption: caption.trim(), taken_on: date }) : addPhoto(projectId, id, file!, caption.trim(), date)),
      { onRefused: reason => { setError(t(explain(reason))); return true; } });
    if (saved) { onSaved(saved); onClose(); }
  };
  return (
    <FormDialog title={t(photo ? 'photoEdit' : 'photoAdd')} action={t(busy ? 'photoSaving' : photo ? 'save' : 'photoSave')} t={t} busy={busy} unsure={unsure} dirty={dirty || unsure}
      error={unsure ? t(photo ? 'stockUnsure' : 'photoUnsure') : error} disabled={!photo && !file} onSubmit={() => void submit()} onClose={onClose}>
      {!photo && <>
        <p className="project-hint">{t('photoOnline')}</p>
        <label className="project-button scan-file"><Camera size={16} /> {t(file ? 'photoOther' : 'photoChoose')}<input type="file" accept={PHOTO_TYPES} onChange={event => choose(event.target.files?.[0])} /></label>
        {file && <img className="photo-preview" src={preview} alt={file.name} />}
      </>}
      <Field label={t('photoCaption')}><input value={caption} maxLength={500} onChange={event => setCaption(event.target.value)} /></Field>
      <Field label={t('photoTaken')}><input type="date" value={date} onChange={event => setDate(event.target.value)} /></Field>
      {!photo && <p className="project-hint">{t('photoPrivacy')}</p>}
    </FormDialog>
  );
}

function PhotoView({ projectId, photo, onSaved, onClose }: { projectId: string; photo: Photo; onSaved: (records: Records) => void; onClose: () => void }) {
  const { t, language } = useApp();
  const { ask } = useQuestions();
  const { online } = useStatus();
  const { save, busy, error } = useSaving(t);
  const [editing, setEditing] = useState(false);
  const remove = async () => {
    if (!await ask({ text: t('photoRemoveConfirm'), confirm: t('remove'), danger: true })) return;
    const left = await save(() => removePhoto(projectId, photo.id));
    if (left) { onSaved(left); onClose(); }
  };
  return (
    <Dialog label={photo.caption || t('photoNoCaption')} className="project-dialog photo-dialog" onClose={onClose} busy={busy}>
      {close => <>
        <header><h2>{photo.caption || t('photoNoCaption')}</h2><button type="button" className="project-icon-button" onClick={close} aria-label={t('close')}><X size={20} /></button></header>
        <div className="project-dialog-body">
          <PhotoImage projectId={projectId} photo={photo} side="full" />
          {photo.taken_on && <p className="project-hint">{formatDate(`${photo.taken_on}T12:00:00`, language)}</p>}
          {error && <p className="project-error" role="alert">{error}</p>}
        </div>
        <footer>
          <button type="button" className="project-button" disabled={busy || !online} title={online ? undefined : t('needsConnection')} onClick={() => void remove()}>{t('remove')}</button>
          <button type="button" className="project-button" disabled={busy || !online} title={online ? undefined : t('needsConnection')} onClick={() => setEditing(true)}>{t('edit')}</button>
          <button type="button" className="project-button project-button--main" onClick={close}>{t('close')}</button>
        </footer>
        {editing && <PhotoForm projectId={projectId} photo={photo} onSaved={onSaved} onClose={() => setEditing(false)} />}
      </>}
    </Dialog>
  );
}

/** Which photos are on this device. A count of files that were checked, not a promise. */
function Copies({ projectId, photos }: { projectId: string; photos: Photo[] }) {
  const { t } = useApp();
  const { online } = useStatus();
  const copies = usePhotoCopies(projectId, photos);
  if (!photos.length || !copies) return null;
  const { project, wanted, kept, bytes, busy, reason } = copies;
  if (!project) return <p className="project-hint">{t('photosKeepProject')}</p>;
  const missing = photos.length - kept;
  return (
    <div className="photo-copies" data-photos-kept={`${kept}/${photos.length}`}>
      <p role="status"><HardDriveDownload size={16} /> {wanted ? fill(t('photosKept'), { kept, total: photos.length }) : t('photosNotKept')}</p>
      {reason && <p className="project-error" role="alert">{t(`keepFail_${reason}`)}</p>}
      <div className="record-buttons">
        {busy ? <button type="button" className="project-button" onClick={() => cancelPhotos(projectId)}>{t('keepCancel')}</button>
          : missing > 0 && <button type="button" className="project-button" disabled={!online} title={online ? undefined : t('needsConnection')} onClick={() => void keepPhotos(projectId)}>
            {fill(t(wanted ? 'photosKeepMissing' : 'photosKeep'), { n: missing, size: megabytes(bytes) })}</button>}
        {wanted && !busy && <button type="button" className="project-button" onClick={() => void dropPhotos(projectId)}>{t('photosDrop')}</button>}
      </div>
    </div>
  );
}

export default function Photos({ projectId, sync }: { projectId: string; sync: RecordSync }) {
  const { t, language } = useApp();
  const { online } = useStatus();
  const { records } = useSyncExternalStore(sync.subscribe, sync.view);
  const [adding, setAdding] = useState(false);
  const [shown, setShown] = useState('');
  const [most, setMost] = useState(FIRST);
  const photos = records?.photos ?? [];
  const open = photos.find(photo => photo.id === shown);
  return (
    <section className="record-section" aria-label={t('photosTitle')}>
      <h3><Camera size={18} /> {t('photosTitle')}{photos.length > 0 && ` (${photos.length})`}</h3>
      {photos.length === 0 && <p className="project-hint">{t('photosNone')}</p>}
      <ul className="photo-grid">
        {photos.slice(0, most).map(photo => (
          <li key={photo.id} data-photo={photo.id}>
            <button type="button" onClick={() => setShown(photo.id)}><PhotoImage projectId={projectId} photo={photo} side="small" />
              <span>{photo.caption}{photo.taken_on && <small>{formatDate(`${photo.taken_on}T12:00:00`, language)}</small>}</span></button>
          </li>
        ))}
      </ul>
      {photos.length > most && <button type="button" className="project-button" onClick={() => setMost(most + FIRST)}>{t('photosMore')}</button>}
      <button type="button" className="project-button" disabled={!online} onClick={() => setAdding(true)}><Plus size={16} /> {t('photoAdd')}</button>
      {!online && <p className="project-hint">{t('photoOnline')}</p>}
      <Copies projectId={projectId} photos={photos} />
      {adding && <PhotoForm projectId={projectId} onSaved={sync.confirmed} onClose={() => setAdding(false)} />}
      {open && <PhotoView projectId={projectId} photo={open} onSaved={sync.confirmed} onClose={() => setShown('')} />}
    </section>
  );
}

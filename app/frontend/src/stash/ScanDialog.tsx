import { useCallback, useEffect, useRef, useState, type ChangeEvent } from 'react';
import { Camera, ImagePlus } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { TYPE_NAMES, productNumber, readings, type Barcode } from './barcode.ts';
import { barcodeReader, pixels, readPhoto } from './decoder.ts';
import { Field, FormDialog, PHOTO_TYPES } from './parts.tsx';

type Problem = 'insecure' | 'unsupported' | 'denied' | 'none' | 'busy' | 'reader';
type State = 'starting' | 'scanning' | 'paused' | 'photo' | 'done' | Problem;
const PAUSE = 120;   // ms between two camera pictures: quick enough for a hand, and easy on the battery

function cameraProblem(reason: unknown): Problem {
  const name = reason instanceof Error ? reason.name : '';
  return name === 'NotAllowedError' || name === 'SecurityError' ? 'denied' : name === 'NotFoundError' || name === 'OverconstrainedError' ? 'none' : 'busy';
}

/**
 * Reads one barcode: with the camera, from a photo or typed in. It answers once and then the camera is off.
 * The camera is also switched off when the dialog closes and when the page goes to the background.
 */
export default function ScanDialog({ onFound, onClose }: { onFound: (barcode: Barcode) => void; onClose: () => void }) {
  const { t } = useApp();
  const [state, setState] = useState<State>('starting');
  const [choices, setChoices] = useState<Barcode[]>([]);
  const [message, setMessage] = useState('');
  const [typed, setTyped] = useState('');
  const video = useRef<HTMLVideoElement>(null);
  const camera = useRef<MediaStream | null>(null);
  const turn = useRef(0);   // whatever belongs to an earlier turn has no effect any more
  const answered = useRef(false);
  const answer = useRef(onFound);
  answer.current = onFound;

  const stop = useCallback(() => {
    turn.current += 1;
    camera.current?.getTracks().forEach(track => track.stop());
    camera.current = null;
    if (video.current) video.current.srcObject = null;
  }, []);

  const accept = useCallback((found: Barcode[]) => {
    if (answered.current) return;
    stop();
    setState('done');
    if (found.length > 1) { setChoices(found); return; }
    answered.current = true;
    answer.current(found[0]!);
  }, [stop]);

  const start = useCallback(async () => {
    stop();
    const mine = turn.current;
    const current = () => mine === turn.current;
    setChoices([]);
    setMessage('');
    if (!navigator.mediaDevices?.getUserMedia) { setState(window.isSecureContext ? 'unsupported' : 'insecure'); return; }
    setState('starting');
    const reading = barcodeReader();
    reading.catch(() => undefined);   // looked at below, once the camera has answered
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } } });
    } catch (reason) {
      if (current()) setState(cameraProblem(reason));
      return;
    }
    // Closed while the browser was still asking for permission.
    if (!current() || !video.current) { stream.getTracks().forEach(track => track.stop()); return; }
    camera.current = stream;
    if (document.hidden) { stop(); setState('paused'); return; }   // allowed, but by now nobody is looking
    stream.getVideoTracks()[0]?.addEventListener('ended', () => { if (current()) { stop(); setState('busy'); } });
    video.current.srcObject = stream;
    await video.current.play().catch(() => undefined);
    const reader = await reading.catch(() => null);
    if (!current()) return;
    if (!reader) { stop(); setState('reader'); return; }
    setState('scanning');
    let before = '';
    while (current()) {
      const image = video.current && pixels(video.current, 1280);
      const found = image ? await reader(image).catch(() => []) : [];
      if (!current()) return;
      // The same answer twice in a row, so that one bad picture of a moving hand is not enough.
      const seen = found.map(productNumber).sort().join();
      if (seen && seen === before) { accept(found); return; }
      before = seen;
      await new Promise(resolve => { setTimeout(resolve, PAUSE); });
    }
  }, [accept, stop]);

  useEffect(() => {
    void start();
    const leave = () => { if (document.hidden && camera.current) { stop(); setState('paused'); } };
    document.addEventListener('visibilitychange', leave);
    window.addEventListener('pagehide', stop);
    return () => { document.removeEventListener('visibilitychange', leave); window.removeEventListener('pagehide', stop); stop(); };
  }, [start, stop]);

  const photo = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    stop();
    const mine = turn.current;
    setChoices([]);
    setMessage('');
    setState('photo');
    const found = await readPhoto(file).catch(() => null);
    if (mine !== turn.current) return;
    if (found?.length) accept(found);
    else { setState('paused'); setMessage(t(found ? 'scanPhotoNothing' : 'scanPhotoFailed')); }
  };

  const takeTyped = () => {
    const found = readings(typed);
    if (found.length) accept(found); else setMessage(t('scanTypedWrong'));
  };

  const live = state === 'starting' || state === 'scanning';
  const problem = !live && state !== 'photo' && state !== 'done' && state !== 'paused';
  return (
    <FormDialog title={t('scanTitle')} action={t('scanUse')} t={t} dirty={Boolean(typed.trim())} disabled={!typed.trim()} onSubmit={takeTyped} onClose={onClose}>
      <div className="scan-view" hidden={!live}>
        <video ref={video} muted playsInline aria-label={t('scanPicture')} />
        <span className="scan-frame" aria-hidden="true" />
      </div>
      <p className={problem ? 'project-note' : 'project-hint'} role="status" data-scan={state}>{t(`scan_${state}`)}</p>
      {message && <p className="project-error" role="alert">{message}</p>}
      {choices.length > 0 && (
        <div className="project-question">
          <p>{t('scanSeveral')}</p>
          <div>{choices.map(item => (
            <button type="button" className="project-button" key={item.type + item.digits} onClick={() => accept([item])}>{item.digits} ({TYPE_NAMES[item.type]})</button>
          ))}</div>
        </div>
      )}
      <div className="lot-actions">
        {!live && state !== 'photo' && state !== 'insecure' && state !== 'unsupported' && (
          <button type="button" className="project-button" onClick={() => void start()}><Camera size={16} /> {t('scanCamera')}</button>
        )}
        <label className="project-button scan-file"><ImagePlus size={16} /> {t('scanPhoto')}
          <input type="file" accept={PHOTO_TYPES} onChange={event => void photo(event)} /></label>
      </div>
      <Field label={t('scanType')} hint={t('scanTypeHint')}>
        <input inputMode="numeric" autoComplete="off" maxLength={20} value={typed} onChange={event => { setTyped(event.target.value); setMessage(''); }} />
      </Field>
      <p className="project-hint">{t('scanPrivate')}</p>
    </FormDialog>
  );
}

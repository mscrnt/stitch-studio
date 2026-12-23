/** ST-165: a Ravelry pattern's details, in a dialog of this app, asked for only when somebody opens it. One request,
 * for this one pattern; an answer that comes after the dialog closed, or for another pattern or sign-in, is dropped.
 * The description is plain text, and the photos are shown, only for a member who asked with their own Ravelry
 * connection: each photo is asked of this server by its number (app/backend/app/ravelry/service.py photo), never of
 * Ravelry, and is gone when the dialog closes. Ravelry's own words are never shown for what went wrong (errors.ts). */
import { createContext, useContext, useEffect, useRef, useState } from 'react';
import { ExternalLink } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { ApiError, fetchPicture, request } from '../projects/api.ts';
import { fill } from '../projects/text.ts';
import { isCurrent } from '../offline/visit.ts';
import { FormDialog } from '../stash/parts.tsx';
import { craftOf, day, listedPrice } from './discovery.ts';
import { errorText } from './errors.ts';
import { patternAnswered, type PatternAnswer, type PatternDetails as Details } from './patternAnswer.ts';
import { connectionsWanted } from './returned.ts';

/** What a card shows before the details come: enough for the dialog's title and its way to Ravelry. */
export interface Opening { id: number; name: string; url: string }

/** A page that shows Ravelry patterns with their details puts the way to open them here (Social and its Trending). */
export const OpenRavelryDetails = createContext<((pattern: Opening) => void) | null>(null);
export const useOpenRavelryDetails = () => useContext(OpenRavelryDetails);

type Look = { state: 'loading' } | { state: 'shown'; answer: PatternAnswer } | { state: 'failed'; error: unknown };

export function RavelryPatternDialog({ pattern, onClose }: { pattern: Opening; onClose: () => void }) {
  const { t, language, visit } = useApp();
  const [look, setLook] = useState<Look>({ state: 'loading' });
  const turn = useRef(0);
  const ask = () => {
    const mine = ++turn.current;
    setLook({ state: 'loading' });
    request<unknown>('GET', `/integrations/ravelry/patterns/${pattern.id}`).then(answer => {
      if (mine !== turn.current || !isCurrent(visit)) return;
      const found = patternAnswered(answer, pattern.id);
      setLook(found ? { state: 'shown', answer: found } : { state: 'failed', error: new ApiError(409, 'ravelry_response_invalid', '') });
    }, error => { if (mine === turn.current && isCurrent(visit)) setLook({ state: 'failed', error }); });
  };
  useEffect(() => { ask(); return () => { turn.current += 1; }; }, [pattern.id]);   // closed or another pattern: drop it
  const code = look.state === 'failed' && look.error instanceof ApiError ? look.error.code : '';
  const shown = look.state === 'shown' ? look.answer.pattern : null;
  return (
    <FormDialog title={shown?.name ?? pattern.name} t={t} onClose={onClose} wide className="ravelry-details"
      footer={<a className="project-button" href={shown?.url ?? pattern.url} target="_blank" rel="noreferrer" data-ravelry-details-open
        aria-label={fill(t('ravelryOpenNamed'), { name: shown?.name ?? pattern.name })}>{t('ravelryOpen')}<ExternalLink size={16} aria-hidden="true" /></a>}>
      <div data-ravelry-details={pattern.id} data-state={look.state}>
        {look.state === 'loading' && <p className="loading-line" role="status">{t('ravelryDetailsLoading')}</p>}
        {look.state === 'failed' && (
          <div className="ravelry-details-problem" role="alert" data-ravelry-details-problem={code || 'unavailable'}>
            <p className="project-hint">{code === 'ravelry_pattern_missing' ? t('ravelryDetailsMissing') : errorText(t, look.error)}</p>
            {code === 'ravelry_reconnect'
              ? <button type="button" className="project-button" onClick={() => { connectionsWanted.set({ at: Date.now(), visit }); onClose(); }}>{t('ravelryReconnect')}</button>
              : code !== 'ravelry_pattern_missing' && code !== 'ravelry_not_connected'
                && <button type="button" className="project-button" onClick={ask} data-ravelry-details-retry>{t('saveRetryNow')}</button>}
          </div>
        )}
        {shown && look.state === 'shown' && <Shown pattern={shown} source={look.answer.source} language={language} />}
      </div>
    </FormDialog>
  );
}

function Shown({ pattern, source, language }: { pattern: Details; source: PatternAnswer['source']; language: string }) {
  const { t } = useApp();
  const craft = craftOf(pattern.craft);
  const price = pattern.free === true ? t('ravelryFree') : listedPrice(pattern, language);
  const size = pattern.gauge_divisor ? t(`ravelryGaugeOver${pattern.gauge_divisor}`) : '';
  const gauge = pattern.gauge
    ? fill(t(pattern.row_gauge ? (size ? 'ravelryGaugeBothOver' : 'ravelryGaugeBoth') : (size ? 'ravelryGaugeStitchesOver' : 'ravelryGaugeStitches')),
      { stitches: pattern.gauge, rows: pattern.row_gauge, size })
    : '';
  const yardage = pattern.yardage
    ? fill(t(pattern.yardage_max && pattern.yardage_max > pattern.yardage ? 'ravelryYardageRange' : 'ravelryYardage'),
      { least: pattern.yardage.toLocaleString(language), most: (pattern.yardage_max ?? 0).toLocaleString(language) })
    : '';
  const facts: [string, string, string][] = [
    ['designer', t('ravelryDetailsDesigner'), pattern.credit],
    ['craft', t('ravelryDetailsCraft'), craft ? t(`craft_${craft}`) : ''],
    ['published', t('ravelryDetailsPublished'), pattern.published ? day(pattern.published, language) : ''],
    ['price', t('ravelryDetailsPrice'), price],
    ['weight', t('ravelryDetailsWeight'), pattern.weight],
    ['gauge', t('ravelryDetailsGauge'), [gauge, pattern.gauge_pattern].filter(Boolean).join(', ')],
    ['yardage', t('ravelryDetailsYardage'), yardage],
    ['sizes', t('ravelryDetailsSizes'), pattern.sizes],
    ['favourites', t('ravelryDetailsFavourites'), pattern.favorites !== null ? pattern.favorites.toLocaleString(language) : ''],
  ];
  return <>
    {pattern.photos.length > 0 && (
      <ul className="ravelry-photos" data-ravelry-photos>
        {pattern.photos.map((photo, index) => <Photo key={photo.id} pattern={pattern} photo={photo} index={index} />)}
      </ul>
    )}
    <dl className="ravelry-facts">
      {facts.filter(([, , value]) => value).map(([key, label, value]) => (
        <div key={key} data-fact={key}><dt>{label}</dt><dd>{value}</dd></div>
      ))}
    </dl>
    {pattern.description.length > 0 && (
      <section className="ravelry-about" data-ravelry-description>
        <h3>{t('ravelryDetailsAbout')}</h3>
        {pattern.description.map((part, index) => <p key={index}>{part}</p>)}
      </section>
    )}
    {source === 'app' && <p className="project-hint" data-ravelry-details-more>{t('ravelryDetailsConnectForMore')}</p>}
    <p className="project-hint ravelry-details-note">{t('ravelryAttribution')}</p>
  </>;
}

/** One photo, asked of this server and shown from this browser's memory alone, for as long as the dialog is open. */
function Photo({ pattern, photo, index }: { pattern: Details; photo: Details['photos'][number]; index: number }) {
  const { t } = useApp();
  const [shown, setShown] = useState<string | 'failed' | null>(null);
  useEffect(() => {
    let open = true;
    let made = '';
    fetchPicture(`/integrations/ravelry/patterns/${pattern.id}/photos/${photo.id}`, 'x-content-type-options').then(({ data }) => {
      if (!open) return;
      if (data.type !== 'image/jpeg' && data.type !== 'image/png') { setShown('failed'); return; }
      made = URL.createObjectURL(data);
      setShown(made);
    }, () => { if (open) setShown('failed'); });
    return () => { open = false; if (made) URL.revokeObjectURL(made); };
  }, [pattern.id, photo.id]);
  const name = fill(t('ravelryPhotoOf'), { number: index + 1, name: pattern.name });
  return (
    <li data-ravelry-photo={photo.id} data-state={shown === null ? 'loading' : shown === 'failed' ? 'failed' : 'shown'}>
      <figure>
        {shown === null && <div className="ravelry-photo-wait" role="img" aria-label={name} aria-busy="true" />}
        {shown === 'failed' && <div className="ravelry-photo-wait ravelry-photo-failed" role="img" aria-label={name}><span>{t('ravelryPhotoUnavailable')}</span></div>}
        {shown && shown !== 'failed' && <img src={shown} alt={name} decoding="async" />}
        {photo.credit && <figcaption>{fill(t('ravelryPhotoBy'), { credit: photo.credit })}</figcaption>}
      </figure>
    </li>
  );
}

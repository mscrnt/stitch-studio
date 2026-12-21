/** Writing a post: words, chosen pictures and, every time, who it is for. Nothing is posted before "Post" is pressed, and a
 * picture that was sent waits on the server for a day, for its sender only, until then.
 * `from`: one's own post, to publish anew for a wider audience. Its pictures and words come along; its comments and likes do not. */
import { useEffect, useRef, useState } from 'react';
import { ImagePlus, Images, X } from 'lucide-react';
import { newId } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { FormDialog } from '../stash/parts.tsx';
import {
  AUDIENCES, explain, follows as listFollows, forgetPicture, isUnsure, mediaAddress, projectPhotoAddress, projectPhotos, publish, uploadPicture, waitingAddress,
  previewPatterns,type PostPattern,type PatternChoice,type Audience, type Full, type Mine, type Person, type ProjectPhoto, type Source,
} from './api.ts';
import { AudienceBadge } from './parts.tsx';
import { named } from './api.ts';

interface Chosen { key: string; source: Source; address: string; alt: string }

export default function Composer({ me, from, onPosted, onClose,patternChoices,patternTitles }: { me: Mine; from?: Full; onPosted: (post: Full) => void; onClose: () => void;patternChoices?:PatternChoice[];patternTitles?:string[] }) {
  const { t } = useApp();
  const limits = me.limits;
  const [audience, setAudience] = useState<Audience | ''>('');
  const [body, setBody] = useState(from?.body ?? '');
  const [pictures, setPictures] = useState<Chosen[]>(from?.media.map(item => ({ key: item.id, source: { post_media: item.id }, address: mediaAddress(item.id, 'small'), alt: item.alt })) ?? []);
  const [people, setPeople] = useState<Person[] | null>(null);
  // Made anew for more chosen people: those it was for are chosen already, and at least one more has to be.
  const before = from?.audience === 'selected' ? (from.people ?? []).map(item => item.id) : [];
  const [chosen, setChosen] = useState<string[]>(before);
  const [photos, setPhotos] = useState<ProjectPhoto[] | null>(null);
  const [picking, setPicking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [sending, setSending] = useState(0);
  const [unsure, setUnsure] = useState(false);
  const [error, setError] = useState('');
  const operation = useRef(newId());
  const selectedPatterns=patternChoices??from?.patterns?.map(item=>({post_pattern:item.id}))??[];
  const titles=patternTitles??from?.patterns?.map(item=>item.title)??[];
  const [patternPreview,setPatternPreview]=useState<{preview:string;patterns:PostPattern[]}|null>(null);
  const file = useRef<HTMLInputElement>(null);
  useEffect(() => {
    listFollows().then(found => {
      const seen = new Map<string, Person>((from?.people ?? []).map(item => [item.id, item]));
      for (const item of [...found.followers, ...found.following.filter(row => row.state === 'approved')]) seen.set(item.person.id, item.person);
      setPeople([...seen.values()].sort((a, b) => named(a).localeCompare(named(b))));
    }, () => setPeople([]));
  }, []);
  // A new post for more people: more chosen people, or a wider kind of audience. Never the old post in place.
  const wider: Audience[] = !from ? AUDIENCES : from.audience === 'selected' ? ['selected', 'followers', 'public'] : AUDIENCES.slice(AUDIENCES.indexOf(from.audience) + 1);
  const more = audience !== 'selected' || !from || from.audience !== 'selected' || chosen.some(id => !before.includes(id));
  const changed = () => { operation.current = newId(); setUnsure(false);setPatternPreview(null); };   // another post than the one that may have been sent

  const add = async (files: FileList | null) => {
    if (!files) return;
    for (const one of Array.from(files).slice(0, limits.pictures - pictures.length)) {
      setSending(count => count + 1);
      setError('');
      try {
        const waiting = await uploadPicture(one, newId());
        setPictures(now => [...now, { key: waiting.id, source: { upload: waiting.id }, address: waitingAddress(waiting.id), alt: '' }]);
        changed();
      } catch (problem) { setError(explain(problem, t)); }
      setSending(count => count - 1);
    }
  };
  const take = (photo: ProjectPhoto) => {
    setPictures(now => [...now, { key: `${photo.project_id}/${photo.photo_id}`, source: { project_photo: [photo.project_id, photo.photo_id] }, address: projectPhotoAddress(photo), alt: '' }]);
    changed();
    setPicking(false);
  };
  const drop = (item: Chosen) => {
    setPictures(now => now.filter(other => other.key !== item.key));
    changed();
    if ('upload' in item.source) void forgetPicture(item.source.upload).catch(() => undefined);   // it would go by itself after a day
  };
  const submit = async () => {
    if (!audience) return;
    setBusy(true);
    setError('');
    try {
      if(selectedPatterns.length&&!patternPreview){setPatternPreview(await previewPatterns(selectedPatterns,audience,audience==='selected'?chosen:undefined));setBusy(false);return;}
      const made = await publish({ op_id: operation.current, audience, ...(audience === 'selected' ? { people: chosen } : {}), body: body.trim(),
        pictures: pictures.map(item => ({ ...item.source, alt: item.alt.trim() })), ...(from ? { broadened_from: from.id } : {}),
        ...(selectedPatterns.length?{patterns:selectedPatterns,pattern_preview:patternPreview!.preview}:{}) });
      onPosted(made);
      onClose();
    } catch (problem) {
      setUnsure(isUnsure(problem));
      setError(explain(problem, t));
    }
    setBusy(false);
  };
  const ready = audience && (body.trim() || pictures.length||selectedPatterns.length) && (audience !== 'selected' || chosen.length) && more && !sending;
  return (
    <FormDialog title={t(from ? 'socialWiden' : 'socialNewPost')} action={t(selectedPatterns.length&&!patternPreview?'preview':'socialPublish')} t={t} wide busy={busy} unsure={unsure} error={error}
      dirty={Boolean(body.trim() || pictures.length) && !from} disabled={!ready} onSubmit={() => void submit()} onClose={onClose}>
      {from && <p className="project-note" data-widen-note>{t('socialWidenText')}</p>}
      {titles.length>0&&<section data-post-pattern-preview><p>{t('postPatternAudienceHint')}</p>
        <ul>{titles.map((title,i)=><li key={i}>{title}</li>)}</ul>
        {patternPreview&&<><p>{t('postPatternPreviewReady')}</p>{patternPreview.patterns.map((pattern,i)=><div key={i}><strong>{pattern.title}</strong>
          <ul>{pattern.files.map(file=><li key={file.id}>{file.filename}</li>)}</ul></div>)}</>}
      </section>}
      <fieldset className="social-choice" data-audience-choice>
        <legend>{t('socialAudience')}</legend>
        {wider.map(value => (
          <label key={value}>
            <input type="radio" name="audience" value={value} checked={audience === value} onChange={() => { setAudience(value); changed(); }} />
            {' '}{t(`socialAudience_${value}`)}<span className="project-hint">{t(`socialAudienceText_${value}`)}</span>
          </label>
        ))}
      </fieldset>
      {audience === 'selected' && (
        <fieldset className="social-choice" data-people>
          <legend>{t('socialChoosePeople')}</legend>
          {from?.audience === 'selected' && <p className="project-hint" data-add-people>{t('socialWidenAddPeople')}</p>}
          {people?.length ? people.map(item => (
            <label key={item.id}><input type="checkbox" checked={chosen.includes(item.id)}
              onChange={event => { setChosen(now => event.target.checked ? [...now, item.id] : now.filter(id => id !== item.id)); changed(); }} /> {named(item)}</label>
          )) : <p className="project-hint">{t('socialNobodyToChoose')}</p>}
        </fieldset>
      )}
      <label className="project-field">
        <span>{t('socialWords')}</span>
        <textarea value={body} rows={5} maxLength={limits.body} onChange={event => { setBody(event.target.value); changed(); }} data-post-body />
        <span className="project-hint">{fill(t('socialCharsLeft'), { count: limits.body - body.length })}</span>
      </label>
      <div className="social-picked" data-picked>
        {pictures.map(item => (
          <figure key={item.key} data-picture={item.key}>
            <img src={item.address} alt="" />
            <button type="button" className="project-icon-button" onClick={() => drop(item)} aria-label={t('socialRemovePicture')}><X size={16} /></button>
            <label><span className="visually-hidden">{t('socialAlt')}</span>
              <input value={item.alt} maxLength={500} placeholder={t('socialAlt')} onChange={event => { const alt = event.target.value; setPictures(now => now.map(other => other.key === item.key ? { ...other, alt } : other)); changed(); }} /></label>
          </figure>
        ))}
      </div>
      {pictures.length < limits.pictures && <div className="household-actions">
        <button type="button" className="project-button" onClick={() => file.current?.click()} disabled={sending > 0} data-add-picture><ImagePlus size={16} /> {t(sending ? 'socialSending' : 'socialAddPicture')}</button>
        <input ref={file} type="file" accept="image/jpeg,image/png,image/webp" multiple hidden onChange={event => { void add(event.target.files); event.target.value = ''; }} data-file />
        <button type="button" className="project-button" onClick={() => { setPicking(true); projectPhotos().then(setPhotos, problem => setError(explain(problem, t))); }} data-from-projects>
          <Images size={16} /> {t('socialFromProjects')}</button>
      </div>}
      <p className="project-hint">{fill(t('socialPicturesLimit'), { count: limits.pictures })} {t('socialPicturesClean')}</p>
      {picking && <div className="social-project-photos" data-project-photos>
        <p>{t('socialFromProjectsText')}</p>
        {photos === null ? <p role="status">{t('loading')}</p> : photos.length ? <div className="social-pictures social-pictures--4">{photos.map(photo => (
          <button type="button" key={`${photo.project_id}/${photo.photo_id}`} onClick={() => take(photo)} data-project-photo={photo.photo_id}
            disabled={pictures.some(item => item.key === `${photo.project_id}/${photo.photo_id}`)}>
            <img src={projectPhotoAddress(photo)} alt={fill(t('socialPhotoOf'), { project: photo.project })} />
          </button>
        ))}</div> : <p className="project-hint">{t('socialNoProjectPhotos')}</p>}
        <button type="button" className="project-button" onClick={() => setPicking(false)}>{t('cancel')}</button>
      </div>}
      {audience && <p className="project-note" data-posting-as>{fill(t('socialPostingAs'), { name: me.profile ? named(me.profile) : '' })} <AudienceBadge audience={audience} /></p>}
    </FormDialog>
  );
}

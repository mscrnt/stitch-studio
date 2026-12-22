/** Writing a post: words, chosen pictures, patterns or a project, and, every time, who it is for. Nothing is posted before
 * "Post" is pressed, and a picture that was sent waits on the server for a day, for its sender only, until then.
 * `from`: one's own post, to publish anew for a wider audience. Its pictures and words come along; its comments and likes do not. */
import { useEffect, useId, useRef, useState } from 'react';
import { FileText, FolderOpen, ImagePlus, Upload, X } from 'lucide-react';
import ImportWizard from '../components/ImportWizard.jsx';
import { listProjects, newId } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import type { ProjectSummary } from '../projects/types.ts';
import { fetchRecipe, fetchRecipes } from '../utils/api.js';
import { FormDialog } from '../stash/parts.tsx';
import {
  AUDIENCES, explain, follows as listFollows, forgetPicture, isUnsure, mediaAddress, projectPhotoAddress, projectPhotos, publish, uploadPicture, waitingAddress,
  previewPatterns,type PostPattern,type PatternChoice,type Audience, type Full, type Mine, type Person, type ProjectPhoto, type Source,
} from './api.ts';
import { AudienceBadge } from './parts.tsx';
import { named } from './api.ts';

interface Chosen { key: string; source: Source; address: string; alt: string }
/** A pattern that goes with the post: one of the person's own, or one carried over from the post being widened. */
interface Attached { key: string; title: string; choice: PatternChoice }
interface Known { id: string; title: string }

export default function Composer({ me, from, onPosted, onClose,patternChoices,patternTitles }: { me: Mine; from?: Full; onPosted: (post: Full) => void; onClose: () => void;patternChoices?:PatternChoice[];patternTitles?:string[] }) {
  const { t } = useApp();
  const field = useId();
  const limits = me.limits;
  const [audience, setAudience] = useState<Audience | ''>('');
  const [body, setBody] = useState(from?.body ?? '');
  const [pictures, setPictures] = useState<Chosen[]>(from?.media.map(item => ({ key: item.id, source: { post_media: item.id }, address: mediaAddress(item.id, 'small'), alt: item.alt })) ?? []);
  const [people, setPeople] = useState<Person[] | null>(null);
  // Made anew for more chosen people: those it was for are chosen already, and at least one more has to be.
  const before = from?.audience === 'selected' ? (from.people ?? []).map(item => item.id) : [];
  const [chosen, setChosen] = useState<string[]>(before);
  const [photos, setPhotos] = useState<ProjectPhoto[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [sending, setSending] = useState(0);
  const [unsure, setUnsure] = useState(false);
  const [error, setError] = useState('');
  const operation = useRef(newId());
  const [patterns, setPatterns] = useState<Attached[]>(
    patternChoices?.map((choice, at) => ({ key: 'recipe_id' in choice ? choice.recipe_id : choice.post_pattern, title: patternTitles?.[at] ?? '', choice }))
    ?? from?.patterns?.map(item => ({ key: item.id, title: item.title, choice: { post_pattern: item.id } }))
    ?? []);
  const selectedPatterns = patterns.map(item => item.choice);
  const [patternPreview,setPatternPreview]=useState<{preview:string;patterns:PostPattern[]}|null>(null);
  // One panel at a time under the Add row: patterns of this person's library, or one of their projects.
  const [panel, setPanel] = useState<'' | 'pattern' | 'project'>('');
  const [search, setSearch] = useState('');
  const [library, setLibrary] = useState<Known[] | null>(null);
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [project, setProject] = useState('');
  const [importing, setImporting] = useState(false);
  const [looked, setLooked] = useState(0);   // asks the library again after an import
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

  // ── What goes with the post ──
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
    setPanel('');
  };
  const takeAll = (all: ProjectPhoto[]) => {
    const space = limits.pictures - pictures.length;
    setPictures(now => [...now, ...all.filter(photo => !now.some(item => item.key === `${photo.project_id}/${photo.photo_id}`)).slice(0, space)
      .map(photo => ({ key: `${photo.project_id}/${photo.photo_id}`, source: { project_photo: [photo.project_id, photo.photo_id] } as Source, address: projectPhotoAddress(photo), alt: '' }))]);
    changed();
    setPanel('');
  };
  const drop = (item: Chosen) => {
    setPictures(now => now.filter(other => other.key !== item.key));
    changed();
    if ('upload' in item.source) void forgetPicture(item.source.upload).catch(() => undefined);   // it would go by itself after a day
  };
  const attach = (pattern: Known) => {
    setPatterns(now => now.some(item => item.key === pattern.id) ? now
      : [...now, { key: pattern.id, title: pattern.title, choice: { recipe_id: pattern.id } }]);
    changed();
  };
  const unattach = (item: Attached) => { setPatterns(now => now.filter(other => other.key !== item.key)); changed(); };
  const room = patterns.length < 8;

  // The patterns of this person's own library, searched as they type.
  useEffect(() => {
    if (panel !== 'pattern') return undefined;
    let alive = true;
    const timer = setTimeout(() => {
      fetchRecipes({ search, per_page: 30 }).then(
        (answer: { recipes: Known[] }) => { if (alive) setLibrary(answer.recipes); },
        () => { if (alive) setError(t('projectActionFailed')); });
    }, 200);
    return () => { alive = false; clearTimeout(timer); };
  }, [panel, search, looked]);

  const openProjects = () => {
    setPanel('project');
    setError('');
    if (projects === null) listProjects().then(all => { setProjects(all); if (all.length === 1) setProject(all[0]!.id); },
      problem => setError(explain(problem, t)));
    if (photos === null) projectPhotos().then(setPhotos, problem => setError(explain(problem, t)));
  };
  /** Back from the importer with a pattern it saved, or one it pointed to. */
  const imported = async (id: string, title?: string) => {
    setImporting(false);
    setLooked(count => count + 1);
    if (title) return attach({ id, title });
    if (patterns.some(item => item.key === id)) return;
    try { const recipe = await fetchRecipe(id) as Known; attach({ id: recipe.id, title: recipe.title }); }
    catch { setError(t('projectActionFailed')); }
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
  const chosenProject = projects?.find(item => item.id === project) ?? null;
  const projectPictures = chosenProject && photos ? photos.filter(photo => photo.project_id === chosenProject.id) : [];
  return (<>
    <FormDialog title={t(from ? 'socialWiden' : 'socialNewPost')} action={t(selectedPatterns.length&&!patternPreview?'socialPatternAction':'socialPublish')} t={t} wide busy={busy} unsure={unsure} error={error}
      dirty={Boolean(body.trim() || pictures.length || patterns.length) && !from} disabled={!ready} onSubmit={() => void submit()} onClose={onClose}>
      {from && <p className="project-note" data-widen-note>{t('socialWidenText')}</p>}
      <label className="project-field">
        <span>{t('socialWords')}</span>
        <textarea value={body} rows={5} maxLength={limits.body} placeholder={t('socialWordsPlaceholder')}
          onChange={event => { setBody(event.target.value); changed(); }} data-post-body />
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
      {patterns.length > 0 && <section className="social-attached" data-post-pattern-preview>
        <h3>{t('postPatterns')}</h3>
        <ul>{patterns.map(item => <li key={item.key}>
          <span>{item.title}</span>
          <button type="button" className="project-icon-button" data-remove-pattern={item.key}
            aria-label={fill(t('socialRemovePattern'), { name: item.title })} onClick={() => unattach(item)}><X size={16} /></button>
        </li>)}</ul>
        <p className="project-hint">{t('postPatternAudienceHint')}</p>
        {patternPreview && <>
          <p className="project-hint">{t('postPatternPreviewReady')}</p>
          {patternPreview.patterns.map((pattern, at) => <div key={at}><strong>{pattern.title}</strong>
            <ul>{pattern.files.map(one => <li key={one.id}>{one.filename}</li>)}</ul></div>)}
        </>}
      </section>}
      <div className="social-attach" data-attach>
        <span className="social-attach-what">{t('socialAttach')}</span>
        {pictures.length < limits.pictures && <>
          <button type="button" className="project-button" onClick={() => file.current?.click()} disabled={sending > 0}
            aria-label={t('socialAddPicture')} data-add-picture><ImagePlus size={16} /> {t(sending ? 'socialSending' : 'socialAttachPicture')}</button>
          <input ref={file} type="file" accept="image/jpeg,image/png,image/webp" multiple hidden onChange={event => { void add(event.target.files); event.target.value = ''; }} data-file />
        </>}
        <button type="button" className="project-button" aria-expanded={panel === 'pattern'} disabled={!room} aria-label={t('socialAddPattern')}
          onClick={() => { setError(''); setPanel(now => now === 'pattern' ? '' : 'pattern'); }} data-add-pattern><FileText size={16} /> {t('socialAttachPattern')}</button>
        <button type="button" className="project-button" aria-expanded={panel === 'project'} aria-label={t('socialAddProject')}
          onClick={() => { if (panel === 'project') setPanel(''); else openProjects(); }} data-add-project data-from-projects>
          <FolderOpen size={16} /> {t('socialAttachProject')}</button>
      </div>
      <p className="project-hint">{fill(t('socialPicturesLimit'), { count: limits.pictures })} {t('socialPicturesClean')}</p>
      {panel === 'pattern' && <div className="social-project-photos" data-pattern-picker>
        <label className="project-field"><span>{t('socialChoosePattern')}</span>
          <input type="search" value={search} placeholder={t('projectPatternSearch')} data-pattern-search
            onChange={event => setSearch(event.target.value)} onKeyDown={event => { if (event.key === 'Enter') event.preventDefault(); }} /></label>
        <div className="project-choices">
          {library === null ? <p role="status">{t('loading')}</p> : library.length ? library.map(item => (
            <label key={item.id}><input type="checkbox" checked={patterns.some(other => other.key === item.id)} data-pattern-choice={item.id}
              disabled={!room && !patterns.some(other => other.key === item.id)}
              onChange={event => { if (event.target.checked) attach(item); else unattach({ key: item.id, title: item.title, choice: { recipe_id: item.id } }); }} />
              <span>{item.title}</span></label>
          )) : <p>{t('projectPatternNone')}</p>}
        </div>
        <div className="social-attach">
          <button type="button" className="project-button" onClick={() => { setError(''); setImporting(true); }} data-upload-pattern>
            <Upload size={16} /> {t('projectImportPattern')}</button>
          <button type="button" className="project-button" onClick={() => setPanel('')}>{t('close')}</button>
        </div>
      </div>}
      {panel === 'project' && <div className="social-project-photos" data-project-picker>
        <h3>{t('socialFromProjects')}</h3>
        <p className="project-hint">{t('socialFromProjectsText')}</p>
        {projects === null ? <p role="status">{t('loading')}</p> : projects.length === 0 ? <p className="project-hint">{t('projectsNone')}</p> : <>
          {projects.length > 1 && <div className="project-choices" data-projects>
            {projects.map(item => (
              <label key={item.id}><input type="radio" name={`${field}-project`} checked={project === item.id} data-project-choice={item.id}
                onChange={() => setProject(item.id)} /><span>{item.name}</span></label>
            ))}
          </div>}
          {chosenProject && <>
            {photos === null ? <p role="status">{t('loading')}</p> : projectPictures.length ? <div className="social-pictures social-pictures--4">{projectPictures.map(photo => (
              <button type="button" key={`${photo.project_id}/${photo.photo_id}`} onClick={() => take(photo)} data-project-photo={photo.photo_id}
                disabled={pictures.some(item => item.key === `${photo.project_id}/${photo.photo_id}`)}>
                <img src={projectPhotoAddress(photo)} alt={fill(t('socialPhotoOf'), { project: photo.project })} />
              </button>
            ))}</div> : <p className="project-hint">{t('socialNoProjectPhotos')}</p>}
            <div className="social-attach">
              {projectPictures.length > 1 && <button type="button" className="project-button" data-all-photos
                disabled={pictures.length >= limits.pictures} onClick={() => takeAll(projectPictures)}>{t('socialAllPhotos')}</button>}
              {chosenProject.recipe_id && !patterns.some(item => item.key === chosenProject.recipe_id) && <button type="button" className="project-button" data-project-pattern
                disabled={!room} onClick={() => attach({ id: chosenProject.recipe_id, title: chosenProject.pattern_title })}>{t('socialProjectPattern')}</button>}
              <button type="button" className="project-button" onClick={() => setPanel('')}>{t('close')}</button>
            </div>
          </>}
        </>}
      </div>}
      <div className="project-field social-audience-pick" data-audience-choice>
        <label htmlFor={`${field}-audience`}>{t('socialAudience')}</label>
        <select id={`${field}-audience`} value={audience} data-audience-select
          aria-describedby={audience ? `${field}-audience-note` : undefined}
          onChange={event => { setAudience(event.target.value as Audience); changed(); }}>
          <option value="">{t('socialAudienceChoose')}</option>
          {wider.map(value => <option key={value} value={value}>{t(`socialAudience_${value}`)}</option>)}
        </select>
        {audience && <p className="project-hint" id={`${field}-audience-note`} data-audience-note>{t(`socialAudienceText_${audience}`)}</p>}
      </div>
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
      {audience && <p className="project-note" data-posting-as>{fill(t('socialPostingAs'), { name: me.profile ? named(me.profile) : '' })} <AudienceBadge audience={audience} /></p>}
    </FormDialog>
    {/* Beside the form, not inside it: the importer is its own dialog, and what is written here waits unseen. */}
    {importing && <ImportWizard purpose="project" onClose={() => setImporting(false)}
      onOpenRecipe={(id: string) => void imported(id)}
      onRecipeAdded={(saved?: Known) => { if (saved) void imported(saved.id, saved.title); }} />}
  </>);
}

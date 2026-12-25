/** My Account: one's social profile. Every account has one from the start: the username is the public name, members can see
 * it, and nothing is posted. A preferred name, a few words and a picture are optional; the email address is never shown.
 * Turning it off hides everything social of the person until it is on again; deleting it removes all of that for good and
 * leaves it off. Neither touches patterns, stash or projects. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Download } from 'lucide-react';
import { fetchFile } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { Field, FormDialog } from '../stash/parts.tsx';
import { AVATAR_STYLES, explain, leave, mine as loadMine, named, nicknamed, randomPictureAddress, removeAvatar, saveProfile, setAvatar, setGravatar, setState, VISIBILITIES, type AvatarStyle, type Mine, type Visibility } from './api.ts';
import { Avatar } from './parts.tsx';
import './social.css';

type Open = 'edit' | 'off' | 'delete' | null;

export default function ProfileSection() {
  const { t, language } = useApp();
  const [own, setOwn] = useState<Mine | null>(null);
  const [failed, setFailed] = useState('');
  const [open, setOpen] = useState<Open>(null);
  const [name, setName] = useState('');
  const [bio, setBio] = useState('');
  const [visibility, setVisibility] = useState<Visibility | ''>('');
  const [style, setStyle] = useState<AvatarStyle>('identicon');
  const [unseen, setUnseen] = useState<AvatarStyle[]>([]);   // kinds whose preview could not be had just now
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const file = useRef<HTMLInputElement>(null);
  const load = useCallback(() => { loadMine().then(found => { setOwn(found); setFailed(''); }, problem => setFailed(explain(problem, t, 'socialLoadFailed'))); }, [language]);
  useEffect(load, [load]);
  const profile = own?.profile ?? null;

  const begin = (next: Open) => {
    setOpen(next);
    setError('');
    if (next === 'edit') { setName(profile?.preferred_name ?? ''); setBio(profile?.bio ?? ''); setVisibility(profile?.visibility ?? ''); setStyle(profile?.avatar_style ?? 'identicon'); setUnseen([]); }
  };
  const run = async (work: () => Promise<Mine>, close = true) => {
    setBusy(true);
    setError('');
    try { setOwn(await work()); if (close) setOpen(null); } catch (problem) { setError(explain(problem, t)); setFailed(open ? '' : explain(problem, t)); }
    setBusy(false);
  };
  const submit = () => {
    if (open === 'edit' && visibility) void run(() => saveProfile({ version: profile?.version ?? 0, preferred_name: name.trim() || null, bio: bio.trim(), visibility,
      ...(profile?.avatar_style && styles ? { avatar_style: style } : {}) }));
    if (open === 'off') void run(() => setState('off'));
    if (open === 'delete' && profile) void run(() => leave(profile.id));
  };
  const download = async () => {
    try {
      const found = await fetchFile('/social/me/export');
      const link = document.createElement('a');
      link.href = URL.createObjectURL(found.data);
      link.download = 'stitch-social.zip';
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
    } catch (problem) { setFailed(explain(problem, t)); }
  };
  const counts = own?.counts;
  // ST-172: a Gravatar picture may stand in for a missing one; only one's own can be changed or removed here.
  const ownPicture = profile ? profile.own_avatar ?? profile.avatar !== null : false;
  const gravatar = profile?.gravatar;
  // ST-183: a random picture of the chosen kind stands in for a missing one, where this server asks Gravatar at all.
  const styles = Boolean(profile?.avatar_style && gravatar?.offered !== false);
  const drawn = styles && profile?.avatar_style !== 'letter';
  const statusKey = gravatar ? `socialGravatarStatus_${gravatar.status}${drawn && (gravatar.status === 'off' || gravatar.status === 'none') ? '_made' : ''}` : '';
  return (
    <section className="social-profile" data-social-profile>
      <h4 className="subsection-heading">{t('socialProfile')}</h4>
      <p className="settings-row-sub">{t('socialProfileText')}</p>
      {failed && <p className="project-error" role="alert">{failed} <button type="button" className="project-button" onClick={load}>{t('saveRetryNow')}</button></p>}
      {own && (profile ? <>
        <div className="social-who" data-profile-state={profile.state}>
          <Avatar who={profile} size={48} /> <span className="social-name"><strong data-profile-name>{named(profile)}</strong>{nicknamed(profile) && <small className="social-username" data-profile-username>@{profile.username}</small>}</span>
          <span className={`project-badge ${profile.state === 'on' ? 'project-badge--active' : ''}`}>{t(profile.state === 'on' ? 'socialProfileOn' : 'socialProfileOff')}</span>
        </div>
        {own.held && <p className="project-note" data-held-profile>{t('heldProfile')}</p>}
        <p className="project-hint" data-visibility={profile.visibility}>{t(`socialVisibilityText_${profile.visibility}`)}</p>
        <div className="household-actions">
          <button type="button" className="project-button" onClick={() => begin('edit')} data-profile-edit>{t('socialProfileEdit')}</button>
          <button type="button" className="project-button" onClick={() => file.current?.click()} disabled={busy} data-avatar-add>{t(ownPicture ? 'socialAvatarChange' : 'socialAvatarAdd')}</button>
          <input ref={file} type="file" accept="image/jpeg,image/png,image/webp" hidden onChange={event => { const one = event.target.files?.[0]; event.target.value = ''; if (one) void run(() => setAvatar(one), false); }} />
          {ownPicture && <button type="button" className="project-button" onClick={() => void run(removeAvatar, false)} disabled={busy} data-avatar-remove>{t('socialAvatarRemove')}</button>}
          {profile.state === 'on'
            ? <button type="button" className="project-button" onClick={() => begin('off')} data-profile-off>{t('socialTurnOff')}</button>
            : <button type="button" className="project-button" onClick={() => void run(() => setState('on'), false)} disabled={busy} data-profile-on>{t('socialTurnOn')}</button>}
          <button type="button" className="project-button" onClick={() => void download()} data-social-export><Download size={16} /> {t('socialExport')}</button>
          <button type="button" className="project-button" onClick={() => begin('delete')} data-profile-delete>{t('socialProfileDelete')}</button>
        </div>
        {gravatar && gravatar.offered !== false && <div className="social-gravatar" data-gravatar={gravatar.status}>
          <label className="social-gravatar-choice">
            <input type="checkbox" checked={gravatar.enabled} disabled={busy || (!gravatar.available && !gravatar.enabled)} data-gravatar-choice
              onChange={event => { const on = event.target.checked; void run(() => setGravatar(on, profile.version), false); }} />
            <span>{t('socialGravatar')}</span>
          </label>
          <p className="social-gravatar-status" role="status" data-gravatar-status>{t(statusKey)}</p>
          <p className="project-hint">{t('socialGravatarText')}</p>
        </div>}
      </> : <>
        <p className="project-hint" data-no-profile>{t('socialProfileNone')}</p>
        <button type="button" className="project-button" onClick={() => void run(() => setState('on'), false)} disabled={busy} data-profile-make>{t('socialTurnOn')}</button>
      </>)}
      {open && own && (
        <FormDialog title={t(open === 'edit' ? 'socialProfileEdit' : open === 'off' ? 'socialTurnOff' : 'socialProfileDelete')}
          action={t(open === 'edit' ? 'save' : open === 'off' ? 'socialTurnOff' : 'socialProfileDeleteDo')} t={t} busy={busy} error={error}
          dirty={open === 'edit' && (name !== (profile?.preferred_name ?? '') || bio !== (profile?.bio ?? '') || visibility !== (profile?.visibility ?? '')
            || (styles && style !== profile?.avatar_style))}
          disabled={open === 'edit' && !visibility} onSubmit={submit} onClose={() => setOpen(null)}>
          {open === 'edit' ? <>
            <p>{fill(t('socialSetUpText'), { name: profile?.username ?? '' })}</p>
            <Field label={t('socialName')} hint={t('socialNameHint')}>
              <input value={name} maxLength={own.limits.name} autoComplete="off" onChange={event => setName(event.target.value)} data-profile-name-input />
            </Field>
            <Field label={t('socialBio')} hint={fill(t('socialCharsLeft'), { count: own.limits.bio - bio.length })}>
              <textarea value={bio} maxLength={own.limits.bio} rows={3} onChange={event => setBio(event.target.value)} data-profile-bio />
            </Field>
            {styles && profile && <fieldset className="social-choice social-styles" data-avatar-style-choice>
              <legend>{t('socialAvatarStyle')}</legend>
              <div className="social-styles-list">
                {AVATAR_STYLES.map(value => (
                  <label key={value} className="social-style" data-avatar-style={value}>
                    <input type="radio" name="avatar-style" value={value} checked={style === value} onChange={() => setStyle(value)} />
                    {value === 'letter' || unseen.includes(value)
                      ? <span className="social-avatar social-avatar--letter" style={{ width: 48, height: 48 }} aria-hidden="true">{[...named(profile)][0]?.toUpperCase() ?? ''}</span>
                      : <img className="social-avatar" src={randomPictureAddress(value)} alt="" width={48} height={48}
                          onError={() => setUnseen(gone => [...gone, value])} />}
                    <span>{t(`socialAvatarStyle_${value}`)}</span>
                  </label>
                ))}
              </div>
              <span className="project-hint">{t('socialAvatarStyleText')}</span>
            </fieldset>}
            <fieldset className="social-choice" data-visibility-choice>
              <legend>{t('socialVisibility')}</legend>
              {VISIBILITIES.map(value => (
                <label key={value}><input type="radio" name="visibility" value={value} checked={visibility === value} onChange={() => setVisibility(value)} />
                  {' '}{t(`socialVisibility_${value}`)}<span className="project-hint">{t(`socialVisibilityText_${value}`)}</span></label>
              ))}
            </fieldset>
            <p className="project-hint">{t('socialPostsSeparate')}</p>
          </> : counts && <div data-preview={open}>
            <p>{t(open === 'off' ? 'socialOffText' : 'socialDeleteProfileText')}</p>
            <ul className="social-counts">
              <li>{fill(t('socialCountPosts'), { count: counts.posts })}</li>
              <li>{fill(t('socialCountPictures'), { count: counts.pictures })}</li>
              <li>{fill(t('socialCountComments'), { count: counts.comments })}</li>
              <li>{fill(t('socialCountLikes'), { count: counts.likes })}</li>
              <li>{fill(t('socialCountFollows'), { followers: counts.followers, following: counts.following, requests: counts.requests })}</li>
            </ul>
            <p className="project-hint">{t(open === 'off' ? 'socialOffKeeps' : 'socialDeleteKeeps')}</p>
            <p className="project-hint">{t('socialSavedCopies')}</p>
            {open === 'delete' && <p className="project-hint" data-report-retention>{t('moderationDeleteNote')}</p>}
          </div>}
        </FormDialog>
      )}
    </section>
  );
}

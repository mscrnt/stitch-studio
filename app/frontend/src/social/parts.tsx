/** Small pieces that every social page uses: a person's name and picture, a post in a list, its pictures and audience. */
import { useId, useLayoutEffect, useRef, useState } from 'react';
import { Globe2, Heart, Lock, MessageCircle, UserCheck, Users } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import PostPatterns from './PostPatterns.tsx';
import { fill } from '../projects/text.ts';
import { avatarAddress, mediaAddress, named, nicknamed, type Audience, type Person, type Picture, type Post } from './api.ts';

/** The person's picture from this server, or their first letter: also when the picture cannot be had (ST-172: a
 * Gravatar copy may end between the answer that named it and the picture's own request). A failed address is not
 * asked again; another person, picture or version is. */
export function Avatar({ who, guest = false, size = 36 }: { who: Person; guest?: boolean; size?: number }) {
  const address = who.avatar !== null ? avatarAddress(who, guest) : '';
  const [failed, setFailed] = useState('');
  return address && failed !== address
    ? <img className="social-avatar" src={address} alt="" width={size} height={size} onError={() => setFailed(address)} />
    : <span className="social-avatar social-avatar--letter" style={{ width: size, height: size }} aria-hidden="true">{[...named(who)][0]?.toUpperCase() ?? ''}</span>;
}

/** The name shown, and the username under it when a preferred name is shown instead. */
export function Name({ who }: { who: Person }) {
  return <span className="social-name"><strong>{named(who)}</strong>{nicknamed(who) && <small className="social-username">@{who.username}</small>}</span>;
}

const ICONS = { private: Lock, selected: UserCheck, followers: Users, public: Globe2 };

/** Who can see a post, in the words of whoever looks at it. */
export function AudienceBadge({ audience }: { audience: Audience }) {
  const { t } = useApp();
  const Icon = ICONS[audience];
  return <span className={`social-audience social-audience--${audience}`} data-audience={audience}><Icon size={14} aria-hidden="true" /> {t(`socialAudience_${audience}`)}</span>;
}

export function when(value: string, language: string): string {
  try { return new Intl.DateTimeFormat(language, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value)); } catch { return value.slice(0, 16); }
}

/** A post's pictures. Opened, each whole in its own shape. ST-183: in a list, as on Instagram, one square whatever their
 * sizes: one picture fills it, two share it, three as one large and two small, four or more as four, the last saying how
 * many more there are; opening the post shows them all. */
export function Pictures({ media, guest = false, full = false }: { media: Picture[]; guest?: boolean; full?: boolean }) {
  const { t } = useApp();
  if (!media.length) return null;
  const shown = full ? media : media.slice(0, 4);
  const more = media.length - shown.length;
  return (
    <div className={`social-pictures social-pictures--${Math.min(media.length, 4)}${full ? ' social-pictures--full' : ' social-pictures--feed'}`} data-pictures={media.length}>
      {shown.map((picture, index) => {
        const image = <img key={picture.id} src={mediaAddress(picture.id, full ? 'full' : 'small', guest)} alt={picture.alt} loading="lazy"
          width={picture.width} height={picture.height} data-media={picture.id} />;
        return more > 0 && index === shown.length - 1
          ? <span key={picture.id} className="social-pictures-more">{image}<span role="img" aria-label={fill(t('socialMorePictures'), { count: more })}>+{more}</span></span>
          : image;
      })}
    </div>
  );
}

/** A post's words in a list: at most six lines (social.css), and when that cuts them, a button that shows the rest in
 * place and hides it again (ST-183). Whether they are cut is measured, so short words get no button at any width. Words
 * that change (an edit pushed from elsewhere) start closed again. Closing long words that were read to their end brings
 * the button back into view, so the reader stays at this post and not among later ones. */
export function Words({ body }: { body: string }) {
  const { t } = useApp();
  const id = useId();
  const words = useRef<HTMLParagraphElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const closing = useRef(false);
  const [openWords, setOpenWords] = useState<string | null>(null);
  const open = openWords === body;
  const [cut, setCut] = useState(false);
  useLayoutEffect(() => {
    if (open || !closing.current) return;
    closing.current = false;
    const button = toggle.current;
    if (button && button.getBoundingClientRect().top < 0) {
      const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      button.scrollIntoView({ block: 'nearest', behavior: still ? 'auto' : 'smooth' });
    }
  }, [open]);
  useLayoutEffect(() => {
    const element = words.current;
    if (!element || open) return;
    const measure = () => setCut(element.scrollHeight > element.clientHeight + 1);
    measure();
    const watcher = new ResizeObserver(measure);
    watcher.observe(element);
    void document.fonts?.ready.then(measure);
    return () => watcher.disconnect();
  }, [body, open]);
  return (
    <div className="social-words">
      <p ref={words} id={id} className={`social-body${open ? '' : ' social-body--cut'}`} data-words={open ? 'open' : cut ? 'cut' : 'whole'}>{body}</p>
      {(cut || open) && <button ref={toggle} type="button" className="social-more-words" aria-expanded={open} aria-controls={id}
        onClick={() => { closing.current = open; setOpenWords(open ? null : body); }} data-more-words>{t(open ? 'socialReadLess' : 'socialReadMore')}</button>}
    </div>
  );
}

/** One post in a list. Opening it shows its comments. */
export function PostCard({ post, guest = false, onOpen, onPerson }: { post: Post; guest?: boolean; onOpen: () => void; onPerson?: () => void }) {
  const { t, language } = useApp();
  return (
    <article className="social-post" data-post={post.id} data-state={post.state ?? 'published'}>
      <header className="social-post-head">
        <button type="button" className="social-who" onClick={onPerson} disabled={!onPerson} data-person={post.author.id}>
          <Avatar who={post.author} guest={guest} /> <Name who={post.author} />
        </button>
        <span className="social-meta">{when(post.created_at, language)} · <AudienceBadge audience={post.audience} />
          {post.edited_at && <> · <span data-edited>{t('socialEdited')}</span></>}
          {post.state === 'withdrawn' && <> · <span className="project-badge" data-withdrawn>{t('socialWithdrawn')}</span></>}</span>
      </header>
      {post.body && <Words body={post.body} />}
      <Pictures media={post.media} guest={guest} />
      <PostPatterns post={post.id} patterns={post.patterns} guest={guest}/>
      <footer className="social-post-foot">
        <span aria-label={fill(t('socialLikesCount'), { count: post.likes })}><Heart size={16} aria-hidden="true" fill={post.liked ? 'currentColor' : 'none'} /> {post.likes}</span>
        <span aria-label={fill(t('socialCommentsCount'), { count: post.comments })}><MessageCircle size={16} aria-hidden="true" /> {post.comments}</span>
        <button type="button" className="project-button" onClick={onOpen} data-open={post.id}>{t('socialOpen')}</button>
      </footer>
    </article>
  );
}

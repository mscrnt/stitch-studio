/** ST-164: Trending, beside the timeline. What people liked or answered most in the last days, of what one may see
 * (app/backend/app/social/shown.py trending), and apart from it the Ravelry patterns shown on this page that most
 * people favour on Ravelry. The two are never one ranking: likes here and favourites on Ravelry are different things.
 * Nothing is trending that nobody reacted to, and nothing is made up to fill the space. */
import { useEffect, useState } from 'react';
import { BookMarked, ExternalLink, UserPlus } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { isCurrent } from '../offline/visit.ts';
import { trending, type Post } from './api.ts';
import { mostFavourited, type Discovery } from '../ravelry/discovery.ts';
import { useOpenRavelryDetails } from '../ravelry/PatternDetails.tsx';

const SHORT = 120;   // characters of a post shown here; the post itself opens in full

export default function Trending({ ravelry, onOpen, onPeople, ready }: {
  ravelry: Discovery; onOpen: (id: string) => void; onPeople: () => void; ready: boolean;
}) {
  const { t, visit } = useApp();
  const [found, setFound] = useState<{ posts: Post[]; days: number } | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!ready) return undefined;
    let alive = true;
    setFound(null); setFailed(false);
    trending().then(answer => { if (alive && isCurrent(visit)) setFound(answer); }, () => { if (alive && isCurrent(visit)) setFailed(true); });
    return () => { alive = false; };
  }, [ready, visit]);
  const favourites = mostFavourited(ravelry.items);
  // ST-165: where the page shows a pattern's details, a favourite opens them here too, as a post does; Open on Ravelry
  // is in the details. Elsewhere it stays the link to Ravelry.
  const openDetails = useOpenRavelryDetails();
  return (
    <div className="social-trending" data-trending>
      <h2>{t('trendingTitle')}</h2>
      {failed && <p className="project-hint">{t('socialLoadFailed')}</p>}
      {ready && !found && !failed && <p className="loading-line" role="status">{t('loading')}</p>}
      {found && (found.posts.length ? (
        <ol className="trending-list">{found.posts.map(post => (
          <li key={post.id}>
            <button type="button" className="trending-post" data-trending-post={post.id} onClick={() => onOpen(post.id)}>
              <strong>{post.author.name}</strong>
              <span>{post.body.length > SHORT ? `${post.body.slice(0, SHORT).trimEnd()}…` : post.body}</span>
              <small>{fill(t('trendingCounts'), { likes: post.likes, comments: post.comments })}</small>
            </button>
          </li>))}</ol>
      ) : <p className="project-hint" data-trending-none>{fill(t('trendingNone'), { days: found.days })}</p>)}
      {found && found.posts.length > 0 && <p className="project-hint">{fill(t('trendingIntro'), { days: found.days })}</p>}
      {favourites.length > 0 && (
        <section className="trending-ravelry" data-ravelry-favourites>
          <h3><BookMarked size={15} aria-hidden="true" /> {t('ravelryFavouritesTitle')}</h3>
          <ol className="trending-list">{favourites.map(item => (
            <li key={item.id} data-ravelry-favourite={item.id}>
              {openDetails ? (
                <button type="button" className="trending-post" aria-haspopup="dialog" data-ravelry-details-of={item.id}
                  onClick={() => openDetails({ id: item.id, name: item.name, url: item.url })}>
                  <strong>{item.name}</strong>
                  <small>{fill(t('ravelryFavouritesCount'), { count: item.favorites as number })}</small>
                </button>
              ) : <>
                <a href={item.url} target="_blank" rel="noreferrer" aria-label={fill(t('ravelryOpenNamed'), { name: item.name })}>
                  <strong>{item.name}</strong><ExternalLink size={14} aria-hidden="true" /></a>
                <small>{fill(t('ravelryFavouritesCount'), { count: item.favorites as number })}</small>
              </>}
            </li>))}</ol>
          <p className="project-hint">{t('ravelryFavouritesNote')}</p>
        </section>
      )}
      <button type="button" className="project-button trending-people" data-find-people onClick={onPeople}>
        <UserPlus size={16} aria-hidden="true" /> {t('socialFindPeople')}</button>
    </div>
  );
}

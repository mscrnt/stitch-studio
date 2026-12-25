/** Ravelry patterns as cards beside native Stitch Studio content, each marked with where it comes from. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { BookMarked, ExternalLink } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { fetchPicture, request } from '../projects/api.ts';
import { fill } from '../projects/text.ts';
import { isCurrent } from '../offline/visit.ts';
import { answered, coverPath, craftOf, day, discoveryPaged, listed, listedPrice, narrowed, newList, undated, NOTHING, type Cover, type Discovery, type Found, type Narrowing } from './discovery.ts';
import { covers, type Covers } from './covers.ts';
import { connectionsWanted } from './returned.ts';
import { useOpenRavelryDetails } from './PatternDetails.tsx';
import RecipeCard from '../components/RecipeCard.jsx';
import './ravelry.css';

/** What a page has of the seeded list, and (ST-167) `more`: the next page, for endless loading (useEndless), while
 * there is one. */
export type DiscoveryList = Discovery & { more?: () => Promise<boolean> };

/** The first page once for a look at a page; later pages as the reader goes on (ST-167, discoveryPaged). An answer
 * for an earlier look, or for whoever was signed in before, changes nothing. */
export function useDiscovery(ready = true): DiscoveryList {
  const { visit } = useApp();
  const [found, setFound] = useState<Discovery>(NOTHING);
  const [loading, setLoading] = useState(ready);
  const turn = useRef(0);
  const list = useRef(0);
  const [round, setRound] = useState(0);   // ST-167: the list again from its first page, after a page of another connection
  useEffect(() => {
    const mine = ++turn.current;
    setFound(NOTHING);
    if (!ready) { setLoading(false); return undefined; }
    setLoading(true);
    request<Partial<Discovery>>('GET', '/integrations/ravelry/discover')
      .then(answer => {
        if (mine !== turn.current || !isCurrent(visit)) return;
        list.current = newList();
        const first = answered(answer);
        setFound({ ...first, items: listed(first.items, list.current, first.connection) });
      }, () => undefined)
      .finally(() => { if (mine === turn.current) setLoading(false); });
    return () => { turn.current += 1; };
  }, [visit, ready, round]);
  const after = !loading && found.enabled && typeof found.next === 'string' ? found.next : null;
  const more = useCallback(async (): Promise<boolean> => {
    if (!after) return true;
    const mine = turn.current;
    const came = answered(await request<Partial<Discovery>>('GET', `/integrations/ravelry/discover?after=${encodeURIComponent(after)}`));
    if (mine !== turn.current || !isCurrent(visit)) return true;
    const answer = { ...came, items: listed(came.items, list.current, came.connection) };
    const { found: next, again, restart } = discoveryPaged(found, answer, after);
    setFound(next);
    if (restart) { setRound(value => value + 1); return true; }   // nothing of either is added to the other
    if (again) throw Object.assign(new Error('ravelry_more'), { detail: { retry_after: answer.retryAfter } });   // endless.waitOf
    return true;
  }, [after, found, visit]);
  const shown: DiscoveryList = loading ? { ...found, loading } : found;
  return after ? { ...shown, more } : shown;
}

/** ST-167: one store of covers for the whole tab, started anew for each signed-in look (account and visit). */
let store: Covers | null = null;
let storeFor = '';
function coversFor(who: string): Covers {
  if (!store) store = covers((path, signal) => fetchPicture(path, 'x-content-type-options', signal).then(({ data }) => data));
  if (who !== storeFor) { store.reset(); storeFor = who; }
  return store;
}

/** ST-167: a card's large picture, for a member with their own Ravelry connection. Its box keeps the photo's shape
 * from the start, so nothing moves when it comes; it is asked for as the card comes near the screen, and let go far
 * from it (covers.ts). A photo that cannot be had leaves a quiet box in the same place. */
export function RavelryCover({ cover, item, name }: { cover: Cover; item: number; name: string }) {
  const { t, visit } = useApp();
  const box = useRef<HTMLElement>(null);
  const [state, setState] = useState<string>('waiting');   // 'waiting', 'failed' or the picture's object URL
  const path = coverPath(cover, item);
  const who = `${visit.user ?? ''}:${visit.person ?? ''}`;
  useEffect(() => {
    const element = box.current;
    const shared = coversFor(who);
    const key = `${who}|${cover.via ?? ''}|${cover.list ?? 0}|${path}`;   // this look, connection and loading of the list
    const holder = { shown: (url: string) => setState(url), failed: () => setState('failed'), dropped: () => setState('waiting') };
    setState('waiting');
    if (!element || typeof IntersectionObserver === 'undefined') { shared.want(key, path, holder); return () => shared.leave(key); }
    const watch = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) shared.want(key, path, holder); else shared.near(key, false);
    }, { rootMargin: '400px 0px' });
    watch.observe(element);
    return () => { watch.disconnect(); shared.leave(key); };
  }, [path, who, cover.list, cover.via]);
  const label = fill(t('ravelryCoverOf'), { name });
  const shown = state !== 'waiting' && state !== 'failed';
  return (
    <figure ref={box} className="ravelry-cover" data-cover={cover.id} data-cover-state={shown ? 'shown' : state}>
      {shown ? <img src={state} alt={label} decoding="async" />
        : <div className="ravelry-cover-wait" role="img" aria-label={label} aria-busy={state === 'waiting'}>
          {state === 'failed' && <span>{t('ravelryPhotoUnavailable')}</span>}</div>}
      {cover.credit && <figcaption>{fill(t('ravelryPhotoBy'), { credit: cover.credit })}</figcaption>}
    </figure>
  );
}

/** While more patterns are still being asked for: one turning line, gone as soon as there is an answer of any kind. */
function Looking({ found }: { found: Discovery }) {
  const { t } = useApp();
  return found.loading ? <p className="loading-line" role="status" data-ravelry-loading>{t('ravelryLoadingMore')}</p> : null;
}

/** One pattern on Ravelry: its name, its designer, the day Ravelry gives it, what it costs if that is known, and the
 * way there. A known craft gives the card its own quiet colour (ST-158); the source line always says Ravelry.
 * ST-165: the source and craft above, the name and designer under them, then the facts as small chips. Where the page
 * offers the pattern's details (OpenRavelryDetails), the whole card opens them through its name, a real button; Open
 * on Ravelry stays a link of its own, in a new tab. The designer is credited as such, never as somebody who posted.
 * `saved`: in My Library's Ravelry favourites, the words for when the member saved it, as the first fact.
 * ST-191: `look` 'card' (the default) draws it as every other pattern is drawn on a pattern page (RecipeCard): its
 * picture, Ravelry where the file type would be, the name, the designer and the facts as chips. A card that opens the
 * details does so from anywhere on it, and Open on Ravelry is a small round link of its own in its corner; one that
 * cannot is itself the link to Ravelry. 'feed' keeps the card the Social feed reads as one of its posts. */
export function RavelryCard({ item, saved = '', look = 'card' }: { item: Found; saved?: string; look?: 'card' | 'feed' }) {
  const { t, language } = useApp();
  const open = useOpenRavelryDetails();
  const craft = craftOf(item.craft);
  const price = listedPrice(item, language);
  const facts = [saved, item.published ? fill(t('ravelryPublishedOn'), { date: day(item.published, language) }) : '',
    item.free === true ? t('ravelryFree') : price ? fill(t('ravelryListedPrice'), { price }) : ''].filter(Boolean);
  if (look === 'card') return (
    <RecipeCard recipe={{ id: String(item.id), title: item.name }}
      thumb={item.cover ? <RavelryCover cover={item.cover} item={item.id} name={item.name} /> : undefined}
      placeholder={<BookMarked size={40} strokeWidth={1.5} aria-hidden="true" />}
      badge={<><BookMarked size={12} aria-hidden="true" /> {t('ravelrySource')}</>}
      byline={item.credit ? fill(t('ravelryDesignedBy'), { name: item.credit }) : undefined}
      chips={[craft ? t(`craft_${craft}`) : '', ...facts].filter(Boolean)}
      className="ravelry-card" fade={false}
      wrapProps={{ className: 'ravelry-card-wrap', 'data-ravelry-item': item.id, 'data-source': 'ravelry', 'data-published': item.published ?? '',
        'data-craft': craft || undefined, 'data-price': price ? item.price ?? '' : undefined }}
      href={open ? undefined : item.url}
      onClick={open ? () => open({ id: item.id, name: item.name, url: item.url }) : undefined}
      cardProps={open ? { 'data-ravelry-details-of': item.id, 'aria-haspopup': 'dialog' } : { 'aria-label': fill(t('ravelryOpenNamed'), { name: item.name }) }}
      after={open && <a className="ravelry-item-link recipe-card-corner" href={item.url} target="_blank" rel="noreferrer"
        aria-label={fill(t('ravelryOpenNamed'), { name: item.name })} title={t('ravelryOpen')}><ExternalLink size={17} aria-hidden="true" /></a>} />
  );
  return (
    <article className={`ravelry-item${craft ? ` craft-card craft-card--${craft}` : ''}${open ? ' ravelry-item--opens' : ''}${item.cover ? ' ravelry-item--cover' : ''}`} data-ravelry-item={item.id} data-source="ravelry"
      data-published={item.published ?? ''} data-craft={craft || undefined} data-price={price ? item.price ?? '' : undefined}>
      {item.cover && <RavelryCover cover={item.cover} item={item.id} name={item.name} />}
      <p className="ravelry-source"><span className="ravelry-chip"><BookMarked size={14} aria-hidden="true" /> {t('ravelrySource')}</span>
        {craft && <span className="ravelry-chip ravelry-chip--craft">{t(`craft_${craft}`)}</span>}</p>
      <h3>{open
        ? <button type="button" className="ravelry-item-open" onClick={() => open({ id: item.id, name: item.name, url: item.url })}
            aria-haspopup="dialog" data-ravelry-details-of={item.id}>{item.name}</button>
        : item.name}</h3>
      {item.credit && <p className="ravelry-credit">{fill(t('ravelryDesignedBy'), { name: item.credit })}</p>}
      {facts.length > 0 && <ul className="ravelry-chips">{facts.map(fact => <li key={fact}>{fact}</li>)}</ul>}
      <a className="ravelry-item-link" href={item.url} target="_blank" rel="noreferrer" aria-label={fill(t('ravelryOpenNamed'), { name: item.name })}>
        {t('ravelryOpen')}<ExternalLink size={16} aria-hidden="true" /></a>
    </article>
  );
}

/** One quiet line when Ravelry has nothing to say, and nothing at all when it is not set up. A member whose own
 * connection has to be made again is told so, with the way to My Account, Connections: the app's key never stands in. */
function Quiet({ found }: { found: Discovery }) {
  const { t, visit } = useApp();
  if (!found.enabled || !found.unavailable || found.items.length) return null;
  if (found.unavailable === 'ravelry_reconnect') return (
    <div className="ravelry-reconnect" data-ravelry-quiet="reconnect">
      <p className="project-hint">{t('ravelryReconnectNeeded')}</p>
      <button type="button" className="project-button" onClick={() => connectionsWanted.set({ at: Date.now(), visit })}>{t('ravelryReconnect')}</button>
    </div>
  );
  return <p className="project-hint" data-ravelry-quiet>{t('ravelryQuiet')}</p>;
}

/** What goes under a dated list: the patterns that have no day of their own under a plain heading, and the one line
 * that says where all of them come from, the ones standing in the list above among them. */
export function RavelryInFeed({ found, by = { craft: '' } }: { found: Discovery; by?: Narrowing }) {
  const { t } = useApp();
  const items = narrowed(undated(found.items), by);
  if (found.loading) return <Looking found={found} />;
  if (!found.enabled || !found.items.length) return <Quiet found={found} />;
  if (!narrowed(found.items, by).length) return null;   // none of them stays under the chosen craft: no word about them either
  return (
    <>
      {items.length > 0 && (
        <section className="ravelry-group" data-ravelry-suggestions>
          <h3>{t('ravelrySuggestions')}</h3>
          <div className="ravelry-items">{items.map(item => <RavelryCard key={item.id} item={item} look="feed" />)}</div>
        </section>
      )}
      <p className="ravelry-note project-hint" data-ravelry-note>{t('ravelryAttribution')}</p>
    </>
  );
}

/** The whole seeded list, for a page that keeps the two sources next to each other: Community (cards, as its own
 * patterns), and Social (look 'feed'). */
export function RavelryFrom({ found, by = { craft: '' }, look = 'card' }: { found: Discovery; by?: Narrowing; look?: 'card' | 'feed' }) {
  const { t } = useApp();
  if (found.loading) return <Looking found={found} />;
  if (!found.enabled || !found.items.length) return <Quiet found={found} />;
  // ST-158: the page's own filters narrow these too, from what is already here; nothing is asked again.
  const items = narrowed(found.items, by);
  if (!items.length) return null;
  return (
    <section className={`ravelry-group${look === 'card' ? ' ravelry-group--cards' : ''}`} data-ravelry-from>
      <h2>{t('ravelryFromRavelry')}</h2>
      <div className={look === 'card' ? 'ravelry-items recipe-grid grid-medium' : 'ravelry-items'}>{items.map(item => <RavelryCard key={item.id} item={item} look={look} />)}</div>
      <p className="ravelry-note project-hint" data-ravelry-note>{t('ravelryAttribution')}</p>
    </section>
  );
}

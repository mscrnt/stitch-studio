/** Ravelry patterns as cards beside native Stitch Studio content, each marked with where it comes from. */
import { useEffect, useState } from 'react';
import { BookMarked, ExternalLink } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { request } from '../projects/api.ts';
import { fill } from '../projects/text.ts';
import { isCurrent } from '../offline/visit.ts';
import { answered, craftOf, day, listedPrice, narrowed, undated, NOTHING, type Discovery, type Found, type Narrowing } from './discovery.ts';
import { connectionsWanted } from './returned.ts';
import { useOpenRavelryDetails } from './PatternDetails.tsx';
import './ravelry.css';

/** Asked once for a page, not again for every look at it: the server keeps one answer for the installation. */
export function useDiscovery(ready = true): Discovery {
  const { visit } = useApp();
  const [found, setFound] = useState<Discovery>(NOTHING);
  const [loading, setLoading] = useState(ready);
  useEffect(() => {
    if (!ready) { setLoading(false); return undefined; }
    let active = true;
    setLoading(true);
    request<Partial<Discovery>>('GET', '/integrations/ravelry/discover')
      .then(answer => { if (active && isCurrent(visit)) setFound(answered(answer)); }, () => undefined)
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [visit, ready]);
  return loading ? { ...found, loading } : found;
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
 * `saved`: in My Library's Ravelry favourites, the words for when the member saved it, as the first fact. */
export function RavelryCard({ item, saved = '' }: { item: Found; saved?: string }) {
  const { t, language } = useApp();
  const open = useOpenRavelryDetails();
  const craft = craftOf(item.craft);
  const price = listedPrice(item, language);
  const facts = [saved, item.published ? fill(t('ravelryPublishedOn'), { date: day(item.published, language) }) : '',
    item.free === true ? t('ravelryFree') : price ? fill(t('ravelryListedPrice'), { price }) : ''].filter(Boolean);
  return (
    <article className={`ravelry-item${craft ? ` craft-card craft-card--${craft}` : ''}${open ? ' ravelry-item--opens' : ''}`} data-ravelry-item={item.id} data-source="ravelry"
      data-published={item.published ?? ''} data-craft={craft || undefined} data-price={price ? item.price ?? '' : undefined}>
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
          <div className="ravelry-items">{items.map(item => <RavelryCard key={item.id} item={item} />)}</div>
        </section>
      )}
      <p className="ravelry-note project-hint" data-ravelry-note>{t('ravelryAttribution')}</p>
    </>
  );
}

/** The whole seeded list, for a page that keeps the two sources next to each other: Community. */
export function RavelryFrom({ found, by = { craft: '' } }: { found: Discovery; by?: Narrowing }) {
  const { t } = useApp();
  if (found.loading) return <Looking found={found} />;
  if (!found.enabled || !found.items.length) return <Quiet found={found} />;
  // ST-158: the page's own filters narrow these too, from what is already here; nothing is asked again.
  const items = narrowed(found.items, by);
  if (!items.length) return null;
  return (
    <section className="ravelry-group" data-ravelry-from>
      <h2>{t('ravelryFromRavelry')}</h2>
      <div className="ravelry-items">{items.map(item => <RavelryCard key={item.id} item={item} />)}</div>
      <p className="ravelry-note project-hint" data-ravelry-note>{t('ravelryAttribution')}</p>
    </section>
  );
}

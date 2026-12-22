/** Ravelry patterns as cards beside native Stitch Studio content, each marked with where it comes from. */
import { useEffect, useState } from 'react';
import { BookMarked, ExternalLink } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { request } from '../projects/api.ts';
import { fill } from '../projects/text.ts';
import { isCurrent } from '../offline/visit.ts';
import { answered, day, undated, NOTHING, type Discovery, type Found } from './discovery.ts';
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

/** One pattern on Ravelry: its name, its designer, the day Ravelry gives it, and the way there. */
export function RavelryCard({ item }: { item: Found }) {
  const { t, language } = useApp();
  const facts = [item.published ? fill(t('ravelryPublishedOn'), { date: day(item.published, language) }) : '',
    item.craft === 'crochet' || item.craft === 'knitting' ? t(`craft_${item.craft}`) : '',
    item.free === true ? t('ravelryFree') : ''].filter(Boolean).join(' · ');
  return (
    <article className="ravelry-item" data-ravelry-item={item.id} data-source="ravelry" data-published={item.published ?? ''}>
      <p className="ravelry-source"><BookMarked size={14} aria-hidden="true" /> {t('ravelrySource')}</p>
      <h3>{item.name}</h3>
      {item.credit && <p className="ravelry-credit">{item.credit}</p>}
      {facts && <p className="project-hint">{facts}</p>}
      <a href={item.url} target="_blank" rel="noreferrer" aria-label={fill(t('ravelryOpenNamed'), { name: item.name })}>
        {t('ravelryOpen')}<ExternalLink size={16} aria-hidden="true" /></a>
    </article>
  );
}

/** One quiet line when Ravelry has nothing to say, and nothing at all when it is not set up. */
function Quiet({ found }: { found: Discovery }) {
  const { t } = useApp();
  if (!found.enabled || !found.unavailable || found.items.length) return null;
  return <p className="project-hint" data-ravelry-quiet>{t('ravelryQuiet')}</p>;
}

/** What goes under a dated list: the patterns that have no day of their own under a plain heading, and the one line
 * that says where all of them come from, the ones standing in the list above among them. */
export function RavelryInFeed({ found }: { found: Discovery }) {
  const { t } = useApp();
  const items = undated(found.items);
  if (found.loading) return <Looking found={found} />;
  if (!found.enabled || !found.items.length) return <Quiet found={found} />;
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
export function RavelryFrom({ found }: { found: Discovery }) {
  const { t } = useApp();
  if (found.loading) return <Looking found={found} />;
  if (!found.enabled || !found.items.length) return <Quiet found={found} />;
  return (
    <section className="ravelry-group" data-ravelry-from>
      <h2>{t('ravelryFromRavelry')}</h2>
      <div className="ravelry-items">{found.items.map(item => <RavelryCard key={item.id} item={item} />)}</div>
      <p className="ravelry-note project-hint" data-ravelry-note>{t('ravelryAttribution')}</p>
    </section>
  );
}

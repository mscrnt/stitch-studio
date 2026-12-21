/**
 * Home: this person's own shopping list in a few words, with the way to it. Nobody else's: the list is the person's
 * (app/backend/app/inventory/shopping.py), and nothing of it is kept on the device. Without a connection that is said,
 * instead of showing numbers from before, perhaps of somebody who used this browser earlier.
 */
import { useEffect, useState } from 'react';
import { ShoppingCart } from 'lucide-react';
import { useStatus } from '../offline/Offline.tsx';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { listShopping, type Entry } from './api.ts';

/** `quiet`: shown only while something is still to buy, as on Home, where an empty panel would only push the feed away. */
export default function ShoppingSummary({ onOpen, quiet = false }: { onOpen: () => void; quiet?: boolean }) {
  const { t, visit } = useApp();
  const { online } = useStatus();
  const [entries, setEntries] = useState<Entry[] | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    setEntries(null);
    setFailed(false);
    if (!online) return undefined;
    let current = true;
    listShopping().then(found => { if (current) setEntries(found); }, () => { if (current) setFailed(true); });
    return () => { current = false; };
  }, [online, visit]);

  const open = entries?.filter(entry => !entry.checked && !entry.received) ?? [];
  if (quiet && (!entries || !open.length)) return null;
  return (
    <section className="home-shopping" aria-label={t('homeShopping')} data-home-shopping={!online ? 'offline' : entries ? 'ready' : failed ? 'failed' : 'loading'}>
      <ShoppingCart size={22} aria-hidden="true" />
      <div>
        <h2>{t('homeShopping')}</h2>
        <p>{!online ? t('homeShoppingOffline') : failed ? t('homeShoppingFailed') : !entries ? t('loading')
          : open.length ? fill(t('homeShoppingOpen'), { n: open.length, names: open.slice(0, 3).map(entry => entry.name).join(', ') }) : t('homeShoppingEmpty')}</p>
      </div>
      <button type="button" className="project-button" onClick={onOpen} disabled={!online}>{t('homeShoppingShow')}</button>
    </section>
  );
}

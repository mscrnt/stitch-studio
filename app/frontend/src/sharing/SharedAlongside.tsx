/** ST-187: what others share with this person, among their own patterns in My patterns: so that they know it is there.
 * Drawn as they are, with the same folder and words; each opens as a share does, read only, where it can be
 * copied if the person who shared it allows that, and put in one of one's own folders. Online only, as every share. */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Users } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { useStatus } from '../offline/Offline.tsx';
import { isCurrent } from '../offline/visit.ts';
import { fileAddress, received, type Received } from './api.ts';
import { SharedViewer } from './SharedPage.tsx';
import RecipeCard from '../components/RecipeCard';
import { searchWords } from '../ravelry/RavelryAlongside.tsx';
import '../ravelry/ravelry.css';
import '../pages/Library.css';

const fold = (text: string) => text.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();

/** folder: '' for all, '@unfiled' for none, or a folder's id. hidden: other choices are on that a share has no answer to. */
export function SharedAlongside({ query, folder, hidden, refreshKey, gridClass, variant, onCount, onChanged, onOpenRecipe }: {
  query: string; folder: string; hidden: boolean; refreshKey: string; gridClass: string; variant: 'card' | 'list';
  onCount: (count: number) => void; onChanged: () => void; onOpenRecipe: (recipe: string) => void;
}) {
  const { t, visit } = useApp();
  const { online } = useStatus();
  const [shared, setShared] = useState<Received[]>([]);
  const [opened, setOpened] = useState<Received | null>(null);
  const waiting = useRef(new Map<string, string>()).current;
  const turn = useRef(0);
  // An answer for an earlier look, or for whoever was signed in before, is not shown.
  const load = useCallback(() => {
    const mine_ = ++turn.current;
    return received().then(found => {
      if (mine_ === turn.current && isCurrent(visit)) setShared(found.filter(item => item.kind === 'pattern'));
    }, () => { if (mine_ === turn.current) setShared([]); });
  }, [visit]);
  useEffect(() => { if (online) void load(); else { ++turn.current; setShared([]); } }, [online, load, refreshKey]);
  // A share that has ended closes; one put in another folder stays open while it is being looked at.
  useEffect(() => { setOpened(now => (now && !shared.some(item => item.id === now.id) ? null : now)); }, [shared]);
  const shown = useMemo(() => {
    if (hidden) return [];
    const words = searchWords(query).split(/\s+/).filter(Boolean).map(fold);
    return shared.filter(item => (folder === '' || (folder === '@unfiled' ? !item.folder_id : item.folder_id === folder))
      && words.every(word => fold(`${item.title} ${item.from}`).includes(word)));
  }, [shared, query, folder, hidden]);
  useEffect(() => { onCount(shown.length); }, [shown.length, onCount]);
  const viewer = opened && <SharedViewer key={opened.id} item={shared.find(item => item.id === opened.id) ?? opened} waiting={waiting} onOpenRecipe={onOpenRecipe}
    onClose={() => setOpened(null)} onGone={onChanged} onFiled={onChanged} />;   // onChanged asks for the list again
  if (!shown.length) return viewer || null;
  return (
    <section className="ravelry-group shared-alongside" data-shared-alongside aria-labelledby="shared-alongside-title">
      <h2 id="shared-alongside-title">{t('sharedWithYouTitle')} <span className="shared-alongside-count">({shown.length})</span></h2>
      {/* The same cards, in the same grid and size, as one's own patterns above. */}
      <div className={`recipe-grid ${gridClass}`}>
        {shown.map(item => (
          <RecipeCard key={item.id} recipe={{ id: item.id, title: item.title, file_type: item.file_type }} variant={variant}
            picture={item.cover ? fileAddress(item.id, item.cover) : undefined}
            byline={<><Users size={13} aria-hidden="true" /> {fill(t('shareFrom'), { name: item.from })}</>}
            onClick={() => setOpened(item)} cardProps={{ 'data-shared-pattern': item.id, 'aria-haspopup': 'dialog' }} />
        ))}
      </div>
      {viewer}
    </section>
  );
}

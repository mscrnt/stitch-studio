/** Patterns > Shared with me: the patterns other people share with this person now, as a collection beside one's own and
 * the Community. Nothing is copied: each one is read live, through the share, and stops the moment its share ends or a
 * block or hold takes it away. Adding one to one's own patterns is a choice made in the share itself. Inventory shares stay
 * in the shared area of Home. Online only. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { isCurrent } from '../offline/visit.ts';
import { useStatus } from '../offline/Offline.tsx';
import { explain, received, type Received } from '../sharing/api.ts';
import { SharedViewer } from '../sharing/SharedPage.tsx';
import '../sharing/sharing.css';

export default function SharedPatterns({ onOpenRecipe }: { onOpenRecipe: (recipe: string) => void }) {
  const { t, language, visit } = useApp();
  const { online } = useStatus();
  const [items, setItems] = useState<Received[] | null>(null);
  const [failed, setFailed] = useState('');
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<Received | null>(null);
  const waiting = useRef(new Map<string, string>()).current;
  const turn = useRef(0);
  const load = useCallback(async () => {
    const mine = ++turn.current;
    setBusy(true);
    try {
      const found = await received();
      // An answer for an earlier look, or for whoever was signed in before, is not shown.
      if (mine === turn.current && isCurrent(visit)) { setItems(found.filter(item => item.kind === 'pattern')); setFailed(''); }
    } catch (problem) { if (mine === turn.current && isCurrent(visit)) setFailed(explain(problem, t, 'shareLoadFailed')); }
    if (mine === turn.current) setBusy(false);
  }, [visit, language]);
  useEffect(() => { setItems(null); setOpen(null); if (online) void load(); return () => { turn.current += 1; }; }, [online, load]);
  return (
    <div className="projects-page shared-patterns" data-shared-patterns>
      <header className="projects-head">
        <div><h1>{t('patternsShared')}</h1><p>{t('patternsSharedIntro')}</p></div>
        {online && <button type="button" className="project-button" onClick={() => void load()} disabled={busy} data-refresh><RefreshCw size={16} aria-hidden="true" /> {t('refresh')}</button>}
      </header>
      {!online && <p className="project-hint" data-offline>{t('shareNeedsConnection')}</p>}
      {failed && <p className="project-error" role="alert">{failed} <button type="button" className="project-button" onClick={() => void load()}>{t('saveRetryNow')}</button></p>}
      {online && !items && !failed && <p role="status">{t('loading')}</p>}
      {online && items && (items.length ? (
        <ul className="shared-list shared-pattern-list" data-shared-pattern-list>{items.map(item => (
          <li key={item.id}>
            <button type="button" className="shared-entry" onClick={() => setOpen(item)} data-share={item.id}>
              <strong>{item.title}</strong>
              <span>{fill(t('shareFrom'), { name: item.from })} · {fill(t('shareVersionOf'), { version: item.version ?? '' })}</span>
              <span>{t(item.rights?.copy ? 'sharedPatternMayAdd' : 'shareViewOnly')}</span>
            </button>
          </li>
        ))}</ul>
      ) : <p className="project-hint" data-empty>{t('patternsSharedEmpty')}</p>)}
      {open && <SharedViewer key={open.id} item={open} waiting={waiting} onOpenRecipe={onOpenRecipe} onClose={() => setOpen(null)}
        onGone={() => { setItems(now => now?.filter(item => item.id !== open.id) ?? now); void load(); }} />}
    </div>
  );
}

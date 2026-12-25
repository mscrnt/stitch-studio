/** ST-158: Ravelry patterns found with the same words as somebody's own patterns, under them and clearly apart.
 *
 * Off until it is ticked, on every new look at the page, and nothing is kept as a setting. When it is on, the words of
 * the library's own search go to Ravelry by POST, so they are in no address, after a short pause in typing (at once
 * when the box is ticked). Unticking, other words, another person or leaving the page drop any answer still on its
 * way. A problem with Ravelry stays in this group: the library's own results never wait for it. */
import { useEffect, useRef, useState } from 'react';
import { useApp } from '../projects/app.ts';
import { request } from '../projects/api.ts';
import { fill } from '../projects/text.ts';
import { isCurrent } from '../offline/visit.ts';
import { RavelryCard } from './Discovery.tsx';
import { errorText } from './errors.ts';
import type { Found } from './discovery.ts';
import './ravelry.css';

const PAUSE = 600;   // ms of no typing before the words go to Ravelry
const MOST_WORDS = 200;   // what the server takes

interface Row { id: number; name: string; credit: string; url: string; free?: boolean | null }
interface Result { items: Row[]; page: number; pages: number; total: number }

/** Whether this installation's Ravelry discovery is on, as members may know it. */
export function useRavelryOn(): boolean {
  const { visit } = useApp();
  const [on, setOn] = useState(false);
  useEffect(() => {
    let active = true;
    request<{ enabled: boolean }>('GET', '/integrations/ravelry').then(value => { if (active && isCurrent(visit)) setOn(Boolean(value.enabled)); }, () => undefined);
    return () => { active = false; };
  }, [visit]);
  return on;
}

/** The box beside the library's search. */
export function IncludeRavelry({ checked, onChange }: { checked: boolean; onChange: (checked: boolean) => void }) {
  const { t } = useApp();
  return (
    <label className="ravelry-include" data-include-ravelry>
      <input type="checkbox" checked={checked} onChange={event => onChange(event.target.checked)} />
      <span>{t('ravelryInclude')}</span>
    </label>
  );
}

/** The words as the server takes them: spaces made single, at most 200 characters, or '' for none. */
export const searchWords = (query: string) => {
  const words = query.split(/\s+/).filter(Boolean).join(' ');
  return words.length <= MOST_WORDS ? words : '';
};

/** The From Ravelry group under the library's results, with pages of its own. */
export function RavelryAlongside({ query, on, gridClass = 'grid-medium' }: { query: string; on: boolean; gridClass?: string }) {
  const { t, visit } = useApp();
  const words = on ? searchWords(query) : '';
  const [result, setResult] = useState<Result | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const turn = useRef(0);
  const ticked = useRef(on);

  const ask = async (page: number) => {
    const ticket = ++turn.current;
    setBusy(true);
    setError('');
    try {
      const answer = await request<Result>('POST', '/integrations/ravelry/search', { kind: 'patterns', query: words, page });
      if (turn.current === ticket && isCurrent(visit)) setResult(answer);
    } catch (problem) {
      if (turn.current === ticket && isCurrent(visit)) { setResult(null); setError(errorText(t, problem)); }
    } finally {
      if (turn.current === ticket && isCurrent(visit)) setBusy(false);
    }
  };

  useEffect(() => {
    const justTicked = on && !ticked.current;
    ticked.current = on;
    turn.current += 1;   // whatever was on its way belongs to other words
    setResult(null);
    setError('');
    setBusy(false);
    if (!words) return undefined;
    const timer = window.setTimeout(() => void ask(1), justTicked ? 0 : PAUSE);
    return () => { window.clearTimeout(timer); turn.current += 1; };
  }, [words, visit]);   // eslint-disable-line react-hooks/exhaustive-deps

  if (!words) return null;
  const found: Found[] = (result?.items ?? []).map(item => ({ ...item, free: item.free ?? null, craft: '', published: null }));
  return (
    <section className="ravelry-group ravelry-alongside" data-ravelry-search aria-busy={busy}>
      <h2>{t('ravelryFromRavelry')}</h2>
      {busy && <p className="loading-line" role="status" data-ravelry-loading>{t('ravelryLoadingMore')}</p>}
      {error && <p className="project-hint" role="alert" data-ravelry-error>{error}</p>}
      {result && !busy && !found.length && <p className="project-hint" data-ravelry-none>{t('noResults')}</p>}
      {found.length > 0 && <div className={`ravelry-items recipe-grid ${gridClass}`}>{found.map(item => <RavelryCard key={item.id} item={item} />)}</div>}
      {result && result.pages > 1 && (
        <nav className="ravelry-pages" aria-label={t('ravelryPages')}>
          <button type="button" className="project-button" disabled={busy || result.page <= 1} onClick={() => void ask(result.page - 1)}>{t('previousPage')}</button>
          <span>{fill(t('ravelryPageOf'), { page: result.page, pages: result.pages })}</span>
          <button type="button" className="project-button" disabled={busy || result.page >= Math.min(result.pages, 1000)} onClick={() => void ask(result.page + 1)}>{t('nextPage')}</button>
        </nav>
      )}
      {found.length > 0 && <p className="ravelry-note project-hint" data-ravelry-note>{t('ravelryAttribution')}</p>}
    </section>
  );
}

/** ST-167: the Community catalog a page at a time, narrowed by the server as the choice changes: for members
 * (CommunityPage, POST /api/community/page) and guests (GuestPage, POST /api/public/community/page) alike.
 *
 * What counts is the choice as it is shown now. The moment it changes, before the short pause for typing is over,
 * nothing asked under the earlier choice changes the list any more, its facets or its cursor, and its cursor is never
 * offered for the new one: a cursor is kept together with the choice it belongs to. The list shown meanwhile is the
 * earlier one, narrowed on the page at once (Catalog). A later page that failed reaches endless loading, which keeps
 * the cards and the cursor; a first page that failed is the page's to say. A refusal that `ends` the list (guests shut
 * out, say) ends it from any page, a later one too: nothing of it stays, no cursor and no retry. */
import { useCallback, useEffect, useRef, useState } from 'react';
import type { Step } from '../social/endless.ts';
import type { Choice } from './Catalog.tsx';
import type { Facet } from './api.ts';

export interface CatalogAnswer<E> { entries: E[]; next: string | null; facets?: Partial<Record<Facet, string[]>> }
export type PageBody = { limit: number; after?: string; words?: string } & Partial<Record<Facet, string>>;

/** What a page of the catalog is asked with: the words and the filters chosen, and the cursor of the page before. */
export const pageBody = (choice: Choice, after?: string): PageBody => ({
  limit: 24, words: choice.search,
  ...Object.fromEntries(Object.entries(choice.chosen).filter(([, value]) => value)), ...(after ? { after } : {}),
});

/** The pause in typing before words are asked of the server; a filter waits as long, the first look not at all. */
export const PAUSE = 300;

export function useCatalogPages<E extends { id: string }>(ask: (body: PageBody) => Promise<CatalogAnswer<E>>, choice: Choice, on: boolean,
  came?: (entries: E[]) => void, ends?: (reason: unknown) => boolean) {
  const key = JSON.stringify(choice);
  const shown = useRef(key);
  shown.current = key;   // as the page is drawn: from this moment an answer for another choice is thrown away
  const turn = useRef(0);
  const asking = useRef({ ask, came, ends });
  asking.current = { ask, came, ends };
  const [entries, setEntries] = useState<E[] | null>(null);
  const [paging, setPaging] = useState<{ key: string; next: string | null }>({ key, next: null });
  const [facets, setFacets] = useState<Partial<Record<Facet, string[]>>>({});
  const [failed, setFailed] = useState<unknown>(null);

  /** The first page for the choice as it is now (`after` absent), or the one after it. */
  const askPage = useCallback(async (after?: string): Promise<boolean> => {
    const mine = after ? turn.current : ++turn.current;
    const current = () => mine === turn.current && key === shown.current;
    try {
      const answer = await asking.current.ask(pageBody(choice, after));
      if (!current()) return true;
      asking.current.came?.(answer.entries);
      setEntries(now => (after && now ? [...now, ...answer.entries.filter(entry => !now.some(known => known.id === entry.id))] : answer.entries));
      setPaging({ key, next: answer.next });
      setFacets(answer.facets ?? {});
      setFailed(null);
      return true;
    } catch (reason) {
      if (!current()) return true;
      if (asking.current.ends?.(reason)) {   // from any page: the list, its cursor and its facets go at once
        turn.current += 1;
        setEntries(null);
        setPaging({ key, next: null });
        setFacets({});
        setFailed(reason);
        return true;
      }
      if (after) throw reason;   // trouble of the moment: the cards and the cursor stay, endless loading asks again
      setFailed(reason);
      return false;
    }
  }, [key]);   // eslint-disable-line react-hooks/exhaustive-deps -- `choice` is `key`

  const first = entries === null;
  useEffect(() => {
    if (!on) return undefined;
    turn.current += 1;   // nothing asked before this choice counts any more, also before the pause is over
    const timer = setTimeout(() => void askPage(), first ? 0 : PAUSE);
    return () => { clearTimeout(timer); };
  }, [on, key]);   // eslint-disable-line react-hooks/exhaustive-deps

  const next = paging.key === key ? paging.next : null;   // never the cursor of another choice
  const step: Step | null = on && next ? { key: `community:${next}`, run: () => askPage(next) } : null;
  const reload = useCallback(() => void askPage(), [askPage]);
  return { entries, setEntries, failed, facets, next, step, reload };
}

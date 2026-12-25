/** The list of Community patterns with its search, the same for members and for guests. */
import { useCallback, useMemo, useState, type ReactNode } from 'react';
import { BookOpen, GitFork, SlidersHorizontal, Users } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { Field } from '../stash/parts.tsx';
import ScrollChrome from '../components/ScrollChrome.tsx';
import type { Facts } from './api.ts';
import { craftOf, day, type Narrowing } from '../ravelry/discovery.ts';
import { languageName } from './Pattern.tsx';
import '../components/CollectionToolbar.css';
import '../ravelry/ravelry.css';   // ST-179: the same chips and craft tones as a Ravelry card, for guests too
import './community.css';

const FILTERS = ['craft', 'difficulty', 'language', 'terminology'] as const;
type Filter = typeof FILTERS[number];
/** ST-158: what narrows the page, kept by the page, so that its other lists (Ravelry's) follow the same choice. */
export interface Choice { search: string; chosen: Record<Filter, string> }
const NAME: Record<Filter, string> = { craft: 'communityCraft', difficulty: 'detail_difficulty', language: 'communityLanguage', terminology: 'detail_terminology' };
const NONE: Record<Filter, string> = { craft: '', difficulty: '', language: '', terminology: '' };
export const NO_CHOICE: Choice = { search: '', chosen: NONE };
/** The choice as the page's Ravelry patterns can follow it: only a craft can be known for them. */
export const ravelryNarrowing = ({ search, chosen }: Choice): Narrowing => ({
  craft: craftOf(chosen.craft), words: search,
  unknownToRavelry: Boolean(chosen.difficulty || chosen.language || chosen.terminology || (chosen.craft && !craftOf(chosen.craft))),
});
const fold = (text: string) => text.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();

/** ST-179: the picture at the top of a card. Its box is there from the start, so the card does not move when the picture
 * comes; one that cannot be had takes its box away. The card's words name it, so the picture itself says nothing. */
/** ST-183: every card has the same square, so every card is the same size: the pattern's picture, or a quiet box. */
function Cover({ src }: { src?: string }) {
  const [gone, setGone] = useState(false);
  if (!src || gone) return <span className="community-cover community-cover--none" aria-hidden="true" data-cover-none><BookOpen size={44} strokeWidth={1.5} /></span>;
  return <span className="community-cover"><img src={src} alt="" loading="lazy" decoding="async" onError={() => setGone(true)} /></span>;
}

export function Catalog<Item extends Omit<Facts, 'version'> & { id: string }>({ entries, failed, online = true, onRetry, onOpen, mark, leading, choice: given, onChoice, offered, beside = 0, cover }: {
  entries: Item[] | null; failed: string; online?: boolean; onRetry: () => void; onOpen: (entry: Item) => void;
  /** ST-179: where a card's picture is, for a pattern that has one. */
  cover?: (entry: Item) => string;
  /** The page's choice, when the page keeps it (ST-158); otherwise the list keeps its own. */
  choice?: Choice; onChoice?: (choice: Choice) => void;
  /** More values a filter may offer, such as the crafts of the page's Ravelry patterns. */
  offered?: Partial<Record<Filter, string[]>>;
  /** How many matching patterns another group on the page shows, such as From Ravelry (ST-158 r2): then an empty
   * list says so of itself in one line, and the page as a whole is not called empty. */
  beside?: number;
  /** What goes first in the bar above the list, such as the places of the page. */
  leading?: ReactNode;
  /** What else a card says. */
  mark?: (entry: Item) => ReactNode;
}) {
  const { t, language } = useApp();
  const [own, setOwn] = useState(NO_CHOICE);
  const { search, chosen } = given ?? own;
  const choose = (next: Choice) => (onChoice ?? setOwn)(next);
  const setSearch = (value: string) => choose({ search: value, chosen });
  const setChosen = (value: Record<Filter, string>) => choose({ search, chosen: value });
  const [open, setOpen] = useState(false);
  const label = useCallback((filter: Filter, value: string) => (filter === 'language' ? languageName(value, language) : t(`${filter}_${value}`)), [language, t]);
  const shown = useMemo(() => {
    const words = fold(search).split(/\s+/).filter(Boolean);
    return entries?.filter(entry => FILTERS.every(filter => !chosen[filter] || entry[filter] === chosen[filter])
      && words.every(word => fold(`${entry.title} ${entry.summary} ${entry.attribution}`).includes(word)));
  }, [entries, search, chosen]);
  const active = FILTERS.filter(filter => chosen[filter]).length;
  const filtered = Boolean(search.trim()) || active > 0;
  return (
    <>
      {/* One bar, as on Home: search is always in it, and the choices that narrow the list wait behind one button, with the
        * number that are on. It slides away while somebody reads down the list and comes back on a small push up. */}
      <ScrollChrome className="community-chrome" label={t('communitySearch')}>
      {leading}
      <div className="community-search" role="search">
        <div className="community-search-row">
          <label className="project-field community-search-field">
            <span className="visually-hidden">{t('communitySearch')}</span>
            <input type="search" value={search} maxLength={200} placeholder={t('communitySearch')} onChange={event => setSearch(event.target.value)} />
          </label>
          <button type="button" className={`collection-filter-btn ${open || active ? 'active' : ''}`} data-filters aria-expanded={open}
            aria-controls="community-filter-panel" aria-label={active ? fill(t('filtersCount'), { n: String(active) }) : t('filters')}
            onClick={() => setOpen(now => !now)}>
            <SlidersHorizontal size={18} aria-hidden="true" /><span>{t('filters')}</span>
            {active > 0 && <span className="collection-filter-count" aria-hidden="true">{active}</span>}
          </button>
        </div>
        {open && (
          <div className="community-filters" id="community-filter-panel">
            {FILTERS.map(filter => (
              <Field key={filter} label={t(NAME[filter])}>
                <select value={chosen[filter]} data-filter={filter} onChange={event => setChosen({ ...chosen, [filter]: event.target.value })}>
                  <option value="">{t('communityAll')}</option>
                  {[...new Set([...(entries ?? []).map(entry => entry[filter]), ...(offered?.[filter] ?? []), chosen[filter]])].filter(Boolean).sort().map(value => (
                    <option key={value} value={value}>{label(filter, value)}</option>))}
                </select>
              </Field>
            ))}
          </div>
        )}
      </div>
      </ScrollChrome>
      {failed && <p className="project-error" role="alert">{failed} <button type="button" onClick={onRetry} disabled={!online}>{t('saveRetryNow')}</button></p>}
      {!entries && !failed && <p role="status">{t('loading')}</p>}
      {shown?.length === 0 && (beside > 0 ? (
        <p className="project-hint community-none-here" data-none-here>
          {t(filtered ? 'communityNoneHere' : 'communityNone')}{' '}
          {filtered && <button type="button" className="project-button" data-clear-filters onClick={() => choose(NO_CHOICE)}>{t('clearFiltersBtn')}</button>}
        </p>
      ) : (
        <div className="projects-empty">
          <p>{t(filtered ? 'communityNoneFound' : 'communityNone')}</p>
          {filtered && <button type="button" className="project-button" data-clear-filters onClick={() => choose(NO_CHOICE)}>{t('clearFiltersBtn')}</button>}
        </div>
      ))}
      <ul className="projects-grid community-list">
        {shown?.map(entry => {
          // ST-179: as a Ravelry pattern's card: its picture, where it is from and its craft, the name, whose it is, and
          // a few facts. The whole card stays one button that opens the pattern.
          const facts = [entry.shared ? fill(t('communityAddedOn'), { date: day(entry.shared, language) }) : '',
            entry.difficulty ? t(`difficulty_${entry.difficulty}`) : '', languageName(entry.language, language),
            entry.terminology ? t(`terminology_${entry.terminology}`) : ''].filter(Boolean);
          const pictured = Boolean(entry.cover && cover);
          return (
            <li key={entry.id}>
              <button type="button" className={`community-card${entry.craft === 'crochet' || entry.craft === 'knitting' ? ` craft-card craft-card--${entry.craft}` : ''}${pictured ? ' community-card--cover' : ''}`}
                data-entry={entry.id} data-craft={entry.craft} data-cover={pictured || undefined} onClick={() => onOpen(entry)}>
                <Cover src={pictured && cover ? cover(entry) : undefined} />
                <span className="community-source">
                  <span className="ravelry-chip"><Users size={14} aria-hidden="true" /> {t('communitySource')}</span>
                  <span className="ravelry-chip ravelry-chip--craft">{t(`craft_${entry.craft}`)}</span>
                  {entry.remix_of && <span className="ravelry-chip" data-remix-badge><GitFork size={13} aria-hidden="true" /> {t('lineageKind_remix')}</span>}
                </span>
                <strong lang={entry.language}>{entry.title}</strong>
                <span className="community-credit">{entry.attribution ? fill(t('communityBy'), { name: entry.attribution }) : ''}</span>
                <span className="community-summary" lang={entry.language}>{entry.summary}</span>
                <span className="community-badges">{facts.map(fact => <span key={fact} className="community-fact">{fact}</span>)}
                  {!entry.tested && <small className="community-fact" data-untested>{t('communityUntested')}</small>}</span>
                {mark?.(entry)}
              </button>
            </li>
          );
        })}
      </ul>
    </>
  );
}

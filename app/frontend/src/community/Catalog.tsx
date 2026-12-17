/** The list of Community patterns with its search, the same for members and for guests. */
import { useCallback, useMemo, useState, type ReactNode } from 'react';
import { useApp } from '../projects/app.ts';
import { Field } from '../stash/parts.tsx';
import type { Facts } from './api.ts';
import { Badges, languageName } from './Pattern.tsx';
import './community.css';

const FILTERS = ['craft', 'difficulty', 'language', 'terminology'] as const;
type Filter = typeof FILTERS[number];
const NAME: Record<Filter, string> = { craft: 'communityCraft', difficulty: 'detail_difficulty', language: 'communityLanguage', terminology: 'detail_terminology' };
const NONE: Record<Filter, string> = { craft: '', difficulty: '', language: '', terminology: '' };
const fold = (text: string) => text.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();

export function Catalog<Item extends Omit<Facts, 'version'>>({ entries, failed, online = true, onRetry, onOpen, mark }: {
  entries: Item[] | null; failed: string; online?: boolean; onRetry: () => void; onOpen: (entry: Item) => void;
  /** What else a card says. */
  mark?: (entry: Item) => ReactNode;
}) {
  const { t, language } = useApp();
  const [search, setSearch] = useState('');
  const [chosen, setChosen] = useState(NONE);
  const label = useCallback((filter: Filter, value: string) => (filter === 'language' ? languageName(value, language) : t(`${filter}_${value}`)), [language, t]);
  const shown = useMemo(() => {
    const words = fold(search).split(/\s+/).filter(Boolean);
    return entries?.filter(entry => FILTERS.every(filter => !chosen[filter] || entry[filter] === chosen[filter])
      && words.every(word => fold(`${entry.title} ${entry.summary} ${entry.attribution}`).includes(word)));
  }, [entries, search, chosen]);
  const filtered = Boolean(search.trim()) || FILTERS.some(filter => chosen[filter]);
  return (
    <>
      <div className="community-filters" role="search">
        <Field label={t('communitySearch')}><input type="search" value={search} maxLength={200} onChange={event => setSearch(event.target.value)} /></Field>
        {FILTERS.map(filter => (
          <Field key={filter} label={t(NAME[filter])}>
            <select value={chosen[filter]} data-filter={filter} onChange={event => setChosen({ ...chosen, [filter]: event.target.value })}>
              <option value="">{t('communityAll')}</option>
              {[...new Set([...(entries ?? []).map(entry => entry[filter]), chosen[filter]])].filter(Boolean).sort().map(value => (
                <option key={value} value={value}>{label(filter, value)}</option>))}
            </select>
          </Field>
        ))}
      </div>
      {failed && <p className="project-error" role="alert">{failed} <button type="button" onClick={onRetry} disabled={!online}>{t('saveRetryNow')}</button></p>}
      {!entries && !failed && <p role="status">{t('loading')}</p>}
      {shown?.length === 0 && (
        <div className="projects-empty">
          <p>{t(filtered ? 'communityNoneFound' : 'communityNone')}</p>
          {filtered && <button type="button" className="project-button" onClick={() => { setSearch(''); setChosen(NONE); }}>{t('clearFiltersBtn')}</button>}
        </div>
      )}
      <ul className="projects-grid community-list">
        {shown?.map(entry => (
          <li key={entry.id}>
            <button type="button" className="community-card" data-entry={entry.id} onClick={() => onOpen(entry)}>
              <strong lang={entry.language}>{entry.title}</strong>
              <span lang={entry.language}>{entry.summary}</span>
              <Badges entry={entry} />
              {!entry.tested && <small>{t('communityUntested')}</small>}
              {mark?.(entry)}
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

/** A catalog pattern to read before deciding, and where a copy came from. */
import { ShieldCheck, TriangleAlert, UserRound } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import PatternText from '../library/PatternText.tsx';
import { DetailsList } from '../library/DetailsFields.tsx';
import { getLanguageLocale } from '../utils/translations.js';
import type { Facts, Full } from './api.ts';
import './community.css';

/** The name of a language in the language of the app. */
export const languageName = (code: string, language: string): string => {
  try { return new Intl.DisplayNames([getLanguageLocale(language)], { type: 'language' }).of(code) ?? code; } catch { return code; }
};

/** A guest is not told the number of the version. */
type Shown = Omit<Facts, 'version'> & { version?: number };

export function Badges({ entry }: { entry: Shown }) {
  const { t, language } = useApp();
  return (
    <span className="community-badges">
      <span className="project-badge">{t(`craft_${entry.craft}`)}</span>
      {entry.difficulty && <span className="project-badge">{t(`difficulty_${entry.difficulty}`)}</span>}
      <span className="project-badge">{languageName(entry.language, language)}</span>
      {entry.terminology && <span className="project-badge">{t(`terminology_${entry.terminology}`)}</span>}
    </span>
  );
}

function Terms({ name, terms, permission }: { name: string; terms: string; permission: string }) {
  const { t } = useApp();
  return (
    <details className="iw-details community-terms">
      <summary>{t('communityTerms')}: {name}</summary>
      <p>{permission}</p>
      <p className="community-terms-text">{terms}</p>
    </details>
  );
}

export default function Pattern({ entry }: { entry: Shown & Full }) {
  const { t, language } = useApp();
  const facts: [string, string][] = [
    [t('communityCraft'), t(`craft_${entry.craft}`)], [t('communityLanguage'), languageName(entry.language, language)],
    [t('communityField_attribution'), entry.attribution],
  ];
  if (entry.version) facts.push([t('communityVersion'), String(entry.version)]);
  // Whose it is and where it is from is said once.
  const { designer, source_name, source_url } = entry.details;
  const details = { ...entry.details, designer: designer === entry.attribution ? '' : designer, source_name: source_name === entry.attribution && !source_url ? '' : source_name };
  return (
    <>
      <p lang={entry.language}>{entry.summary}</p>
      {entry.tested ? <p className="project-hint"><ShieldCheck size={16} aria-hidden="true" /> {t('communityTested')}</p> : (
        <p className="project-note community-untested"><TriangleAlert size={18} aria-hidden="true" /><span><strong>{t('communityUntested')}.</strong> {t('communityUntestedText')}</span></p>
      )}
      {entry.language !== language && <p className="project-hint">{fill(t('communityOtherLanguage'), { language: languageName(entry.language, language) })}</p>}
      <dl className="lot-facts">{facts.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
      <DetailsList value={details} />
      <Terms name={entry.terms_name} terms={entry.terms} permission={entry.permission} />
      <div className="community-text" lang={entry.language}><PatternText content={entry.content} format={entry.format} prefix="community" below={2} /></div>
    </>
  );
}

export interface Origin { entry_id: string; version: number; title: string; attribution: string; permission: string; terms_name: string; terms: string; tested: boolean }

/** On the page of a personal copy. It says the same when the copy or the catalog changes. */
export function CopyOrigin({ origin }: { origin: Origin }) {
  const { t } = useApp();
  return (
    <div className="copy-origin">
      <p><UserRound size={15} aria-hidden="true" /> {t('onlyYouText')}</p>
      <p>{fill(t('copyFrom'), { title: origin.title, version: origin.version })} · {origin.attribution}</p>
      {!origin.tested && <p>{t('communityUntested')}</p>}
      <Terms name={origin.terms_name} terms={origin.terms} permission={origin.permission} />
    </div>
  );
}

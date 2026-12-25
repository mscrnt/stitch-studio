/** A catalog pattern to read before deciding, and where a copy came from. */
import { FileText, ShieldCheck, TriangleAlert, UserRound } from 'lucide-react';
import { useState } from 'react';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import PatternText from '../library/PatternText.tsx';
import { DetailsList } from '../library/DetailsFields.tsx';
import { getLanguageLocale } from '../utils/translations.js';
import { day } from '../ravelry/discovery.ts';
import Lineage from '../publishing/Lineage.tsx';
import { PassedOnReader } from '../library/PassedOn.tsx';
import { PassedCharts } from '../library/PassedCharts.tsx';
import type { Facts, Full } from './api.ts';
import './community.css';

/** The name of a language in the language of the app. */
export const languageName = (code: string, language: string): string => {
  try { return new Intl.DisplayNames([getLanguageLocale(language)], { type: 'language' }).of(code) ?? code; } catch { return code; }
};

/** A guest is not told the number of the version. */
type Shown = Omit<Facts, 'version'> & { version?: number };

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

/** `file`: where each file of a PDF or picture version is read; without it, only their names. `native`: where its written pattern is.
 * `cover`: where its picture is (ST-179), shown first, as a Ravelry pattern's photos are. */
export default function Pattern({ entry, file, native, nativeLoad, cover }: {
  entry: Shown & Full; file?: (position: number) => string; native?: string; nativeLoad?: (address: string) => Promise<ArrayBuffer>; cover?: string;
}) {
  const { t, language } = useApp();
  const facts: [string, string][] = [
    [t('communityCraft'), t(`craft_${entry.craft}`)], [t('communityLanguage'), languageName(entry.language, language)],
    [t('communityField_attribution'), entry.attribution],
  ];
  if (entry.shared) facts.push([t('communityAdded'), day(entry.shared, language)]);
  if (entry.version) facts.push([t('communityVersion'), String(entry.version)]);
  // Whose it is and where it is from is said once.
  const { designer, source_name, source_url } = entry.details;
  const details = { ...entry.details, designer: designer === entry.attribution ? '' : designer, source_name: source_name === entry.attribution && !source_url ? '' : source_name };
  const [pictured, setPictured] = useState(true);
  return (
    <>
      {/* ST-179: the picture first, then whose it is and what it is, then the words about it. */}
      {cover && entry.cover && pictured && (
        <figure className="community-hero" data-community-cover>
          <img src={cover} alt={fill(t('communityCoverOf'), { title: entry.title })} decoding="async" onError={() => setPictured(false)} />
        </figure>
      )}
      <dl className="lot-facts community-facts">{facts.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
      <p lang={entry.language}>{entry.summary}</p>
      {entry.tested ? <p className="project-hint"><ShieldCheck size={16} aria-hidden="true" /> {t('communityTested')}</p> : (
        <p className="project-note community-untested"><TriangleAlert size={18} aria-hidden="true" /><span><strong>{t('communityUntested')}.</strong> {t('communityUntestedText')}</span></p>
      )}
      {entry.language !== language && <p className="project-hint">{fill(t('communityOtherLanguage'), { language: languageName(entry.language, language) })}</p>}
      <DetailsList value={details} />
      <Terms name={entry.terms_name} terms={entry.terms} permission={entry.permission} />
      {entry.lineage && entry.lineage.length > 0 && <Lineage steps={entry.lineage} />}
      {typeof entry.native === 'object' && entry.native && native && <PassedOnReader native={entry.native} address={native} load={nativeLoad} />}
      <PassedCharts charts={entry.charts} address={native ? position => native.replace('/native/', `/charts/${position}/`) : undefined}
        cropAddress={native ? position => native.replace('/native/', `/chart-previews/${position}/`) : undefined} load={nativeLoad} />
      {entry.allows && <p className="project-hint" data-allows>{t(entry.allows.remix ? (entry.allows.publish ? 'communityAllowsPublish' : 'communityAllowsRemix') : 'communityAllowsNothing')}</p>}
      {(entry.instructions ?? 'text') === 'text' ? (
        <div className="community-text" lang={entry.language}><PatternText content={entry.content} format={entry.format} prefix="community" below={2} /></div>
      ) : (
        <div className="publish-files" data-community-files={entry.instructions}>
          {(entry.files ?? []).map(item => item.role === 'pdf' ? (
            file ? <p key={item.position}><a className="project-button" href={file(item.position)} target="_blank" rel="noopener noreferrer"><FileText size={16} aria-hidden="true" /> {t('shareOpenPdf')}</a></p>
              : <p key={item.position} className="project-hint">{fill(t('shareFilePdf'), { name: item.filename })}</p>
          ) : file ? <img key={item.position} src={file(item.position)} alt={fill(t('sharePageAlt'), { number: item.position + 1, title: entry.title })} loading="lazy" />
            : <p key={item.position} className="project-hint">{item.filename}</p>)}
        </div>
      )}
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

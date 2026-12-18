/** Exactly what a submission sends, or sent: the words or the files, the public credit, the terms, and where it comes from. */
import { FileText } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import PatternText from '../library/PatternText.tsx';
import { DetailsList } from '../library/DetailsFields.tsx';
import { languageName } from '../community/Pattern.tsx';
import type { Snapshot as Sent } from './api.ts';
import Lineage from './Lineage.tsx';
import { PassedOnReader } from '../library/PassedOn.tsx';
import { PassedCharts } from '../library/PassedCharts.tsx';

/** `file`: where each file can be read, or nothing when it is not sent yet. `native`: where its written pattern is, below /api. */
export default function Snapshot({ shown, file, native }: { shown: Sent; file?: (position: number) => string; native?: string }) {
  const { t, language } = useApp();
  const facts: [string, string][] = [
    [t('publishInstructions'), t(`publishInstructions_${shown.instructions}`)], [t('communityCraft'), t(`craft_${shown.craft}`)],
    [t('communityLanguage'), languageName(shown.language, language)], [t('communityField_attribution'), shown.attribution],
    [t('publishOthersMay'), [shown.others_may.remix && t('publishOthers_remix'), shown.others_may.publish && t('publishOthers_publish')].filter(Boolean).join(', ') || t('publishOthers_none')],
  ];
  return (
    <div className="publish-snapshot" data-snapshot={shown.instructions}>
      <h3 lang={shown.language}>{shown.title}</h3>
      <p lang={shown.language}>{shown.summary}</p>
      <dl className="lot-facts">{facts.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
      <DetailsList value={shown.details} />
      <details className="iw-details community-terms">
        <summary>{t('communityTerms')}: {shown.terms_name}</summary>
        <p>{shown.permission}</p>
        <p className="community-terms-text">{shown.terms}</p>
      </details>
      <Lineage steps={shown.lineage} />
      {shown.native && <PassedOnReader native={shown.native} address={native} />}
      <PassedCharts charts={shown.charts} address={native ? position => native.replace('/native/', '/charts/') + `/${position}` : undefined}
        cropAddress={native ? position => native.replace('/native/', '/chart-previews/') + `/${position}` : undefined} />
      {shown.instructions === 'text' ? (
        <div className="community-text" lang={shown.language}><PatternText content={shown.content} format={shown.format} prefix="publish" below={2} /></div>
      ) : (
        <div className="publish-files" data-files>
          {shown.files.map(item => item.role === 'pdf' ? (
            file ? <p key={item.position}><a className="project-button" href={file(item.position)} target="_blank" rel="noopener noreferrer"><FileText size={16} aria-hidden="true" /> {t('shareOpenPdf')}</a></p>
              : <p key={item.position} className="project-hint">{fill(t('shareFilePdf'), { name: item.filename })}</p>
          ) : file ? <img key={item.position} src={file(item.position)} alt={fill(t('sharePageAlt'), { number: item.position + 1, title: shown.title })} loading="lazy" />
            : null)}
          {!file && shown.instructions === 'images' && <p className="project-hint">{fill(t('shareFilePictures'), { count: shown.files.length })}</p>}
        </div>
      )}
    </div>
  );
}

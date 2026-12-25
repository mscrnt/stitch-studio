/** What one person sees of something shared with them. The owner's preview shows the same, before there is a share to fetch files with. */
import { useEffect, useState } from 'react';
import { FileText, ShieldQuestion, UserRound } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import type { TextFormat } from '../projects/types.ts';
import PatternText from '../library/PatternText.tsx';
import { DetailsList } from '../library/DetailsFields.tsx';
import type { Details } from '../library/api.ts';
import Lineage from '../publishing/Lineage.tsx';
import { PassedOnReader } from '../library/PassedOn.tsx';
import { PassedCharts } from '../library/PassedCharts.tsx';
import { explain, fileAddress, fileText, nativeAddress, pictureAddress, RIGHTS, type CommunityTerms, type Shown, type ShownItem, type ShownPattern, type Step } from './api.ts';
import './sharing.css';

/** The item's columns in the order they are shown, with their labels. */
const COLUMNS: [string, string][] = [
  ['category', 'shareField_category'], ['brand', 'shareField_brand'], ['colour', 'shareField_colour'], ['dye_lot', 'shareField_dye_lot'], ['fibre', 'shareField_fibre'],
  ['weight_class', 'shareField_weight_class'], ['skein_weight', 'shareField_skein_weight'], ['skein_length', 'shareField_skein_length'],
  ['gauge_stitches', 'shareField_gauge_stitches'], ['gauge_rows', 'shareField_gauge_rows'], ['hook_size', 'shareField_hook_size'], ['hook_type', 'shareField_hook_type'],
  ['on_hand', 'shareField_on_hand'],
];

function Item({ item, share }: { item: ShownItem; share: string | null }) {
  const { t } = useApp();
  const rows = COLUMNS.filter(([column]) => column in item).map(([column, label]) => {
    const value = item[column];
    const text = column === 'on_hand' ? `${value ?? ''} ${t(`unit_${item.unit}`)}` : value === null || value === '' ? '–' : String(value);
    return [t(label), text] as const;
  });
  return (
    <>
      <dl className="lot-facts" data-shown-item>
        <div><dt>{t('shareField_type')}</dt><dd>{t(`shareType_${item.type}`)}</dd></div>
        <div><dt>{t('shareField_name')}</dt><dd>{item.name}</dd></div>
        {rows.map(([label, text]) => <div key={label}><dt>{label}</dt><dd>{text}</dd></div>)}
      </dl>
      {'picture' in item && (item.picture
        ? (share ? <img className="shared-picture" src={pictureAddress(share)} alt={item.name} /> : <p className="project-hint">{t('sharePictureShown')}</p>)
        : <p className="project-hint">{t('shareNoPicture')}</p>)}
    </>
  );
}

function Words({ share, pattern }: { share: string; pattern: ShownPattern }) {
  const { t } = useApp();
  const file = pattern.files.find(item => item.role === 'text');
  const [text, setText] = useState<string | null>(null);
  const [failed, setFailed] = useState('');
  useEffect(() => {
    if (!file) return;
    let current = true;
    fileText(share, file.id).then(found => { if (current) setText(found); }, problem => { if (current) setFailed(explain(problem, t, 'shareLoadFailed')); });
    return () => { current = false; };
  }, [share, file?.id]);
  if (!file) return null;
  if (failed) return <p className="project-error" role="alert">{failed}</p>;
  return text === null ? <p role="status">{t('loading')}</p>
    : <div className="community-text"><PatternText content={text} format={(pattern.text_format || 'plain') as TextFormat} prefix="shared" below={2} /></div>;
}

/** The pages and pictures of a shared version, the first one first. */
export function patternPictures(pattern: ShownPattern) {
  return pattern.files.filter(item => item.role === 'page' || item.role === 'image')
    .sort((a, b) => (a.role === b.role ? a.position - b.position : a.role === 'image' ? -1 : 1));
}

/** What a shared pattern is made of besides its pages: its words, written pattern, charts and details. */
export function PatternBody({ shown, pattern, share }: { shown: Shown; pattern: ShownPattern; share: string | null }) {
  return (
    <>
      {pattern.description && <p className="shared-description">{pattern.description}</p>}
      {share && <Words share={share} pattern={pattern} />}
      <DetailsList value={pattern.details as Details} />
      {shown.native && <PassedOnReader native={shown.native} address={share ? nativeAddress(share) : undefined} />}
      <PassedCharts charts={shown.charts} address={share ? position => `/shared/${encodeURIComponent(share)}/charts/${position}` : undefined}
        cropAddress={share ? position => `/shared/${encodeURIComponent(share)}/charts/${position}/preview` : undefined} />
    </>
  );
}

/** What was said about a shared pattern: which version, what one may do, where it comes from. Nobody checked it. */
export function PatternAbout({ shown, pattern }: { shown: Shown; pattern: ShownPattern }) {
  const { t } = useApp();
  const rights = shown.rights ?? { view: true, copy: false, derive: false, republish: false, publish: false };
  return (
    <>
      <dl className="lot-facts">
        <div><dt>{t('shareVersion')}</dt><dd>{pattern.version}</dd></div>
        <div><dt>{t('shareAllowed')}</dt><dd data-rights-said>{[t('shareRight_view'), ...RIGHTS.filter(right => rights[right]).map(right => t(`shareRight_${right}`))].join(', ')}</dd></div>
      </dl>
      <Terms basis={shown.basis ?? 'unknown'} statement={shown.statement ?? ''} />
      {shown.public_credit && <p className="project-hint" data-public-credit>{fill(t('sharePublicCreditShown'), { credit: shown.public_credit })}</p>}
      {shown.public_credit && shown.public_reference && <p className="project-hint" data-public-reference>{fill(t('sharePublicReferenceShown'), {
        reference: [shown.public_reference.title, shown.public_reference.designer, shown.public_reference.source_name, shown.public_reference.source_url].filter(Boolean).join(' · '),
      })}</p>}
      {shown.public_credit && shown.public_reference?.conditions && <p className="project-hint" data-public-conditions>
        {fill(t('sharePublicConditionsShown'), { conditions: shown.public_reference.conditions })}</p>}
      <History community={shown.inherited?.community ?? null} earlier={shown.inherited?.earlier ?? null} />
      {shown.inherited?.remix && <Lineage steps={shown.inherited.remix} />}
    </>
  );
}

/** The owner's preview, before there is a share: what the other person will be shown, and which files go with it. */
function Pattern({ shown, pattern, share }: { shown: Shown; pattern: ShownPattern; share: string | null }) {
  const { t } = useApp();
  const pictures = patternPictures(pattern);
  const pdf = pattern.files.find(item => item.role === 'pdf');
  const rights = shown.rights ?? { view: true, copy: false, derive: false, republish: false, publish: false };
  return (
    <>
      {pattern.description && <p>{pattern.description}</p>}
      <dl className="lot-facts">
        <div><dt>{t('shareVersion')}</dt><dd>{pattern.version}</dd></div>
        <div><dt>{t('shareAllowed')}</dt><dd data-rights>{[t('shareRight_view'), ...RIGHTS.filter(right => rights[right]).map(right => t(`shareRight_${right}`))].join(', ')}</dd></div>
      </dl>
      <Terms basis={shown.basis ?? 'unknown'} statement={shown.statement ?? ''} />
      {shown.public_credit && <p className="project-hint" data-public-credit>{fill(t('sharePublicCreditShown'), { credit: shown.public_credit })}</p>}
      {shown.public_credit && shown.public_reference && <p className="project-hint" data-public-reference>{fill(t('sharePublicReferenceShown'), {
        reference: [shown.public_reference.title, shown.public_reference.designer, shown.public_reference.source_name, shown.public_reference.source_url].filter(Boolean).join(' · '),
      })}</p>}
      {shown.public_credit && shown.public_reference?.conditions && <p className="project-hint" data-public-conditions>
        {fill(t('sharePublicConditionsShown'), { conditions: shown.public_reference.conditions })}</p>}
      <History community={shown.inherited?.community ?? null} earlier={shown.inherited?.earlier ?? null} />
      {shown.inherited?.remix && <Lineage steps={shown.inherited.remix} />}
      <DetailsList value={pattern.details as Details} />
      {shown.native && <PassedOnReader native={shown.native} address={share ? nativeAddress(share) : undefined} />}
      <PassedCharts charts={shown.charts} address={share ? position => `/shared/${encodeURIComponent(share)}/charts/${position}` : undefined}
        cropAddress={share ? position => `/shared/${encodeURIComponent(share)}/charts/${position}/preview` : undefined} />
      {share ? <>
        {pdf && <p><a className="project-button" href={fileAddress(share, pdf.id)} target="_blank" rel="noopener noreferrer"><FileText size={16} aria-hidden="true" /> {t('shareOpenPdf')}</a></p>}
        <Words share={share} pattern={pattern} />
        {pictures.length > 0 && <div className="shared-pages">{pictures.map((item, index) => (
          <img key={item.id} src={fileAddress(share, item.id)} alt={fill(t('sharePageAlt'), { number: index + 1, title: pattern.title })} loading="lazy" />
        ))}</div>}
      </> : (
        <ul className="shared-files" data-shown-files>
          {pattern.files.filter(item => item.role !== 'thumbnail').length === 0 && <li>{t('shareNoFiles')}</li>}
          {pdf && <li>{fill(t('shareFilePdf'), { name: pdf.filename })}</li>}
          {pattern.files.some(item => item.role === 'text') && <li>{t('shareFileText')}</li>}
          {pictures.length > 0 && <li>{fill(t('shareFilePictures'), { count: pictures.length })}</li>}
        </ul>
      )}
    </>
  );
}

/** Where a pattern comes from, as its owner said. Nobody checked it. */
export function Terms({ basis, statement }: { basis: string; statement: string }) {
  const { t } = useApp();
  return (
    <div className="shared-terms" data-basis={basis}>
      <p><ShieldQuestion size={16} aria-hidden="true" /> {t(`shareBasis_${basis}`)}</p>
      {statement && <p className="shared-statement">“{statement}”</p>}
      {(basis === 'own_work' || basis === 'permitted') && <p className="project-hint">{t('shareNotChecked')}</p>}
    </div>
  );
}

/** What a pattern came with, shown before anybody decides about it and kept with every copy: Community terms, and every earlier step. */
export function History({ community, earlier }: { community: CommunityTerms | null; earlier: Step | null }) {
  const { t } = useApp();
  const steps: Step[] = [];
  let remix: Step['remix'] = undefined;
  for (let step = earlier; step; step = step.earlier) {
    if (step.remix) { remix = step.remix; break; }   // a remix was shared here: its chain says the rest
    steps.push(step);
  }
  const terms = community ?? steps.find(step => step.community)?.community ?? null;
  if (!terms && !steps.length && !remix) return null;
  return (
    <div className="shared-history" data-inherited>
      <p className="shared-history-title">{t('shareHistory')}</p>
      {steps.map((step, index) => {
        const by = [step.credit.designer, step.credit.source_name].filter(Boolean).join(' · ');
        return (
          <div key={index} className="shared-step" data-earlier={step.shared_by}>
            <p>{fill(t('shareEarlier'), { title: step.title, version: step.version, name: step.shared_by })}{by && <> · {by}</>}</p>
            <p className="project-hint">{t(`shareBasis_${step.basis}`)}{step.statement && <> <span className="shared-statement">“{step.statement}”</span></>}</p>
            <p className="project-hint">{t('shareAllowed')}: {[t('shareRight_view'), ...RIGHTS.filter(right => step.rights[right]).map(right => t(`shareRight_${right}`))].join(', ')}</p>
          </div>
        );
      })}
      {remix && <Lineage steps={remix} />}
      {terms && (
        <div className="shared-step" data-community-terms>
          <p>{t('shareCommunityTerms')}: {terms.attribution} · {terms.terms_name}</p>
          <details><summary>{t('shareTermsFull')}</summary><p className="shared-terms-text">{terms.terms}</p></details>
        </div>
      )}
    </div>
  );
}

export default function ShownThing({ shown }: { shown: Shown }) {
  const { t } = useApp();
  return (
    <div className="shared-thing">
      <p className="project-hint"><UserRound size={15} aria-hidden="true" /> {fill(t('shareFrom'), { name: shown.from })}</p>
      {shown.item && <Item item={shown.item} share={shown.id} />}
      {shown.pattern && <>
        <h3 className="shared-title">{shown.pattern.title}</h3>
        <Pattern shown={shown} pattern={shown.pattern} share={shown.id} />
      </>}
    </div>
  );
}

export interface SharedOriginFacts {
  share_id: string; source_version: number; title: string; basis: string; statement: string; rights: Record<string, boolean>; copied_at: string;
  credit: { shared_by: string; designer?: string; source_name?: string; source_url?: string };
  community: CommunityTerms | null; earlier: Step | null;
}

/** On the page of a person's own copy of a shared pattern. It stays the same when the share ends or the source changes. */
export function SharedOrigin({ origin }: { origin: SharedOriginFacts }) {
  const { t } = useApp();
  const by = [origin.credit.designer, origin.credit.source_name].filter(Boolean).join(' · ');
  return (
    <div className="copy-origin" data-shared-origin>
      <p><UserRound size={15} aria-hidden="true" /> {t('onlyYouText')}</p>
      <p>{fill(t('shareCopyFrom'), { title: origin.title, version: origin.source_version, name: origin.credit.shared_by })}{by && <> · {by}</>}</p>
      <Terms basis={origin.basis} statement={origin.statement} />
      <p className="project-hint">{t('shareAllowed')}: {[t('shareRight_view'), ...RIGHTS.filter(right => origin.rights[right]).map(right => t(`shareRight_${right}`))].join(', ')}</p>
      <History community={origin.community} earlier={origin.earlier} />
    </div>
  );
}

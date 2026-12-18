/** On the page of one's own remix: what it was made from, kept as it was when it was made, whatever happens to the source later. */
import { GitFork, UserRound } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import type { Remix } from './api.ts';
import Lineage from './Lineage.tsx';

export default function RemixOrigin({ remix }: { remix: Remix }) {
  const { t } = useApp();
  const allowed = [remix.rights.copy && t('shareRight_copy'), remix.rights.derive && t('shareRight_derive'), remix.rights.publish && t('shareRight_publish')].filter(Boolean);
  return (
    <div className="copy-origin" data-remix-origin>
      <p><UserRound size={15} aria-hidden="true" /> {t('remixOnlyYou')}</p>
      <p><GitFork size={15} aria-hidden="true" /> {fill(t('remixBy'), { credit: remix.credit })}</p>
      {remix.changes && <p className="lineage-changes">{fill(t('lineageChanges'), { changes: remix.changes })}</p>}
      <p className="project-hint">{t('remixUntested')}</p>
      <p className="project-hint">{t('shareAllowed')}: {allowed.length ? allowed.join(', ') : t('remixAllowsNothing')}</p>
      <Lineage steps={remix.lineage} />
    </div>
  );
}

/** Where a pattern comes from, oldest first: every credit and its terms, never cut short. Nobody checked what people stated. */
import { GitFork } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import type { LineageStep } from './api.ts';
import './publishing.css';

function credit(step: LineageStep): string {
  const named = step.kind === 'community' ? step.credit.attribution : step.by;
  return [named, step.credit.designer, step.credit.source_name].filter((value, index, all) => value && all.indexOf(value) === index).join(' · ');
}

export default function Lineage({ steps, title }: { steps: LineageStep[]; title?: string }) {
  const { t } = useApp();
  if (!steps.length) return null;
  return (
    <div className="lineage" data-lineage>
      <p className="lineage-title"><GitFork size={16} aria-hidden="true" /> {title ?? t('lineageTitle')}</p>
      <ol>
        {steps.map((step, index) => {
          const by = credit(step);
          return (
            <li key={index} className="lineage-step" data-step={step.kind}>
              <p>
                <span className="project-badge">{t(`lineageKind_${step.kind}`)}</span>{' '}
                {step.title && <strong>{step.title}</strong>}{step.version ? <> · {fill(t('lineageVersion'), { version: step.version })}</> : null}
                {by && <> · {by}</>}
              </p>
              {step.shared_by && <p className="project-hint">{fill(t('lineageSharedBy'), { name: step.shared_by })}</p>}
              {step.changes && <p className="lineage-changes">{fill(t('lineageChanges'), { changes: step.changes })}</p>}
              {step.statement && <p className="project-hint">“{step.statement}”</p>}
              {step.conditions && <p className="lineage-changes" data-conditions>{fill(t('lineageConditions'), { conditions: step.conditions })}</p>}
              {step.kind !== 'shared' && !step.tested && <p className="project-hint">{t('lineageUntested')}</p>}
              {step.terms_name && (
                <details className="iw-details">
                  <summary>{t('communityTerms')}: {step.terms_name}</summary>
                  <p className="community-terms-text">{step.terms}</p>
                </details>
              )}
            </li>
          );
        })}
      </ol>
      <p className="project-hint">{t('lineageNotChecked')}</p>
    </div>
  );
}

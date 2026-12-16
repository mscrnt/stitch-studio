import { useApp } from '../projects/app.ts';
import { Field } from '../stash/parts.tsx';
import type { DetailKey, Details } from './api.ts';
import './library.css';

export const CHOICES: Partial<Record<DetailKey, string[]>> = { difficulty: ['beginner', 'easy', 'intermediate', 'advanced'], terminology: ['us', 'uk'] };
const LONGEST: Record<DetailKey, number> = {
  designer: 200, source_name: 200, source_url: 2000, difficulty: 20, terminology: 2, hook_sizes: 200, gauge: 500, dimensions: 500, materials: 2000,
};
const ORDER: DetailKey[] = ['designer', 'difficulty', 'hook_sizes', 'terminology', 'gauge', 'dimensions', 'materials', 'source_name', 'source_url'];

export default function DetailsFields({ value, onChange }: { value: Details; onChange: (value: Details) => void }) {
  const { t } = useApp();
  return (
    <div className="pattern-details-fields">
      <p className="project-hint">{t('detailsHint')}</p>
      {ORDER.map(key => {
        const field = { value: value[key], onChange: (event: { target: { value: string } }) => onChange({ ...value, [key]: event.target.value }) };
        return (
          <Field key={key} label={t(`detail_${key}`)}>
            {CHOICES[key] ? <select {...field} data-detail={key}><option value="">{t('detailUnknown')}</option>{CHOICES[key]!.map(item => <option key={item} value={item}>{t(`${key}_${item}`)}</option>)}</select>
              : key === 'materials' ? <textarea rows={3} maxLength={LONGEST[key]} {...field} data-detail={key} />
                : <input type={key === 'source_url' ? 'url' : 'text'} maxLength={LONGEST[key]} autoComplete="off" {...field} data-detail={key} />}
          </Field>
        );
      })}
    </div>
  );
}

/** Only what somebody has stated. */
export function DetailsList({ value }: { value: Details }) {
  const { t } = useApp();
  const known = ORDER.filter(key => value[key] && key !== 'source_url' && !(key === 'source_name' && value.source_url));
  if (!known.length && !value.source_url) return null;
  return (
    <dl className="pattern-details">
      {known.map(key => <div key={key}><dt>{t(`detail_${key}`)}</dt><dd>{CHOICES[key] ? t(`${key}_${value[key]}`) : value[key]}</dd></div>)}
      {value.source_url && <div><dt>{t('detail_source_name')}</dt><dd><a href={value.source_url} target="_blank" rel="noopener noreferrer">{value.source_name || value.source_url}</a></dd></div>}
    </dl>
  );
}

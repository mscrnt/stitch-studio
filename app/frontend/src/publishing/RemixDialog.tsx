/** Making one's own private remix of a pattern that allows it: what it carries along, how to be credited, and what changes. */
import { useEffect, useRef, useState } from 'react';
import { Check, TriangleAlert } from 'lucide-react';
import { newId } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill } from '../projects/text.ts';
import { useStatus } from '../offline/Offline.tsx';
import { Field, FormDialog } from '../stash/parts.tsx';
import { check, explain, isUnsure, remix, type Check as Checked, type Source } from './api.ts';
import Lineage from './Lineage.tsx';
import { NativeChoice, nativeBody, type NativeChosen } from '../library/PassedOn.tsx';
import { ChartChoice, type ChartChosen } from '../library/PassedCharts.tsx';

export default function RemixDialog({ source, title, onClose, onOpen }: { source: Source; title: string; onClose: () => void; onOpen: (recipe: string) => void }) {
  const { t } = useApp();
  const { online } = useStatus();
  const [found, setFound] = useState<Checked | null>(null);
  const [name, setName] = useState(fill(t('remixDefaultTitle'), { title }));
  const [credit, setCredit] = useState('');
  const [changes, setChanges] = useState('');
  const [made, setMade] = useState<string | null>(null);
  const [withNative, setWithNative] = useState(false);
  // One's own written pattern goes into one's own remix only when chosen; a shared or Community one comes along as it was passed on.
  const [native, setNative] = useState<NativeChosen | null>(null);
  const [charts, setCharts] = useState<ChartChosen[]>([]);
  const own = 'recipe' in source;
  const [busy, setBusy] = useState(false);
  const [unsure, setUnsure] = useState(false);
  const [error, setError] = useState('');
  // One request for as long as nothing is changed, so that asking again after a lost answer makes one remix.
  const operation = useRef<string | null>(null);
  const changed = (set: (value: string) => void) => (value: string) => { set(value); operation.current = null; setUnsure(false); };

  useEffect(() => {
    if (!online || found) return;
    let current = true;
    check(source).then(answer => { if (current) setFound(answer); }, problem => { if (current) setError(explain(problem, t, 'publishLoadFailed')); });
    return () => { current = false; };
  }, [online, found]);

  const send = async () => {
    operation.current ??= newId();
    setBusy(true);
    setError('');
    try {
      const answer = await remix(operation.current, source, name.trim(), credit.trim(), changes.trim(), own ? nativeBody(native) : undefined, own ? charts : undefined);
      setMade(answer.recipe_id);
      setWithNative(Boolean(answer.content_revision_id || answer.native_revision_id));
      setUnsure(false);
    } catch (problem) {
      const unknown = isUnsure(problem);
      setUnsure(unknown);
      if (!unknown) operation.current = null;
      setError(explain(problem, t));
    }
    setBusy(false);
  };
  const ready = Boolean(found?.allowed && name.trim() && credit.trim());
  return (
    <FormDialog title={fill(t('remixTitle'), { title })} action={made ? t('remixOpen') : busy ? t('remixMaking') : t('remixMake')} t={t} wide busy={busy}
      unsure={unsure} done={Boolean(made)} dirty={Boolean(credit.trim() || changes.trim()) && !made} error={error} disabled={!made && !ready}
      onSubmit={() => { if (made) onOpen(made); else void send(); }} onClose={onClose}>
      {made ? <p className="project-note" role="status" data-remixed><Check size={18} aria-hidden="true" /> {t('remixDone')}{withNative && <> {t('passCopyHasIt')}</>}</p> : !found ? (!error && <p role="status">{t('loading')}</p>) : <>
        {found.allowed ? <p className="project-hint">{t('remixIntro')}</p> : (
          <p className="project-note" data-remix-refused><TriangleAlert size={18} aria-hidden="true" /> <span>{t(`remixWhy_${found.basis}`)}</span></p>
        )}
        <Lineage steps={found.lineage} title={t('remixCarries')} />
        {found.allowed && <>
          <p className="project-hint" data-remix-publish>{t(found.publish ? 'remixMayPublish' : 'remixPrivateOnly')}</p>
          <Field label={t('remixName')}>
            <input value={name} maxLength={200} required data-remix-title onChange={event => changed(setName)(event.target.value)} />
          </Field>
          <Field label={t('remixCredit')} hint={t('remixCreditHint')}>
            <input value={credit} maxLength={300} required autoComplete="off" data-remix-credit onChange={event => changed(setCredit)(event.target.value)} />
          </Field>
          <Field label={t('remixChanges')} hint={t('remixChangesHint')}>
            <textarea rows={3} maxLength={2000} value={changes} data-remix-changes onChange={event => changed(setChanges)(event.target.value)} />
          </Field>
          {own ? <NativeChoice recipe={source.recipe} value={native} onChange={next => { setNative(next); operation.current = null; setUnsure(false); }} />
            : found.native && <p className="project-hint" data-remix-native>{t('passRemixCarries')}</p>}
          {own && <ChartChoice recipe={source.recipe} value={charts} onChange={next => { setCharts(next); operation.current = null; setUnsure(false); }} />}
        </>}
      </>}
    </FormDialog>
  );
}

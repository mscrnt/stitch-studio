/**
 * Passing on an approved written pattern (ADR-032): the owner's explicit choice of one, with explanations they write for this
 * audience, and reading one that was passed on. What goes is made by the server from the approved document: never the owner's
 * review notes, reasons, other files or approval. It does go with every word of the source it was read from, so it is said so.
 * Reading one here keeps no place anywhere and changes no count, timer or cue.
 */
import { useEffect, useState } from 'react';
import { BookOpenCheck, ScrollText } from 'lucide-react';
import { fetchFile, listRevisions } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { fill, formatDate } from '../projects/text.ts';
import NativeReader, { readApproved, startPlace } from '../projects/NativeReader.tsx';
import { indexOf, NativeError, type NativeIndex } from '../projects/nativeNav.ts';
import type { NativePlace, RevisionSummary } from '../projects/types.ts';
import { Field } from '../stash/parts.tsx';

export const MOST_EXPLANATION = 500;
/** What the owner chose: the version with the written pattern, and an explanation for any of its corrections. */
export interface NativeChosen { revision: string; explanations: Record<string, string> }
/** What the server says of a written pattern that goes or went: its bytes' hash and size, and, in a preview, the document itself. */
export interface PassedOn { schema?: string; version?: number; sha256: string; size: number; source_file_sha256?: string; advisory?: number; document?: unknown }

/** For a request: only explanations that say something. */
export const nativeBody = (value: NativeChosen | null) => value ? {
  revision: value.revision,
  explanations: Object.fromEntries(Object.entries(value.explanations).map(([id, text]) => [id, text.trim()]).filter(([, text]) => text)),
} : undefined;

interface Correction { id: string; text: string }

/**
 * Whether a written pattern goes along, which, and what to say about its corrections. Only one made from the pattern's files
 * as they are now can go; nothing is chosen until the person chooses it, and no explanation is ever filled in for them.
 */
export function NativeChoice({ recipe, value, onChange }: { recipe: string; value: NativeChosen | null; onChange: (value: NativeChosen | null) => void }) {
  const { t, language } = useApp();
  const [offered, setOffered] = useState<RevisionSummary[] | null>(null);
  const [corrections, setCorrections] = useState<Correction[] | null>(null);
  const [failed, setFailed] = useState('');

  useEffect(() => {
    let current = true;
    listRevisions(recipe).then(answer => {
      if (!current) return;
      const now = answer.revisions.find(item => item.id === answer.current_revision_id);
      setOffered(now ? answer.revisions.filter(item => item.native && item.native.source_number === now.number) : []);
    }, () => { if (current) setOffered([]); });
    return () => { current = false; };
  }, [recipe]);

  useEffect(() => {
    setCorrections(null);
    setFailed('');
    if (!value) return undefined;
    let current = true;
    fetchFile(`/recipes/${encodeURIComponent(recipe)}/revisions/${encodeURIComponent(value.revision)}/native`)
      .then(found => found.data.text())
      .then(text => {
        const doc = JSON.parse(text) as { review?: { corrections: Correction[] }; decisions?: { corrections: Correction[] } };
        if (current) setCorrections((doc.decisions ?? doc.review)?.corrections.map(({ id, text: words }) => ({ id, text: words })) ?? []);
      })
      .catch(() => { if (current) setFailed(t('passLoadFailed')); });
    return () => { current = false; };
  }, [recipe, value?.revision]);

  if (!offered?.length) return null;
  const name = (item: RevisionSummary) => item.native?.schema === 'stitch-native-transfer'
    ? fill(t('passChoiceReceived'), { n: item.number, date: formatDate(item.native.received_at ?? item.captured_at, language) })
    : fill(t('passChoiceApproved'), { n: item.number, date: formatDate(item.native?.approved_at ?? item.captured_at, language) });
  return (
    <fieldset className="shared-choices pass-choice" data-native-choice>
      <legend>{t('passChoice')}</legend>
      <label className="project-check">
        <input type="radio" name="native-choice" checked={!value} onChange={() => onChange(null)} data-native-none />
        <span>{t('passChoiceNone')}</span>
      </label>
      {offered.map(item => (
        <label key={item.id} className="project-check">
          <input type="radio" name="native-choice" checked={value?.revision === item.id} data-native-pick={item.number}
            onChange={() => onChange({ revision: item.id, explanations: {} })} />
          <span>{name(item)}</span>
        </label>
      ))}
      {value && <>
        <p className="project-hint" data-native-goes>{t('passWhatGoes')}</p>
        <p className="project-note" data-native-source-warning><ScrollText size={16} aria-hidden="true" /> <span>{t('passSourceWarning')}</span></p>
        {failed && <p className="project-error" role="alert">{failed}</p>}
        {corrections === null && !failed && <p role="status">{t('loading')}</p>}
        {corrections && corrections.length > 0 && <>
          <p className="project-hint">{t('passExplainHint')}</p>
          {corrections.map(item => (
            <Field key={item.id} label={fill(t('passExplainLabel'), { text: item.text })}>
              <textarea rows={2} maxLength={MOST_EXPLANATION} value={value.explanations[item.id] ?? ''} data-native-explain={item.id}
                onChange={event => onChange({ ...value, explanations: { ...value.explanations, [item.id]: event.target.value } })} />
            </Field>
          ))}
        </>}
      </>}
    </fieldset>
  );
}

/** A written pattern that goes or went, read here only: its place is not kept, and it changes nothing of any project. */
export function PassedOnReader({ native, address, load: fetchBytes }: {
  native: PassedOn;
  /** Where its bytes are, for this person, below /api; none when the document came with a preview. */
  address?: string;
  /** How to fetch them: the signed-in client of this visit unless said otherwise (guests send no sign-in). */
  load?: (address: string) => Promise<ArrayBuffer>;
}) {
  const { t } = useApp();
  // Everything shown belongs to one document: its hash and where it came from. A changed version never shows the
  // words, place or problem of the one before, not even for one render, and an answer for an earlier one is dropped.
  const identity = `${native.sha256}|${native.size}|${address ?? ''}`;
  const [loaded, setLoaded] = useState<{ identity: string; index: NativeIndex; place: NativePlace | null } | null>(null);
  const [problem, setProblem] = useState<{ identity: string; text: string } | null>(null);
  const [open, setOpen] = useState(false);
  const shown = native.document;
  const ready = loaded?.identity === identity ? loaded : null;
  const failed = problem?.identity === identity ? problem.text : '';

  useEffect(() => {
    if (!open || ready || failed) return undefined;
    let current = true;
    const load = shown ? Promise.resolve().then(() => indexOf(native.sha256, shown as never))
      : (fetchBytes ? fetchBytes(address ?? '') : fetchFile(address ?? '').then(found => found.data.arrayBuffer())).then(data => readApproved(data, native.sha256, native.size));
    load.then(found => {
      if (!current) return;   // another version was asked for meanwhile
      setLoaded({ identity, index: found, place: startPlace(found, '').place });
    }, error => { if (current) setProblem({ identity, text: t(error instanceof NativeError ? `readerProblem_${error.code}` : 'passLoadFailed') }); });
    return () => { current = false; };
  }, [open, identity, shown]);

  return (
    <section className="pass-reader" data-passed-on={native.sha256}>
      <p className="project-note"><BookOpenCheck size={16} aria-hidden="true" /> <span>{t('passIncluded')}</span></p>
      <p className="project-hint">{t('passReviewedBefore')}</p>
      <button type="button" className="project-button" aria-expanded={open} onClick={() => setOpen(!open)} data-passed-on-open>
        {t(open ? 'passHide' : 'passRead')}</button>
      {open && (failed ? <p className="project-error" role="alert">{failed}</p>
        : ready?.place ? <NativeReader index={ready.index} place={ready.place} t={t}
            onPlace={place => setLoaded(now => now?.identity === identity ? { ...now, place } : now)} />
          : <p role="status">{t('loading')}</p>)}
    </section>
  );
}

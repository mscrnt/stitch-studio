// ST-157: private notes for one person on one pattern. No project needed, and nobody else ever reads them.
import { X } from 'lucide-react';
import { MAX_NOTES, type NoteState, usePatternNotes } from './notes.ts';
import './library.css';

type Translate = (key: string, values?: Record<string, unknown>) => string;

export interface PatternNotesProps {
  /** The pattern (recipe) id. */
  recipeId: string | number;
  t: Translate;
  /** Called when the person closes the notes panel. Shown as a close button only with `heading`. */
  onClose?: () => void;
  /** Extra classes from whoever places the panel: beside the pattern, or as a sheet on a phone. */
  className?: string;
  /**
   * Add the panel's own heading, and a close button when there is an `onClose`. Leave it out where the place that
   * holds the panel already has both, so that the person does not read the same title twice.
   */
  heading?: boolean;
  /** Put the cursor in the box as it opens, for a panel the person has just asked for. */
  autoFocus?: boolean;
}

const WORD: Record<NoteState, string> = {
  saved: 'patternNotesSaved', saving: 'patternNotesSaving', offline: 'patternNotesOffline', refused: 'patternNotesRefused',
  long: 'patternNotesLong',
};
const ALERT: NoteState[] = ['refused', 'long'];

export default function PatternNotes({ recipeId, t, onClose, className = '', heading = false, autoFocus = false }: PatternNotesProps) {
  const { text, state, known, edit, flush } = usePatternNotes(recipeId);

  return (
    <div className={`pattern-notes ${className}`.trim()} data-pattern-notes={state}>
      {heading && (
        <header className="pattern-notes-head">
          <h2>{t('patternNotesTitle')}</h2>
          {onClose && (
            <button type="button" className="project-icon-button" onClick={onClose} aria-label={t('close')}><X size={20} /></button>
          )}
        </header>
      )}
      <textarea className="pattern-notes-box" value={text} maxLength={MAX_NOTES} autoFocus={autoFocus}
        placeholder={t('patternNotesPlaceholder')} aria-label={t('patternNotesTitle')} data-pattern-notes-box
        onChange={event => edit(event.target.value)} onBlur={flush} />
      <p className="pattern-notes-state" data-pattern-notes-state={state} role={ALERT.includes(state) ? 'alert' : undefined}
        aria-live={ALERT.includes(state) ? undefined : 'polite'}>
        {known || state !== 'saved' ? t(WORD[state]) : ''}
      </p>
    </div>
  );
}

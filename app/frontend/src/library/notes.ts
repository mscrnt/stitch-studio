/**
 * Private notes on one pattern (app/backend/app/recipes/notes.py, ST-157).
 *
 * One person's own words about one pattern, with no project needed: errata, a link to a technique, what to do
 * differently next time. Nobody else ever reads them, so nothing here is shared, posted or exported with the pattern.
 *
 * What is typed is kept under this person's name and library while it is on its way, so a reload or a lost connection
 * keeps it (signing out forgets every stitch_project_v1 key of the person, offline/session.ts). A save waits about as
 * long as a project's notes do, and is made on the version that the person last saw: if the same notes were changed in
 * another window meanwhile, the server says so and both texts are put into one, joined by a blank line, exactly as the
 * project notes offer it. Nothing is ever replaced by the shorter of two texts.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { browserStorage } from '../utils/preview.mjs';
import { ApiError, isUnreachable, request } from '../projects/api.ts';
import { currentVisit, isCurrent, type Visit } from '../offline/visit.ts';
import { asNote, combineNotes, draftKey, MAX_NOTES, type PatternNote, SAVE_DELAY } from './noteText.ts';

export { asNote, combineNotes, draftKey, MAX_NOTES, SAVE_DELAY, type PatternNote };

/**
 * saved: the server has this text. saving: it is on its way. offline: no connection, it waits. refused: the server
 * said no. long: over the limit, so it waits, whole, until the person shortens it. Nothing is ever cut off for them.
 */
export type NoteState = 'saved' | 'saving' | 'offline' | 'refused' | 'long';

const at = (id: string | number) => encodeURIComponent(String(id));

export const readNotes = (recipeId: string | number) => request<PatternNote>('GET', `/recipes/${at(recipeId)}/notes`);
export const writeNotes = (recipeId: string | number, base: number, body: string) =>
  request<PatternNote>('PUT', `/recipes/${at(recipeId)}/notes`, { base_revision: base, body });

function keptDraft(key: string): string | null {
  try {
    const value: unknown = JSON.parse(browserStorage().getItem(key) ?? 'null');
    return typeof value === 'string' ? value : null;
  } catch { return null; }
}

function keepDraft(key: string, value: string | null): void {
  try {
    if (value === null) browserStorage().removeItem(key);
    else browserStorage().setItem(key, JSON.stringify(value));
  } catch { /* a blocked or full store: the save itself still goes */ }
}

/**
 * The notes of one pattern in this window: the text to show, how it stands, and how to change it.
 * `known` is false until the server has answered once, so a kept draft is never taken for everything there is.
 */
export function usePatternNotes(recipeId: string | number) {
  const [view, setView] = useState<{ text: string; state: NoteState; known: boolean }>({ text: '', state: 'saved', known: false });
  const held = useRef<{ visit: Visit; key: string; saved: PatternNote; wanted: string | null; timer: ReturnType<typeof setTimeout> | null; sending: boolean } | null>(null);

  const show = useCallback((state: NoteState) => {
    const now = held.current;
    if (now) setView({ text: now.wanted ?? now.saved.body, state, known: true });
  }, []);

  const send = useCallback(async () => {
    const now = held.current;
    if (!now || now.sending || now.wanted === null || !isCurrent(now.visit)) return;
    if (now.wanted.length > MAX_NOTES) { show('long'); return; }
    now.sending = true;
    const sent = now.wanted;
    let again = false;
    try {
      const answer = await writeNotes(recipeId, now.saved.revision, sent);
      if (held.current !== now) return;
      now.saved = asNote(answer, recipeId);
      if (now.wanted === sent) { now.wanted = null; keepDraft(now.key, null); }
      show(now.wanted === null ? 'saved' : 'saving');
      again = now.wanted !== null;   // typed again while this was on its way
    } catch (error) {
      if (held.current !== now) return;
      if (isUnreachable(error)) show('offline');
      else if (error instanceof ApiError && error.code === 'stale') {
        // Changed in another window: keep both texts, and save them on the version that is there now. "Ours" is what
        // is in the box now, which may be newer than what was sent. A lost answer to our own save comes back here as
        // our own text, and the two are one (combineNotes), so a second try adds nothing twice.
        const current = asNote(error.current, recipeId);
        now.saved = current;
        now.wanted = combineNotes(current.body, now.wanted ?? sent);
        keepDraft(now.key, now.wanted);
        again = now.wanted.length <= MAX_NOTES;
        show(again ? 'saving' : 'long');
      } else show(error instanceof ApiError && error.code === 'visit_over' ? 'saved' : 'refused');
    } finally {
      if (held.current === now) now.sending = false;
    }
    if (again) void send();
  }, [recipeId, show]);

  useEffect(() => {
    const visit = currentVisit();
    if (!visit.user) { setView({ text: '', state: 'saved', known: false }); return; }
    const key = draftKey(visit.user, visit.library, recipeId);
    const draft = keptDraft(key);
    const now = { visit, key, saved: asNote(null, recipeId), wanted: draft, timer: null, sending: false } as NonNullable<typeof held.current>;
    held.current = now;
    setView({ text: draft ?? '', state: draft === null ? 'saved' : 'saving', known: false });
    void readNotes(recipeId).then(answer => {
      if (held.current !== now) return;
      now.saved = asNote(answer, recipeId);
      // A draft that the server already has is nothing to send; anything else is still waiting.
      if (now.wanted !== null && now.wanted === now.saved.body) { now.wanted = null; keepDraft(key, null); }
      show(now.wanted === null ? 'saved' : 'saving');
      if (now.wanted !== null) void send();
    }, () => { if (held.current === now) show(now.wanted === null ? 'saved' : 'offline'); });
    // A note that waited for a connection goes as soon as there is one again, without the person typing anything.
    const back = () => { if (held.current === now && now.wanted !== null) void send(); };
    window.addEventListener('online', back);
    return () => {
      window.removeEventListener('online', back);
      if (now.timer) clearTimeout(now.timer);
      if (held.current === now) held.current = null;
    };
  }, [recipeId, send, show]);

  const edit = useCallback((text: string) => {
    const now = held.current;
    if (!now) return;
    now.wanted = text;   // never cut: a text over the limit is kept whole until the person shortens it
    keepDraft(now.key, now.wanted);
    if (now.timer) { clearTimeout(now.timer); now.timer = null; }
    if (text.length > MAX_NOTES) { show('long'); return; }
    show('saving');
    now.timer = setTimeout(() => { now.timer = null; void send(); }, SAVE_DELAY);
  }, [send, show]);

  /** Send now: when the person leaves the box, and when they ask again after a failure. */
  const flush = useCallback(() => {
    const now = held.current;
    if (!now) return;
    if (now.timer) { clearTimeout(now.timer); now.timer = null; }
    if (now.wanted !== null) void send();
  }, [send]);

  return { ...view, edit, flush };
}

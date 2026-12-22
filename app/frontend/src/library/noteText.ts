/**
 * The plain parts of a person's private notes on a pattern (ST-157): the limit, where a draft is kept, how a note
 * that the server sent is read, and how two versions of the same notes become one. No browser and no network here,
 * so these can be checked on their own (noteText.test.mjs).
 */

/** The same limit as the server's (app/projects/service.py MAX_NOTES). */
export const MAX_NOTES = 100_000;
/** About as long as a project's notes wait before they are sent. */
export const SAVE_DELAY = 800;

export interface PatternNote { recipe_id: string; body: string; revision: number; updated_at: string }

/** Where this browser keeps what is not saved yet. Under the person, so signing out takes it with them. */
export const draftKey = (user: string, library: string | null, recipeId: string | number): string =>
  `stitch_project_v1:${encodeURIComponent(user)}:pattern-notes:${library ?? ''}:${encodeURIComponent(String(recipeId))}`;

/**
 * Two versions of the same notes as one text, so that neither is thrown away. What was already saved comes first and
 * the text from this window last, joined by a blank line, as the project notes offer it when somebody keeps both.
 */
export function combineNotes(theirs: string, mine: string): string {
  if (!theirs.trim()) return mine;
  if (!mine.trim()) return theirs;
  if (theirs === mine || theirs.includes(mine)) return theirs;
  if (mine.includes(theirs)) return mine;
  return `${theirs}\n\n${mine}`;
}

/** What a saved note looks like as this window knows it. Anything else from the server reads as nothing written yet. */
export function asNote(value: unknown, recipeId: string | number): PatternNote {
  const row = value as Partial<PatternNote> | null;
  const revision = row?.revision;
  return {
    recipe_id: String(recipeId),
    body: typeof row?.body === 'string' ? row.body : '',
    revision: typeof revision === 'number' && Number.isInteger(revision) && revision >= 0 ? revision : 0,
    updated_at: typeof row?.updated_at === 'string' ? row.updated_at : '',
  };
}

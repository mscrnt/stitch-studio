/** The shapes of the /api/projects answers. */

export const OPEN_STATUSES = ['active', 'planned', 'paused'] as const;
export const ENDED_STATUSES = ['completed', 'abandoned', 'frogged'] as const;
export type ProjectStatus = typeof OPEN_STATUSES[number] | typeof ENDED_STATUSES[number];
export const STATUSES: readonly ProjectStatus[] = [...OPEN_STATUSES, ...ENDED_STATUSES];
export const isEnded = (status: ProjectStatus) => (ENDED_STATUSES as readonly string[]).includes(status);

export interface Versioned<T> { value: T; revision: number }

export interface CounterValue { key: string; label: string; value: number }
export interface PastChange { id: string; delta: number }
export interface Counter extends CounterValue {
  undo: string | null;
  redo: string | null;
  /** The changes that could be undone or redone, next one first, so that this also works without a connection. */
  history: { undo: PastChange[]; redo: PastChange[] };
}
export interface Counters { revision: number; items: Counter[] }

export type CounterKind = 'delta' | 'undo' | 'redo';
export type CounterChange =
  | { event_id: string; kind: 'delta'; counter: string; delta: number }
  | { event_id: string; kind: 'undo' | 'redo'; target_event_id: string };
export interface EventAnswer { replayed: boolean; applied_revision: number; counters: Counters }

export interface ReadingPlace {
  /** In `text` a page is a paragraph, heading, list or table, so the place does not depend on the size of the letters. */
  source: '' | 'pdf' | 'images' | 'text';
  page: number;
  page_offset: number;
  scroll_y: number;
  zoom: number;
  section: string;
}

interface ProjectBase {
  id: string;
  name: string;
  status: ProjectStatus;
  version: number;
  recipe_id: string;
  revision_id: string;
  revision_number: number;
  pattern_title: string;
  thumbnail_asset_id: string | null;
  started_at: string;
  finished_at: string | null;
  updated_at: string;
  section: string;
  page: number;
}

export interface ProjectSummary extends ProjectBase { counters: CounterValue[] }

export interface PinnedFile { id: string; filename: string; media_type: string; sha256: string; size: number; available: boolean }
export type TextFormat = 'plain' | 'gfm-v1' | 'legacy';
export type TextOrigin = 'original' | 'website' | 'edited' | 'generated' | 'extracted';
export interface PinnedSource {
  source: 'pdf' | 'images' | 'text'; original: PinnedFile | null; pages: PinnedFile[]; format?: TextFormat; origin?: TextOrigin;
}

export interface Project extends ProjectBase {
  revision: {
    id: string; number: number; latest_number: number; title: string; description: string;
    origin: 'captured' | 'migration'; captured_at: string; sources: PinnedSource[];
    /** The pages were drawn before this server had the symbol fonts that the PDF expects. */
    symbols_missing: boolean;
  };
  counters: Counters;
  notes: { body: string; revision: number };
  position: ReadingPlace & { revision: number };
  earlier_progress: boolean;
}

export interface RevisionSummary { id: string; number: number; title: string; origin: string; captured_at: string; has_text: boolean | number }

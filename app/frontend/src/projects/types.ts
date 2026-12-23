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
  /** The working step that the person is on. Copies from before do not say; '' is none. */
  cue?: string;
  /** Where the person is in the approved written pattern, and whether it is shown (ADR-031). Copies from before do not say; '' is none. */
  native?: NativePlace | '';
  chart?: ChartPlace | '';
}

export interface ChartPlace {
  v: 1; document: string; size: number; row: number; column: number; repeats: { id: string; turn: number }[];
  view?: 'chart' | 'source';
}
export interface ChartFile {
  position: number; schema: 'stitch-chart' | 'stitch-chart-transfer'; version: 1; sha256: string; size: number; title: string;
  page: number | null; file_sha256: string; source_number: number; approved_at: string | null;
  advisory: number; carried: boolean; file: PinnedFile; preview: PinnedFile; source: PinnedFile | null;
}

/**
 * A place in an approved written pattern: its hash, the size, the step (a top-level node), the row within it and the turn
 * of each repeat in that row. Reading progress, never a count. Checked against the document by the server and by nativeNav.ts.
 */
export interface NativePlace {
  v: 1; document: string; size: number; node: string; range: number; repeats: { node: string; turn: number }[];
  /** Only in a reading place: what is shown. */
  view?: 'native' | 'source';
  /** Only in a step or bookmark: words chosen from the step's own text. */
  quote?: string;
}

/** The approved written pattern of the pinned revision, as one of its files, and the file it was read from. */
export interface NativeFile {
  authored?: boolean; details?: Record<string,string>;
  /** stitch-native-transfer: passed on to this person, received at `received_at`; approved_at is then empty. */
  schema: 'stitch-native' | 'stitch-native-transfer'; version: 1 | 2; sha256: string; size: number; advisory: number; approved_at: string | null;
  received_at?: string | null; source_number: number;
  file: PinnedFile;
  /** `file` null: the file it was read from is not among this version's files. `previews`: the pictured pages are of that file. */
  source: { file: PinnedFile | null; role: 'pdf' | 'text' | 'source' | null; sha256: string; previews: boolean };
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
  /** False: the project is from the time when patterns were shared, and its pattern is not in the person's library. Copies from before do not say. */
  pattern_available?: boolean;
}

// ── Parts, reminders, working time and photos ──

export type RecordKind = 'part' | 'reminder' | 'work' | 'cue' | 'bookmark';
interface RecordBase { id: string; version: number; removed: boolean }
export interface Part extends RecordBase { name: string; done: boolean; position: number; done_at: string | null }
export interface Reminder extends RecordBase { note: string; due_at: string; state: 'open' | 'done' | 'dismissed'; settled_at: string | null }
/** One stretch of work. `typed`: the person said from when to when. */
export interface Work extends RecordBase { started_at: string; ended_at: string; note: string; source: 'timer' | 'typed' }
/**
 * A place in the project's own pinned pattern revision. `source` '' is none. `page` is a page of the PDF, the number of a
 * picture, or in a text its paragraph, heading, list or table; `quote` holds words that the person chose there.
 */
export interface Anchor {
  source: '' | 'pdf' | 'images' | 'text'; asset: string; page: number; page_offset: number; zoom: number; quote: string;
  /** Or a place in the written pattern, then source is ''. One group with the rest: copies from before do not say. */
  native?: NativePlace | '';
  chart?: ChartPlace | '';
}
export const ANCHOR_FIELDS = ['source', 'asset', 'page', 'page_offset', 'zoom', 'quote', 'native', 'chart'] as const;
/** A working step that the person wrote for themselves. Never part of the pattern, and never checked against it. */
export interface Cue extends RecordBase, Anchor { label: string; body: string; position: number }
export interface Bookmark extends RecordBase, Anchor { name: string; position: number }
export type ProjectRecord = Part | Reminder | Work | Cue | Bookmark;
export interface Photo {
  id: string; version: number; caption: string; taken_on: string; width: number; height: number; created_at: string;
  sha256: string; size: number; thumb_sha256: string; thumb_size: number;
}
export interface Records {
  revision: number; parts: Part[]; reminders: Reminder[]; photos: Photo[];
  /** Not in copies that an earlier version of the app kept. */
  cues?: Cue[]; bookmarks?: Bookmark[];
  /** Only the latest. */
  work: Work[]; work_count: number;
  /** Time that is in several stretches counts once. `overlap_seconds` is how much of it that was. */
  worked_seconds: number; overlap_seconds: number;
}
export interface RecordAnswer { replayed: boolean; applied_version: number; record: ProjectRecord; records: Records }
export interface DueReminder extends Reminder { project_id: string; project_name: string }

export interface ProjectSummary extends ProjectBase { counters: CounterValue[]; parts: { done: number; total: number };
  /** ST-160: the patterns added to it besides its own. Not from servers before that. */
  pattern_ids?: string[];
}

/** ST-160: a pattern added to a project, pinned to the version it had then. */
export interface ProjectPattern {
  id: string; recipe_id: string; revision_id: string; number: number; title: string; added_at: string;
  /** Deleted from its owner's library; the saved version stays readable here. */
  pattern_deleted: boolean;
  latest_number?: number;
}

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
    /** Copies from before do not say. */
    native?: NativeFile | null;
    charts?: ChartFile[];
  };
  counters: Counters;
  notes: { body: string; revision: number };
  position: ReadingPlace & { revision: number };
  /** ST-160: patterns added to it beside its own. Not in copies kept before that, nor from servers before it. */
  patterns?: ProjectPattern[];
  /** Not in copies that an earlier version of the app kept. */
  records?: Records;
  earlier_progress: boolean;
}

export interface RevisionSummary {
  id: string; number: number; title: string; origin: string; captured_at: string; has_text: boolean | number;
  /** An approved written pattern, read from the files of version source_number. */
  native?: {
    authored?: boolean; details?: Record<string,string>;
    source_number: number; approved_at: string | null; advisory: number; sha256?: string; size?: number;
    schema?: 'stitch-native' | 'stitch-native-transfer'; received_at?: string | null;
  } | null;
  /** How many reviewed charts it has (since v0021); each read only from History. */
  charts?: number;
}

/** ST-160: one pattern added to a project, as its pinned version, with the place in it. */
export interface AddedDetail { pattern: ProjectPattern; revision: Project['revision']; position: Project['position'] }

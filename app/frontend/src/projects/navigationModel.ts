/** Group existing routes without breaking saved places, links or offline projects. */
export const WORKSHOP_VIEWS = ['projects', 'recipes', 'sharedPatterns', 'community', 'ravelryFavorites', 'ravelryLibrary', 'inventory', 'shopping', 'calculators', 'yarnDatabase'] as const;
/** Related collections of patterns: one's own, what others shared with one, the Community, and the patterns one saved
 * as favourites on Ravelry and (ST-169) the PDFs of one's own Ravelry library, both offered only with one's own Ravelry
 * connection (WorkshopNav.tsx). */
export const PATTERN_COLLECTIONS = ['recipes', 'sharedPatterns', 'community', 'ravelryFavorites', 'ravelryLibrary'] as const;
/**
 * ST-159: the Workshop is two places. My Library is for reading and finding patterns; My Studio is where one works
 * on them: projects, the stash with its shopping list and yarn database, and the tools.
 */
export const LIBRARY_VIEWS = PATTERN_COLLECTIONS;
export const STUDIO_VIEWS = ['projects', 'inventory', 'shopping', 'yarnDatabase', 'calculators'] as const;
export function primarySection(view: string): string {
  if ((LIBRARY_VIEWS as readonly string[]).includes(view) || view === 'shared') return 'library';
  if ((STUDIO_VIEWS as readonly string[]).includes(view)) return 'studio';
  if (['home', 'timeline'].includes(view)) return 'home';
  return view === 'settings' ? 'account' : view;
}
/** The part of My Studio a view belongs to: the stash also holds the shopping list and the yarn database. */
export function workshopSection(view: string): string {
  if (view === 'community' || view === 'sharedPatterns' || view === 'ravelryFavorites' || view === 'ravelryLibrary') return 'recipes';
  if (['shopping', 'yarnDatabase'].includes(view)) return 'inventory';
  return view;
}

/**
 * What the My Library and My Studio buttons ask for. They are only requests, never places: not views, not start pages
 * and never saved, so a start page of 'projects' still means Projects.
 */
export const LIBRARY_ENTRY = 'my-library';
export const STUDIO_ENTRY = 'my-studio';

/**
 * Where My Library opens: one's own patterns. Without a connection it still goes there and says so, as every
 * collection does; it never sends somebody to My Studio instead. Shared with me cannot be hidden.
 */
export function libraryEntry(hidden: readonly string[] = []): string {
  return PATTERN_COLLECTIONS.find(key => !hidden.includes(key)) ?? 'sharedPatterns';
}

/**
 * Where My Studio opens: Projects, or the next section the person did not hide. Without a connection only what works
 * from this device. The tools cannot be hidden, so they are the last choice.
 */
export function studioEntry(hidden: readonly string[] = [], options: { online?: boolean } = {}): string {
  const order = options.online === false ? ['projects', 'calculators'] : ['projects', 'inventory', 'calculators'];
  return order.find(key => !hidden.includes(key)) ?? 'calculators';
}

/**
 * ST-164: what is shared with one and by one lives in My Library, under Shared. The old Shared area of Home ('shared',
 * in saved places, start pages and links) opens there now.
 */
export function placeOf(view: string): string {
  return view === 'shared' ? 'sharedPatterns' : view;
}

/** Resolves a navigation request. Only the two buttons' own requests are resolved; every other view is itself. */
export function resolveNavigation(view: string, hidden: readonly string[] = [], options: { online?: boolean } = {}): string {
  if (view === LIBRARY_ENTRY) return libraryEntry(hidden);
  if (view === STUDIO_ENTRY) return studioEntry(hidden, options);
  return placeOf(view);
}

/** Where a start page opens: 'library' is My Library as its button resolves it; every other start page is its view. */
export function startView(start: string, hidden: readonly string[] = []): string {
  return start === 'library' ? libraryEntry(hidden) : placeOf(start);
}

/** Which collection a pattern was opened from, so that Back returns there instead of always to one's own patterns. */
export function patternOrigin(view: string | null | undefined): string {
  return (PATTERN_COLLECTIONS as readonly string[]).includes(view as string) ? (view as string) : 'recipes';
}

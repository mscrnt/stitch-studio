/** Group existing routes without breaking saved places, links or offline projects. */
export const WORKSHOP_VIEWS = ['projects', 'recipes', 'sharedPatterns', 'community', 'inventory', 'shopping', 'calculators', 'yarnDatabase'] as const;
/** Three related collections of patterns: one's own, what others shared with one, and the Community. */
export const PATTERN_COLLECTIONS = ['recipes', 'sharedPatterns', 'community'] as const;
export function primarySection(view: string): string {
  if ((WORKSHOP_VIEWS as readonly string[]).includes(view)) return 'workshop';
  if (['home', 'timeline', 'shared'].includes(view)) return 'home';
  return view === 'settings' ? 'account' : view;
}
export function workshopSection(view: string): string {
  if (view === 'community' || view === 'sharedPatterns') return 'recipes';
  if (['shopping', 'yarnDatabase'].includes(view)) return 'inventory';
  return view;
}

/**
 * What the My Workshop button asks for. It is only a request, never a place: it is not a view, not a start page and
 * never saved, so a start page of 'projects' still means Projects.
 */
export const WORKSHOP_ENTRY = 'workshop';

/**
 * Where My Workshop opens: the patterns, with Projects one button away in the Workshop itself. A section the person
 * hid is skipped, and without a connection it opens Projects, which read from this device. The button is never
 * hidden, so the last choice is the calculators, which nobody can hide.
 */
export function workshopEntry(hidden: readonly string[] = [], options: { online?: boolean } = {}): string {
  const order = options.online === false ? ['projects', 'calculators'] : ['recipes', 'projects', 'inventory', 'calculators'];
  return order.find(key => !hidden.includes(key)) ?? 'calculators';
}

/** Resolves a navigation request. Only the Workshop button's own request is resolved; every other view is itself. */
export function resolveNavigation(view: string, hidden: readonly string[] = [], options: { online?: boolean } = {}): string {
  return view === WORKSHOP_ENTRY ? workshopEntry(hidden, options) : view;
}

/** Which collection a pattern was opened from, so that Back returns there instead of always to one's own patterns. */
export function patternOrigin(view: string | null | undefined): string {
  return (PATTERN_COLLECTIONS as readonly string[]).includes(view as string) ? (view as string) : 'recipes';
}

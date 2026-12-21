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

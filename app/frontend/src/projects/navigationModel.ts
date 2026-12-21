/** Group existing routes without breaking saved places, links or offline projects. */
export const WORKSHOP_VIEWS = ['projects', 'recipes', 'community', 'inventory', 'shopping', 'calculators', 'yarnDatabase'] as const;
export function primarySection(view: string): string {
  if ((WORKSHOP_VIEWS as readonly string[]).includes(view)) return 'workshop';
  if (['home', 'timeline', 'shared'].includes(view)) return 'home';
  return view === 'settings' ? 'account' : view;
}
export function workshopSection(view: string): string {
  if (view === 'community') return 'recipes';
  if (['shopping', 'yarnDatabase'].includes(view)) return 'inventory';
  return view;
}

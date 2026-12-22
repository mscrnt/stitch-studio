import { useSyncExternalStore } from 'react';
import { browserStorage } from '../utils/preview.mjs';

/**
 * The extras a person keeps beside the pattern (ST-156). Only what is shown: hiding a tool never changes its steps,
 * counts, notes, time or materials, and turning it back on shows them as they are. The choice is kept on this device, per
 * person and library, with the other stitch_project_v1 keys that signing out forgets (offline/session.ts).
 */
export const TOOLS = ['steps', 'counters', 'progress', 'notes', 'materials', 'helpers'] as const;
export type Tool = typeof TOOLS[number];
export type Tools = Record<Tool, boolean>;

export const toolsKey = (user: string, library: string | null | undefined) => `stitch_project_v1:${encodeURIComponent(user)}:tools:${library ?? ''}`;

/** What the person chose on this device, or null while they have chosen nothing. */
export function readTools(user: string, library: string | null | undefined): Tools | null {
  try {
    const value: unknown = JSON.parse(browserStorage().getItem(toolsKey(user, library)) ?? 'null');
    if (!value || typeof value !== 'object') return null;
    return Object.fromEntries(TOOLS.map(tool => [tool, (value as Record<string, unknown>)[tool] === true])) as Tools;
  } catch {
    return null;
  }
}

export function saveTools(user: string, library: string | null | undefined, tools: Tools): void {
  try { browserStorage().setItem(toolsKey(user, library), JSON.stringify(tools)); } catch { /* this visit only */ }
}

/**
 * Before any choice: everything on a wide screen, which has room beside the pattern. On a narrow one the pattern comes
 * first, with the notes and whatever this project already uses, so that nobody loses sight of their own counts or steps.
 */
export function defaultTools(wide: boolean, used: Partial<Tools>): Tools {
  return Object.fromEntries(TOOLS.map(tool => [tool, wide || tool === 'notes' || used[tool] === true])) as Tools;
}

const WIDE = '(min-width: 900px)';
const watchWide = (listener: () => void) => {
  const query = globalThis.matchMedia?.(WIDE);
  query?.addEventListener('change', listener);
  return () => query?.removeEventListener('change', listener);
};
/** The width at which the workbench shows its side panel (projects.css). */
export const useWide = (): boolean => useSyncExternalStore(watchWide, () => globalThis.matchMedia?.(WIDE).matches ?? true);

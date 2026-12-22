/** ST-159: a <details> menu closes when a press lands outside it, and any group opened inside it closes with it. */
import { useEffect, type RefObject } from 'react';

/** Closes the menu and every group inside it. */
export function closeMenu(menu: HTMLDetailsElement | null | undefined) {
  if (!menu) return;
  menu.open = false;
  menu.querySelectorAll('details').forEach(group => { group.open = false; });
}

export function useCloseOutside(ref: RefObject<HTMLDetailsElement | null>) {
  useEffect(() => {
    const away = (event: PointerEvent) => {
      const menu = ref.current;
      if (menu?.open && !menu.contains(event.target as Node)) closeMenu(menu);
    };
    document.addEventListener('pointerdown', away, true);
    return () => document.removeEventListener('pointerdown', away, true);
  }, [ref]);
}

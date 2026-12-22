/** The compact bar of controls at the top of a feed. It keeps a seat of its own size in the page, stays at the top of
 * the screen while one reads, slides away on the way down and comes back on a small push up. */
import type { ReactNode } from 'react';
import { useHideOnScroll } from './useHideOnScroll.ts';
import './chrome.css';

export default function ScrollChrome({ label, className = '', children }: { label?: string; className?: string; children: ReactNode }) {
  const { slot, ref, hidden } = useHideOnScroll<HTMLDivElement>();
  return (
    <div ref={slot} className={`scroll-chrome-slot ${className}`.trim()}>
      <div ref={ref} aria-label={label} className={`scroll-chrome${hidden ? ' scroll-chrome--away' : ''}`} data-scroll-chrome={hidden ? 'away' : 'here'}>
        {children}
      </div>
    </div>
  );
}

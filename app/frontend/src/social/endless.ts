/** ST-165: the feed loads its next page as the reader reaches the end of it, in place of pressing Show more.
 *
 * A step is one page of one source, named by that source and its cursor (`native:<cursor>`, `friends:<page>`). A step
 * runs once at a time, and a step that came is never asked for again, so a cursor that does not move cannot loop.
 * Without the reader scrolling, at most `auto` pages load by themselves in a row: a page that holds nothing to show,
 * or an end of the feed that stays on the screen, stops there and the Show more button carries on. That button is
 * always there while there is more and nothing is loading, so a keyboard or a screen reader never depends on scrolling.
 * A page that failed is asked once more by itself after `wait`, or when the server said, then Try now. A server that
 * asks for more than `longest` is not asked again by itself at all: Try now waits for the reader.
 * `reset` (another view, order or account, or leaving the page) forgets everything: an answer that comes late is
 * dropped here before it marks or counts anything, as well as by the page's own turn counters. */

export interface Step {
  key: string;
  /** Loads the page: true when it came, false (or a refusal) when it did not. */
  run: () => Promise<boolean>;
}

export type EndlessState = 'idle' | 'loading' | 'waiting' | 'failed' | 'paused';

export interface Endless {
  /** The steps that would load more now, from the page as it is drawn. */
  offer(steps: Step[]): void;
  /** Whether the end of the feed is on the screen. */
  visible(seen: boolean): void;
  /** The reader scrolled: pages may load by themselves again. */
  scrolled(): void;
  /** Show more or Try now. */
  ask(): void;
  reset(): void;
  stop(): void;
  state(): EndlessState;
}

interface Options {
  auto?: number;
  wait?: number;
  /** Seconds: a server that asks for a longer break than this gets a deliberate Try now, not a timer. */
  longest?: number;
  onState?: (state: EndlessState) => void;
  later?: (run: () => void, ms: number) => unknown;
  cancel?: (handle: unknown) => void;
}

/** Seconds the server asked us to wait, from a refusal that says so (ApiError's detail.retry_after, as ravelry/errors.ts
 * reads it), as it said them: never shortened. */
export function waitOf(problem: unknown): number {
  const value = Number((problem as { detail?: { retry_after?: unknown } } | null)?.detail?.retry_after);
  return Number.isFinite(value) && value > 0 ? value : 0;
}

export function endless({ auto = 3, wait = 3000, longest = 300, onState = () => undefined,
  later = (run, ms) => setTimeout(run, ms), cancel = handle => clearTimeout(handle as ReturnType<typeof setTimeout>) }: Options = {}): Endless {
  let steps: Step[] = [];
  let running = new Set<string>();
  let done = new Set<string>();
  let burst = 0;        // pages loaded by themselves since the reader last scrolled or asked
  let failures = 0;     // in a row
  let seen = false;
  let turn = 0;
  let timer: unknown = null;
  let now: EndlessState = 'idle';
  let stopped = false;
  const set = (next: EndlessState) => { if (next !== now) { now = next; onState(next); } };
  const clearTimer = () => { if (timer !== null) { cancel(timer); timer = null; } };

  /** `ask`: the reader pressed Show more or Try now, and the budget starts again. `auto`: a page loads by itself, and
   * counts. `retry`: the one automatic retry of a page that failed; that page already counted, and it neither counts
   * again nor starts the budget again, so failures cannot keep pages loading without the reader. */
  const go = (how: 'ask' | 'auto' | 'retry') => {
    if (stopped || running.size) return;
    const open = steps.filter(step => !done.has(step.key));
    if (!open.length) { set('idle'); return; }
    if (how === 'auto' && burst >= auto) { set('paused'); return; }
    clearTimer();
    if (how === 'ask') burst = 0;
    else if (how === 'auto') burst += 1;
    const mine = turn;
    set('loading');
    let retry = 0;
    let failed = false;
    void Promise.all(open.map(async step => {
      running.add(step.key);
      try {
        const came = await step.run();
        if (mine !== turn) return;   // for a list that is gone: the same cursor in the new one is still asked
        if (came) done.add(step.key);
        else failed = true;
      } catch (problem) {
        if (mine !== turn) return;
        failed = true;
        retry = Math.max(retry, waitOf(problem));
      }
    })).then(() => {
      if (mine !== turn || stopped) return;
      running = new Set();
      if (failed) {
        failures += 1;
        if (failures === 1 && retry <= longest) {
          set('waiting');
          timer = later(() => { timer = null; if (mine === turn) go('retry'); }, Math.max(wait, retry * 1000));
        } else set('failed');
        return;
      }
      failures = 0;
      set('idle');
      // The page draws what came first: the steps it then offers are asked for, while the end is still in view.
    });
  };

  return {
    offer(next) {
      steps = next;
      if (seen && now === 'idle' && next.some(step => !done.has(step.key))) go('auto');
    },
    visible(value) { seen = value; if (value && now !== 'waiting' && now !== 'failed') go('auto'); },
    scrolled() {
      burst = 0;
      if (now === 'paused') set('idle');
      if (seen && now === 'idle') go('auto');   // still at the end, and reading on: the reader's own scrolling asks
    },
    ask() { failures = 0; go('ask'); },
    reset() {
      turn += 1; clearTimer();
      running = new Set(); done = new Set(); burst = 0; failures = 0;
      set('idle');
    },
    stop() { stopped = true; turn += 1; clearTimer(); },
    state: () => now,
  };
}

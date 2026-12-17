/**
 * The rules of the timer. It measures the time between Start and Stop, and nothing that anybody does in between.
 *
 * A device can sleep, be closed or have its clock changed, and then nobody knows whether the hours in between were
 * work. So a run is only counted on its own when that is certain. Otherwise the person is asked, and until they
 * answer it neither runs on nor counts. Nothing here reads a clock: whoever calls says what the clocks show.
 */

/** Why a run needs an answer. `closed`: no window was there to see it. `clock`: the clock was changed. */
export type RunReason = 'closed' | 'clock' | 'long' | 'signed_out' | 'restored';

/** At most one per project and browser, shared by its windows. A pause ends a stretch of work, and going on begins the next one. */
export interface Run {
  /** Becomes the id of the stretch of work, so finishing the same run twice makes one record. */
  id: string;
  state: 'running' | 'paused' | 'review';
  /** In milliseconds, by the server's clock as far as it is known. The same for `seen` and `until`. */
  started: number;
  /** When a window last saw it running. */
  seen: number;
  /** How far the server's clock was in front of this device's. Null while the server has not been heard. */
  offset: number | null;
  reason: RunReason | null;
  /** For a review: when the question came up. */
  until: number;
  /** The name of the project, for a question that another project asks. */
  label: string;
}

/** What the clocks of this device show at one moment. */
export interface Moment {
  wall: number;
  /** Never set back or forward, but on some devices it stands still while they sleep. */
  mono: number;
  offset: number | null;
}

export const SEEN_EVERY = 15_000;
const TOLERANCE = 60_000;
const UNSEEN = 5 * 60_000;
export const LONGEST_RUN = 12 * 3_600_000;
/** Smaller differences are only the time that an answer takes. */
const NOTABLE = 5_000;

/** The time by the server's clock, or by this device's if they agree or nothing else is known. */
export function timeOf({ wall, offset }: Moment, run?: Run | null): number {
  const known = offset ?? run?.offset ?? 0;
  return wall + (Math.abs(known) > NOTABLE ? known : 0);
}

/** Started before the server was heard, so by this device's clock alone. From here on its times are by the server's. */
export const aligned = (run: Run, { offset }: Moment): Run => {
  if (run.offset !== null || offset === null) return run;
  const by = Math.abs(offset) > NOTABLE ? offset : 0;
  return { ...run, started: run.started + by, seen: run.seen + by, until: run.until && run.until + by, offset };
};

export const begin = (id: string, at: Moment, label = ''): Run => {
  const now = timeOf(at);
  return { id, state: 'running', started: now, seen: now, offset: at.offset, reason: null, until: 0, label };
};

export const review = (run: Run, reason: RunReason, until = run.seen): Run => ({ ...run, state: 'review', reason, until: Math.max(until, run.started) });

/** Between these two moments of one window the clock moved by more than the time that passed. Sleeping looks the same. */
export const jumped = (before: Moment, now: Moment): boolean => Math.abs((now.wall - before.wall) - (now.mono - before.mono)) > TOLERANCE;

/** So recently that it ran until now. */
export const justSeen = (run: Run, now: number): boolean => Math.abs(now - run.seen) <= TOLERANCE;

const differ = (one: number | null, other: number | null) => one !== null && other !== null && Math.abs(one - other) > TOLERANCE;

/**
 * Whether the run can still be trusted. `before` is when this window began to watch it, and null when it has not.
 * `heard`: the server's clock was asked just now, after the question came up.
 */
export function judge(run: Run, now: Moment, before: Moment | null, heard: boolean): RunReason | null {
  if (run.state !== 'running') return null;
  const time = timeOf(now, run);
  if (before) {
    // The device slept. Its clock still agrees with the server's as before, so the time is right, and the window was open all along.
    const slept = heard && before.offset !== null && now.offset !== null && !differ(before.offset, now.offset);
    if (differ(before.offset, now.offset) || (jumped(before, now) && !slept)) return 'clock';
  } else {
    if (differ(run.offset, now.offset) || time < run.seen - TOLERANCE) return 'clock';
    if (time - run.seen > UNSEEN) return 'closed';
  }
  if (time < run.started) return 'clock';
  return time - run.started > LONGEST_RUN ? 'long' : null;
}

/** The answers that make sense for a run in review. */
export const canContinue = (run: Run, now: Moment): boolean => {
  const length = timeOf(now, run) - run.started;
  return (run.reason === 'closed' || run.reason === 'clock') && length > 0 && length <= LONGEST_RUN;
};
export const canUseSeen = (run: Run): boolean => stretch(run, run.seen) !== null;

export const iso = (time: number): string => new Date(time).toISOString();

/** The work from the start until then, or null when that is nothing. */
export function stretch(run: Run, until: number): { started_at: string; ended_at: string } | null {
  return until - run.started >= 1_000 ? { started_at: iso(run.started), ended_at: iso(until) } : null;
}

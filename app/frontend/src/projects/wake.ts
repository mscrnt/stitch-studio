/**
 * Keeping the screen on while somebody works, if they ask for it and the browser can.
 *
 * Only on an explicit choice, for this visit of this project's workbench. Nothing remembers it. The screen lock is
 * released when the page goes to the background, the workbench closes, the project or the person changes, or the
 * sign-in ends. Coming back asks again only if the same choice still stands. A request that the browser answers late,
 * after any of that, gives its lock straight back: it never keeps another project or another person's screen on.
 */

export type WakeState = 'unsupported' | 'off' | 'pending' | 'active' | 'refused' | 'paused';

interface Sentinel { release(): Promise<void>; readonly released?: boolean; addEventListener?(type: 'release', listener: () => void): void }
export interface WakePorts {
  /** Null when this browser has no screen wake lock, or the page is not in a secure context. */
  request: ((type: 'screen') => Promise<Sentinel>) | null;
  visible(): boolean;
}

export function browserWake(): WakePorts {
  const lock = typeof navigator !== 'undefined' && (globalThis as { isSecureContext?: boolean }).isSecureContext
    ? (navigator as Navigator & { wakeLock?: { request(type: 'screen'): Promise<Sentinel> } }).wakeLock : undefined;
  return { request: lock ? type => lock.request(type) : null, visible: () => document.visibilityState === 'visible' };
}

export class WakeLease {
  #ports: WakePorts;
  #state: WakeState;
  #wanted = false;
  /** Names one request. Whatever is answered for an older one is given back. */
  #attempt = 0;
  #held: Sentinel | null = null;
  #closed = false;
  #listeners = new Set<() => void>();

  constructor(ports: WakePorts) {
    this.#ports = ports;
    this.#state = ports.request ? 'off' : 'unsupported';
  }

  get state(): WakeState { return this.#state; }
  get wanted(): boolean { return this.#wanted; }

  readonly subscribe = (listener: () => void): (() => void) => {
    this.#listeners.add(listener);
    return () => { this.#listeners.delete(listener); };
  };

  #set(state: WakeState): void {
    if (this.#state === state) return;
    this.#state = state;
    this.#listeners.forEach(listener => listener());
  }

  /** The person's choice. Off gives the lock back at once. */
  async want(on: boolean): Promise<void> {
    if (this.#closed || !this.#ports.request) return;
    this.#wanted = on;
    if (on) await this.#acquire();
    else { this.#drop(); this.#set('off'); }
  }

  async #acquire(): Promise<void> {
    const request = this.#ports.request;
    if (!request || this.#closed || !this.#wanted || this.#held) return;
    if (!this.#ports.visible()) { this.#set('paused'); return; }
    const attempt = ++this.#attempt;
    this.#set('pending');
    let sentinel: Sentinel;
    try {
      sentinel = await request('screen');
    } catch {
      if (attempt === this.#attempt && !this.#closed) { this.#wanted = false; this.#set('refused'); }
      return;
    }
    // Overtaken: closed, turned off, hidden, or another request since. Give it back.
    if (attempt !== this.#attempt || this.#closed || !this.#wanted || !this.#ports.visible()) {
      void sentinel.release().catch(() => undefined);
      return;
    }
    this.#held = sentinel;
    sentinel.addEventListener?.('release', () => {
      if (this.#held !== sentinel) return;
      this.#held = null;   // the browser took it back, for example when the page was hidden
      if (!this.#closed) this.#set(this.#wanted ? 'paused' : 'off');
    });
    this.#set('active');
  }

  #drop(): void {
    this.#attempt += 1;   // a request on its way is overtaken
    const held = this.#held;
    this.#held = null;
    if (held) void held.release().catch(() => undefined);
  }

  /** The page went to the background or came back. */
  visibility(): void {
    if (this.#closed) return;
    if (!this.#ports.visible()) {
      this.#drop();
      if (this.#wanted) this.#set('paused');
    } else if (this.#wanted) void this.#acquire();
  }

  /** The workbench closes, or the project, the person or the visit changes. The choice ends with it. */
  close(): void {
    this.#closed = true;
    this.#wanted = false;
    this.#drop();
    this.#set(this.#ports.request ? 'off' : 'unsupported');
    this.#listeners.clear();
  }
}

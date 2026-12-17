/**
 * A code that somebody opened a link with.
 *
 * It comes after the # of the address. Browsers never send that part to a server and never tell another page about it.
 * It is taken out of the address at once, so it is not in the history either, and stays only in this window.
 */
import { Signal } from '../offline/session.ts';

export class Opened extends Signal<{ code: string }> {
  readonly #name: string;
  constructor(name: string) { super({ code: '' }); this.#name = name; }

  /** People paste the whole link or only the code. */
  readonly codeIn = (text: string): string => (new RegExp(`[#?&]${this.#name}=([^&#\\s]+)`).exec(text)?.[1] ?? text).trim();

  readonly #take = (): void => {
    const { hash, pathname, search } = window.location;
    if (!hash.includes(`${this.#name}=`)) return;
    window.history.replaceState(window.history.state, '', pathname + search);
    this.set({ code: this.codeIn(hash) });
  };

  /** Also when a link is opened in a window where the app is already running. */
  watch(): void {
    this.#take();
    window.addEventListener('hashchange', this.#take);
  }
}

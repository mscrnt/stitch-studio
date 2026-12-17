/**
 * An invitation somebody opened or typed in.
 *
 * Its code comes after the # of the address. Browsers never send that part to a server and never tell another page about
 * it. It is taken out of the address at once, so it is not in the history either, and stays only in this window.
 */
import { Signal } from '../offline/session.ts';

const NAME = 'invite_token';

export const invited = new Signal({ code: '' });

export const invitationLink = (code: string): string => `${window.location.origin}/#${NAME}=${code}`;

/** People paste the whole link or only the code. */
export function codeIn(text: string): string {
  const found = new RegExp(`[#?&]${NAME}=([^&#\\s]+)`).exec(text);
  return (found ? found[1]! : text).trim();
}

function take(): void {
  const { hash, pathname, search } = window.location;
  if (!hash.includes(`${NAME}=`)) return;
  window.history.replaceState(window.history.state, '', pathname + search);
  invited.set({ code: codeIn(hash) });
}

/** Also when a link is opened in a window where the app is already running. */
export function watchInvitations(): void {
  take();
  window.addEventListener('hashchange', take);
}

/**
 * Back from Ravelry (ST-152). The server sends the browser to /#ravelry=<outcome>: only that word, never a code or a
 * token. It is taken out of the address at once (access/fragment.ts), and a word that this version does not send is
 * ignored where it is shown (connection.ts outcomeKey).
 */
import { Opened } from '../access/fragment.ts';
import { Signal } from '../offline/session.ts';

export const returned = new Opened('ravelry');

/**
 * A page asked for My Account, Connections, because the member's Ravelry connection has to be made again (ST-153 R2).
 * One request, by the sign-in (`visit`) that made it: App opens Connections once for that sign-in and puts the request
 * back to nothing at once, so it never opens again for another account or a later change of the signed-in state.
 */
export const connectionsWanted = new Signal<{ at: number; visit: unknown }>({ at: 0, visit: null });

/**
 * Back from Ravelry (ST-152). The server sends the browser to /#ravelry=<outcome>: only that word, never a code or a
 * token. It is taken out of the address at once (access/fragment.ts), and a word that this version does not send is
 * ignored where it is shown (connection.ts outcomeKey).
 */
import { Opened } from '../access/fragment.ts';

export const returned = new Opened('ravelry');

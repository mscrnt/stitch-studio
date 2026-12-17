/** An invitation somebody opened or typed in. */
import { Opened } from './fragment.ts';

export const invited = new Opened('invite_token');
export const codeIn = invited.codeIn;
export const invitationLink = (code: string): string => `${window.location.origin}/#invite_token=${code}`;

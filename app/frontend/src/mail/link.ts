/** A link out of a message: to make an account, to confirm an address, or to choose a new password. */
import { Opened } from '../access/fragment.ts';

export const mailed = new Opened('mail_link');

export type Purpose = 'join' | 'address' | 'reset';
/** The purpose is in front of the code, see app/mail/grants.py. Anything else is treated as a link that does not work. */
export const purposeOf = (code: string): Purpose => {
  const purpose = code.slice(0, code.indexOf('.'));
  return purpose === 'address' || purpose === 'reset' ? purpose : 'join';
};

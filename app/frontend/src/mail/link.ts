/** A link out of a message: to make an account, to confirm an address, or to choose a new password. */
import { Opened } from '../access/fragment.ts';
import { Signal } from '../offline/session.ts';
import { currentVisit, onVisitEnd, visitIsOver } from '../offline/visit.ts';

export const mailed = new Opened('mail_link');

/** A welcome confirms an address like 'address' does, and is used without asking: signing in was what it asked for. */
export type Purpose = 'join' | 'address' | 'welcome' | 'reset';
/** The purpose is in front of the code, see app/mail/grants.py. Anything else is treated as a link that does not work. */
export const purposeOf = (code: string): Purpose => {
  const purpose = code.slice(0, code.indexOf('.'));
  return purpose === 'address' || purpose === 'reset' || purpose === 'welcome' ? purpose : 'join';
};
/** Those wait until their own account is signed in, see App.jsx. */
export const afterSignIn = (code: string) => purposeOf(code) === 'address' || purposeOf(code) === 'welcome';
/**
 * What a welcome did that went along with the first password, for App.jsx to say once, and only to that account in
 * that library. Its address is nobody else's business.
 */
export interface Welcomed { address: string; problem: string; user: string; library: string }
const NOTHING: Welcomed = { address: '', problem: '', user: '', library: '' };
export const welcomed = new Signal<Welcomed>(NOTHING);
export const forgetWelcome = (): void => welcomed.set(NOTHING);
/** Once the visit of `user` has begun, see LoginPage.tsx. If it is not theirs by then, nothing is said. */
export function tellWelcome(user: string, address: string, problem: string): void {
  const { user: now, library } = currentVisit();
  if (visitIsOver() || now !== user || (!address && !problem)) return;
  welcomed.set({ address, problem, user, library: library ?? '' });
}
// Whoever leaves takes it along: after another person, another library or an ended sign-in it is gone.
onVisitEnd(() => {
  const held = welcomed.get();
  if (!held.user) return;
  const { user, library } = currentVisit();
  if (visitIsOver() || user !== held.user || (library ?? '') !== held.library) forgetWelcome();
});

/** The parts of the app context that TypeScript pages use, typed here because the context itself is still JavaScript. */
import { useApp as useAppContext } from '../utils/AppContext.jsx';
import type { SignInNote } from '../offline/session.ts';
import type { Profile } from '../offline/store.ts';
import type { Visit } from '../offline/visit.ts';
import type { Translate } from './text.ts';

export const useApp = useAppContext as unknown as () => {
  t: Translate; language: string; loading:boolean; user: { id: string; username: string; is_admin?: boolean; two_factor?: boolean; library?: string; records_waiting?: boolean; preview?:{id:string;actor:string;expires_at:string} };
  branding: {features?:{ai?:boolean}};
  refreshBranding: () => Promise<unknown>;
  visit: Visit; signInNote: SignInNote; login: (user: Profile) => Promise<void>; logout: () => void;
};

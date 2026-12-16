/** Signing in again on top of open work: the one place that knows whether that page is open, and the notice for what covers the bar. */
import { useSyncExternalStore } from 'react';
import { CloudOff } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { Signal, status } from './session.ts';
import './offline.css';

const asked = new Signal({ signIn: false });
export const askSignIn = (signIn = true): void => asked.set({ signIn });

const useEnded = () => useSyncExternalStore(status.subscribe, status.get).ended;

export function useSigningIn(): boolean {
  const ended = useEnded();
  return useSyncExternalStore(asked.subscribe, asked.get).signIn && ended;
}

/** A window over the page covers the bar with the notices. This is the same notice, inside that window. */
export function EndedNotice() {
  const { t } = useApp();
  const ended = useEnded();
  const signingIn = useSigningIn();
  if (!ended || signingIn) return null;
  return (
    <div className="ended-notice" role="status">
      <p><CloudOff size={16} /> <span>{t('sessionEndedHere')}</span> <button type="button" onClick={() => askSignIn()}>{t('signInAgain')}</button></p>
    </div>
  );
}

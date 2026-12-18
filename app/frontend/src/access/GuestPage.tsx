/**
 * The Community patterns for somebody who is not signed in, if the administrators let guests see them.
 * It knows nothing about who used this browser before, and keeps nothing: the server is asked each time.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { LogIn } from 'lucide-react';
import AppBrand from '../components/AppBrand.jsx';
import { Catalog } from '../community/Catalog.tsx';
import Pattern from '../community/Pattern.tsx';
import { communityFile } from '../publishing/api.ts';
import { communityNative } from '../community/api.ts';
import { ApiError } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { FormDialog } from '../stash/parts.tsx';
import { guestBrowse, guestBytes, guestPreview, type PublicFacts, type PublicPattern } from './api.ts';
import './access.css';

const codeOf = (error: unknown) => (error instanceof ApiError ? error.code : '');

export default function GuestPage({ onSignIn }: { onSignIn: () => void }) {
  const { t } = useApp();
  const [entries, setEntries] = useState<PublicFacts[] | null>(null);
  const [failed, setFailed] = useState('');
  const [closed, setClosed] = useState(false);
  const [open, setOpen] = useState<PublicFacts | null>(null);
  const [shown, setShown] = useState<PublicPattern | null>(null);
  const [problem, setProblem] = useState('');

  // Answers can overtake each other, so only the last look counts: it is about the list and about the pattern that is open.
  const latest = useRef(0), listed = useRef(false), wanted = useRef<PublicFacts | null>(null);
  /** Opens a pattern, or none, and asks for the list again if that is due. What was asked for earlier changes nothing any more. */
  const look = useCallback(async (entry: PublicFacts | null, again = false): Promise<void> => {
    const turn = ++latest.current, current = () => turn === latest.current;
    if (entry?.id !== wanted.current?.id) { setShown(null); setProblem(''); }
    wanted.current = entry;
    setOpen(entry);
    if (again) listed.current = false;
    const due = !listed.current;
    try {
      let now = entry;
      if (due) {
        const found = await guestBrowse();
        if (!current()) return;
        listed.current = true;
        setEntries(found);
        setFailed('');
        setClosed(false);
        now = found.find(item => item.id === entry?.id) ?? null;
        if (entry && !now) throw new ApiError(404, 'community_not_found', '');   // it was withdrawn while it was open
      }
      if (!now) return;
      const full = await guestPreview(now.id);
      if (!current()) return;
      setShown(full);
      setProblem('');
    } catch (error) {
      if (!current()) return;
      if (codeOf(error) === 'community_not_public') {
        // Whatever was on the screen goes as soon as the server says that guests do not see it any more.
        listed.current = false;
        wanted.current = null;
        setClosed(true);
        setEntries(null);
        setOpen(null);
        setShown(null);
        return;
      }
      const gone = codeOf(error) === 'community_not_found', text = t(gone ? 'communityError_community_not_found' : 'communityLoadFailed');
      if (gone) setShown(null);
      if (!listed.current) setFailed(text);
      if (entry) setProblem(text);
      if (gone && !due) await look(entry, true);   // then the list is old, too
    }
  }, [t]);
  useEffect(() => {
    void look(wanted.current, true);
    const back = () => { if (document.visibilityState === 'visible') void look(wanted.current, true); };   // it may have been withdrawn in the meantime
    document.addEventListener('visibilitychange', back);
    return () => { latest.current += 1; document.removeEventListener('visibilitychange', back); };
  }, [look]);

  return (
    <div className="guest-page">
      <header className="guest-bar">
        <AppBrand variant="login" />
        <button type="button" className="project-button project-button--main" onClick={onSignIn}><LogIn size={18} aria-hidden="true" /> {t('signIn')}</button>
      </header>
      <main id="page" tabIndex={-1} className="projects-page community-page">
        <header className="projects-head"><div><h1>{t('communityTitle')}</h1>{!closed && <p>{t('guestIntro')}</p>}</div></header>
        {closed ? <p className="project-note" role="status">{t('guestClosed')}</p> : <Catalog entries={entries} failed={failed} onRetry={() => void look(wanted.current, true)} onOpen={entry => void look(entry)} />}
      </main>
      {open && (
        <FormDialog title={shown?.title ?? open.title} action={t('guestSignIn')} t={t} wide local done error={problem} onSubmit={onSignIn} onClose={() => void look(null)}>
          {shown ? <Pattern entry={shown} file={position => communityFile(open.id, position, true)} native={communityNative(open.id, true)} nativeLoad={guestBytes} /> : !problem && <p role="status">{t('loading')}</p>}
        </FormDialog>
      )}
    </div>
  );
}

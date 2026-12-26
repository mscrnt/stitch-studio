/**
 * The Community patterns for somebody who is not signed in, if the administrators let guests see them.
 * It knows nothing about who used this browser before, and keeps nothing: the server is asked each time.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { LogIn } from 'lucide-react';
import AppBrand from '../components/AppBrand.jsx';
import { Catalog, NO_CHOICE, type Choice } from '../community/Catalog.tsx';
import Pattern from '../community/Pattern.tsx';
import CopyLink from '../community/CopyLink.tsx';
import { forgetPattern, patternWanted } from '../community/link.ts';
import { communityCover, communityFile } from '../publishing/api.ts';
import { communityNative } from '../community/api.ts';
import { useCatalogPages } from '../community/useCatalogPages.ts';
import { ApiError } from '../projects/api.ts';
import { useApp } from '../projects/app.ts';
import { useEndless } from '../social/useEndless.ts';
import { FormDialog } from '../stash/parts.tsx';
import { guestBytes, guestPage, guestPreview, type PublicFacts, type PublicPattern } from './api.ts';
import '../social/social.css';
import './access.css';

const codeOf = (error: unknown) => (error instanceof ApiError ? error.code : '');
/** Guests are not let in (any more): the answer of any page of the list, a later one too, ends it at once. */
const shutOut = (error: unknown) => codeOf(error) === 'community_not_public';

export default function GuestPage({ onSignIn }: { onSignIn: () => void }) {
  const { t } = useApp();
  const [closed, setClosed] = useState(false);
  const [open, setOpen] = useState<PublicFacts | null>(null);
  const [shown, setShown] = useState<PublicPattern | null>(null);
  const [problem, setProblem] = useState('');
  // ST-167: a page at a time, narrowed by the server as the choice changes, as for members (useCatalogPages): the
  // choice goes in the body of the request, never in the address, and an answer for an earlier choice changes nothing.
  const [choice, setChoice] = useState<Choice>(NO_CHOICE);
  const pages = useCatalogPages(guestPage, choice, !closed, undefined, shutOut);
  const entries = closed ? null : pages.entries;
  const steps = pages.step && !closed ? [pages.step] : [];
  const going = useEndless(steps, `guest:${JSON.stringify(choice)}:${closed}`);
  const busy = going.state === 'loading' || going.state === 'waiting';

  // Answers can overtake each other, so only the last look at a pattern counts.
  const latest = useRef(0), wanted = useRef<PublicFacts | null>(null);
  /** Whatever was on the screen goes as soon as the server says that guests do not see it any more. */
  const close = useCallback(() => {
    latest.current += 1;
    wanted.current = null;
    pages.setEntries(null);
    setClosed(true);
    setOpen(null);
    setShown(null);
  }, [pages.setEntries]);
  useEffect(() => { if (codeOf(pages.failed) === 'community_not_public') close(); }, [pages.failed, close]);
  /** Opens a pattern, or none. What was asked for earlier changes nothing any more. */
  const look = useCallback(async (entry: PublicFacts | null): Promise<void> => {
    const turn = ++latest.current, current = () => turn === latest.current;
    if (entry?.id !== wanted.current?.id) { setShown(null); setProblem(''); }
    wanted.current = entry;
    setOpen(entry);
    if (!entry) return;
    try {
      const full = await guestPreview(entry.id);
      if (!current()) return;
      setShown(full);
      setProblem('');
    } catch (error) {
      if (!current()) return;
      if (codeOf(error) === 'community_not_public') { close(); return; }
      const gone = codeOf(error) === 'community_not_found';
      if (gone) { setShown(null); pages.reload(); }   // it was withdrawn while it was open: then the list is old, too
      setProblem(t(gone ? 'communityError_community_not_found' : 'communityLoadFailed'));
    }
  }, [t, close, pages.reload]);
  // ST-181: a shared link to one pattern opens it over the list; closed, the address is that of the list again.
  useEffect(() => { const id = patternWanted(window.location.hash); if (id) void look({ id, title: '' } as PublicFacts); }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  const closedNow = useRef(closed);
  closedNow.current = closed;
  useEffect(() => {
    // It may have been withdrawn, or guests let in again, in the meantime: the list and the open pattern are asked again.
    const back = () => {
      if (document.visibilityState !== 'visible') return;
      if (closedNow.current) setClosed(false); else pages.reload();
      void look(wanted.current);
    };
    document.addEventListener('visibilitychange', back);
    return () => { latest.current += 1; document.removeEventListener('visibilitychange', back); };
  }, [look, pages.reload]);
  const failed = pages.failed && !closed ? t('communityLoadFailed') : '';

  return (
    <div className="guest-page">
      <header className="guest-bar">
        <AppBrand variant="login" />
        <button type="button" className="project-button project-button--main" onClick={onSignIn}><LogIn size={18} aria-hidden="true" /> {t('signIn')}</button>
      </header>
      <main id="page" tabIndex={-1} className="projects-page community-page">
        <header className="projects-head"><div><h1>{t('communityTitle')}</h1>{!closed && <p>{t('guestIntro')}</p>}</div></header>
        {closed ? <p className="project-note" role="status">{t('guestClosed')}</p> : <>
          <Catalog entries={entries} failed={failed} onRetry={pages.reload} onOpen={entry => void look(entry)}
            choice={choice} onChoice={setChoice} offered={pages.facets} cover={entry => communityCover(entry.id, true, entry.cover_tag)} />
          {entries !== null && (entries.length > 0 || steps.length > 0) && <div className="social-end" data-feed-end={steps.length ? going.state : 'end'}>
            <div ref={going.end} className="social-end-watch" aria-hidden="true" />
            <p className="project-hint social-end-note" role="status" aria-live="polite">
              {busy ? t('socialMoreLoading') : going.state === 'failed' ? t('socialMoreFailed') : !steps.length ? t('socialEnd') : ''}</p>
            {steps.length > 0 && !busy && <button type="button" className="project-button" onClick={going.ask} data-more>
              {t(going.state === 'failed' ? 'saveRetryNow' : 'socialMore')}</button>}
          </div>}
        </>}
      </main>
      {open && (
        <FormDialog title={shown?.title ?? open.title} action={t('guestSignIn')} t={t} wide local done error={problem} onSubmit={onSignIn} onClose={() => { forgetPattern('#community'); void look(null); }}
          footer={shown && <CopyLink id={open.id} />}>
          {shown ? <Pattern entry={shown} file={position => communityFile(open.id, position, true)} native={communityNative(open.id, true)} nativeLoad={guestBytes} cover={communityCover(open.id, true, shown.cover_tag)} /> : !problem && <p role="status">{t('loading')}</p>}
        </FormDialog>
      )}
    </div>
  );
}

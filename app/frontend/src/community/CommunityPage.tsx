import { useCallback, useEffect, useRef, useState } from 'react';
import { Check, LibraryBig, Settings2 } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { newId } from '../projects/api.ts';
import { fill } from '../projects/text.ts';
import { useStatus } from '../offline/Offline.tsx';
import { FormDialog } from '../stash/parts.tsx';
import { adopt, browse, explain, isUnsure, preview, type Entry, type Mine, type Preview } from './api.ts';
import { Catalog } from './Catalog.tsx';
import Curation from './Curation.tsx';
import Pattern from './Pattern.tsx';

/** `waiting`: the requests of this page that nobody has answered. They outlive the dialog, so that a second try is the same request. */
function PreviewDialog({ entry, mine, waiting, onMine, onStale, onOpen, onClose }: {
  entry: Entry; mine: Mine | null; waiting: Map<string, string>; onMine: (mine: Mine) => void; onStale: () => void; onOpen: (recipe: string) => void; onClose: () => void;
}) {
  const { t } = useApp();
  const { online } = useStatus();
  const [shown, setShown] = useState<Preview | null>(null);
  const [busy, setBusy] = useState(false);
  const [unsure, setUnsure] = useState(waiting.has(entry.id));
  const [error, setError] = useState('');
  const [added, setAdded] = useState(false);
  const message = useRef<HTMLParagraphElement>(null);

  const load = useCallback(() => preview(entry.id).then(found => { setShown(found); return true; }, reason => { setError(explain(reason, t, 'communityLoadFailed')); return false; }), [entry.id]);
  useEffect(() => { if (online && !shown) { setError(''); void load(); } }, [online, shown, load]);
  useEffect(() => { if (added) message.current?.focus(); }, [added]);

  const add = async () => {
    if (!shown) return;
    const operation = waiting.get(entry.id) ?? newId();
    waiting.set(entry.id, operation);
    setBusy(true);
    setError('');
    try {
      const copy = await adopt(operation, entry.id, shown.version);
      waiting.delete(entry.id);
      setUnsure(false);
      onMine({ recipe_id: copy.recipe_id, version: copy.version });
      setAdded(true);
    } catch (reason) {
      const unknown = isUnsure(reason);
      setUnsure(unknown);
      if (!unknown) {
        waiting.delete(entry.id);
        onStale();
        await load();   // a newer version is shown before anybody agrees to it
      }
      setError(explain(reason, t));
    }
    setBusy(false);
  };
  return (
    <FormDialog title={shown?.title ?? entry.title} action={t(mine ? 'communityOpen' : busy ? 'communityAdding' : 'communityAdd')} t={t} wide busy={busy}
      done={Boolean(mine)} unsure={unsure && !mine} error={online ? (mine ? '' : error) : t('communityNeedsConnection')} disabled={!shown && !mine}
      onSubmit={() => { if (mine) onOpen(mine.recipe_id); else void add(); }} onClose={onClose}>
      {mine && <p ref={message} tabIndex={-1} className="project-note" role="status"><Check size={18} aria-hidden="true" /> {t(added ? 'communityDone' : 'communityHave')}
        {shown && mine.version !== shown.version && <> {fill(t('communityNewer'), { mine: mine.version, now: shown.version })}</>}</p>}
      {shown ? <Pattern entry={shown} /> : !error && <p role="status">{t('loading')}</p>}
    </FormDialog>
  );
}

export default function CommunityPage({ onOpenRecipe }: { onOpenRecipe: (recipe: string) => void }) {
  const { t, user, language } = useApp();
  const { online } = useStatus();
  const [entries, setEntries] = useState<Entry[] | null>(null);
  const [failed, setFailed] = useState('');
  const [open, setOpen] = useState<Entry | null>(null);
  const [managing, setManaging] = useState(false);
  const waiting = useRef(new Map<string, string>()).current;

  const load = useCallback(() => {
    browse().then(found => {
      found.forEach(entry => { if (entry.mine) waiting.delete(entry.id); });
      setEntries(found);
      setFailed('');
    }, reason => setFailed(explain(reason, t, 'communityLoadFailed')));
  }, [waiting, language]);
  useEffect(() => { if (online && !managing) load(); }, [online, managing, load]);

  const mine = open && (entries?.find(entry => entry.id === open.id)?.mine ?? null);

  return (
    <div className="projects-page community-page">
      <header className="projects-head">
        <div><h1>{t('communityTitle')}</h1><p>{t(managing ? 'communityManageText' : 'communityIntro')}</p></div>
        {user.is_admin && (
          <button type="button" className="project-button" data-manage onClick={() => setManaging(!managing)}>
            {managing ? <LibraryBig size={18} /> : <Settings2 size={18} />} {t(managing ? 'communityBack' : 'communityManage')}
          </button>
        )}
      </header>
      {managing ? <Curation /> : (
        <Catalog entries={entries} failed={failed} online={online} onRetry={load} onOpen={setOpen}
          mark={entry => entry.mine && <span className="project-badge project-badge--active community-mine"><Check size={14} aria-hidden="true" /> {t('communityMine')}</span>} />
      )}
      {open && !managing && (
        <PreviewDialog key={open.id} entry={open} mine={mine} waiting={waiting} onStale={load} onOpen={onOpenRecipe} onClose={() => setOpen(null)}
          onMine={copy => setEntries(all => all?.map(entry => (entry.id === open.id ? { ...entry, mine: copy } : entry)) ?? null)} />
      )}
    </div>
  );
}

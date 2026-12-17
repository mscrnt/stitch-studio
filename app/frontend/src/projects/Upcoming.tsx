/** The open reminders of all own projects, the next one first. Shown in the app only; nothing is sent anywhere. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useStatus } from '../offline/Offline.tsx';
import { deviceStore } from '../offline/store.ts';
import { browseReminders, projectSync, type Upcoming as Found } from './api.ts';
import { useApp } from './app.ts';
import { ReminderRow, useSeconds } from './Progress.tsx';
import type { Fields } from './records.ts';

const FIRST = 4;

export default function Upcoming({ onOpen }: { onOpen: (project: string) => void }) {
  const { t, user } = useApp();
  const { online } = useStatus();
  const [found, setFound] = useState<Found | null>(null);
  const [failed, setFailed] = useState('');
  const [all, setAll] = useState(false);
  const mounted = useRef(true);
  const asked = useRef(0);
  useSeconds(false);

  const load = useCallback(() => {
    const mine = asked.current += 1;
    browseReminders().then(next => { if (mounted.current && mine === asked.current) { setFound(next); setFailed(''); } },
      () => { if (mounted.current && mine === asked.current) setFailed('projectsLoadFailed'); });
  }, [online]);
  useEffect(() => {
    mounted.current = true;
    load();
    const unwatch = deviceStore.watch(message => { if (message.topic === 'records') load(); });
    return () => { mounted.current = false; unwatch(); };
  }, [load]);

  const set = async (item: Found['reminders'][number], change: Fields) => {
    const { records } = projectSync(user.id, item.project_id);
    await records.ready;
    records.change('reminder', item, change);
    // Once when it is stored here, and again when the server has answered.
    const stop = records.subscribe(() => {
      const { unstored, storage, waiting } = records.view();
      if (mounted.current) setFailed(unstored && storage ? 'saveUnstored' : '');
      if (!unstored) load();
      if (!waiting) stop();
    });
  };

  const reminders = found?.reminders ?? [];
  if (!reminders.length && !failed) return null;
  return (
    <section className="upcoming" aria-label={t('upcomingTitle')}>
      <h2>{t('upcomingTitle')}</h2>
      {failed && <p className="project-error" role="alert">{t(failed)} <button type="button" onClick={load}>{t('saveRetryNow')}</button></p>}
      {found?.local && reminders.length > 0 && <p className="project-hint">{t('upcomingLocal')}</p>}
      <ul>
        {reminders.slice(0, all ? undefined : FIRST).map(item => (
          <ReminderRow key={`${item.project_id} ${item.id}`} item={item} onSet={change => void set(item, change)}>
            <span className="reminder-links"><button type="button" onClick={() => onOpen(item.project_id)}>{item.project_name || t('projectUnnamed')}</button></span>
          </ReminderRow>
        ))}
      </ul>
      {reminders.length > FIRST && !all && <button type="button" className="project-button" onClick={() => setAll(true)}>{t('upcomingAll')} ({reminders.length})</button>}
    </section>
  );
}

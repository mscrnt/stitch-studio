/** Settings: which menu sections this person sees, and how large working steps read. Saving needs a connection. */
import { useEffect, useState } from 'react';
import { useStatus } from '../offline/Offline.tsx';
import { useApp } from './app.ts';
import { DEFAULTS, HIDEABLE, PreferenceError, SCALES, START_PAGES, usePreferences, type Section, type StartPage } from './preferences.ts';

const LABELS: Record<Section, string> = {
  projects: 'tabProjects', recipes: 'tabRecipes', community: 'navCommunity', inventory: 'tabInventory', shared: 'navShared',
  timeline: 'navTimeline', stats: 'statistics', help: 'helpTooltip',
};

export default function MenuPreferences() {
  const { t, visit } = useApp();
  const { online } = useStatus();
  const { preferences, known, save } = usePreferences(visit);
  const [hidden, setHidden] = useState<Section[]>(preferences.hidden);
  const [scale, setScale] = useState(preferences.reading_scale);
  const [startPage, setStartPage] = useState<StartPage>(preferences.start_page ?? 'library');
  const [state, setState] = useState<'' | 'busy' | 'saved' | 'stale' | 'failed' | 'offline'>('');
  // The form follows what is saved only when that changes, and can be used only once the server's answer is known:
  // a late answer must never undo a box that the person has just ticked.
  const saved = `${preferences.version}:${preferences.hidden.join()}:${preferences.reading_scale}:${preferences.start_page}`;
  useEffect(() => { setHidden(preferences.hidden); setScale(preferences.reading_scale); setStartPage(preferences.start_page ?? 'resume'); }, [saved]);
  const ready = online && known && state !== 'busy';
  const changed = hidden.join() !== preferences.hidden.join() || scale !== preferences.reading_scale || startPage !== (preferences.start_page ?? 'library');

  const store = async (change: { hidden: Section[]; reading_scale: number; start_page?: StartPage }) => {
    setState('busy');
    try {
      await save(change);
      setState('saved');
    } catch (error) {
      const code = error instanceof PreferenceError ? error.code : '';
      setState(code === 'stale' ? 'stale' : code === 'unreachable' ? 'offline' : 'failed');
    }
  };
  const toggle = (key: Section) => { setState(''); setHidden(hidden.includes(key) ? hidden.filter(item => item !== key) : [...hidden, key]); };

  return (
    <section className="menu-preferences" data-menu-preferences>
      <h4 className="subsection-heading">{t('menuPreferences')}</h4>
      <p className="settings-row-sub">{t('menuPreferencesText')}</p>
      {!online && <p className="project-note" role="status" data-preferences-offline>{t('menuPreferencesOffline')}</p>}
      {online && !known && <p className="project-hint">{t('loading')}</p>}
      <fieldset className="menu-preferences-list" disabled={!ready}>
        <legend>{t('menuPreferencesShown')}</legend>
        <label className="menu-preference menu-preference--scale menu-preference--start">
          <span>{t('startPage')}</span>
          <select data-start-page value={startPage} onChange={event => { setState(''); setStartPage(event.target.value as StartPage); }}>
            {START_PAGES.map(key => <option key={key} value={key}>{t(key === 'resume' ? 'startPageResume' : key === 'library' ? 'navWorkshop' : key === 'home' ? 'navHome' : LABELS[key])}</option>)}
          </select>
          <small>{t('startPageHint')}</small>
        </label>
        <label className="menu-preference menu-preference--fixed"><input type="checkbox" checked disabled /> <span className="menu-preference-names">{t('navWorkshop')} · {t('navHome')} · {t('navStudio')} · {t('account')} · {t('settings')} · {t('logout')}</span> <small>{t('menuPreferencesAlways')}</small></label>
        {HIDEABLE.filter(key=>!['community','timeline','shared'].includes(key)).map(key => (
          <label key={key} className="menu-preference">
            <input type="checkbox" data-section={key} checked={!hidden.includes(key)} onChange={() => toggle(key)} /> {t(LABELS[key])}
          </label>
        ))}
        <label className="menu-preference menu-preference--scale">
          <span>{t('readingSize')}</span>
          <select value={scale} data-reading-scale onChange={event => { setState(''); setScale(Number(event.target.value)); }}>
            {SCALES.map(value => <option key={value} value={value}>{Math.round(value * 100)}%</option>)}
          </select>
        </label>
      </fieldset>
      <div className="household-actions">
        <button type="button" className="project-button project-button--main" data-preferences-save disabled={!ready || !changed}
          onClick={() => void store({ hidden, reading_scale: scale, start_page: startPage })}>{t(state === 'busy' ? 'saving' : 'save')}</button>
        <button type="button" className="project-button" data-preferences-reset disabled={!ready
          || (preferences.hidden.length === 0 && preferences.reading_scale === DEFAULTS.reading_scale && (preferences.start_page ?? 'resume') === 'resume')}
          onClick={() => void store({ hidden: [], reading_scale: DEFAULTS.reading_scale, start_page: 'resume' })}>{t('menuPreferencesReset')}</button>
      </div>
      {state === 'saved' && <p className="status-success" role="status" data-preferences-state="saved">{t('menuPreferencesSaved')}</p>}
      {state === 'stale' && <p className="project-error" role="alert" data-preferences-state="stale">{t('menuPreferencesStale')}</p>}
      {(state === 'failed' || state === 'offline') && <p className="project-error" role="alert" data-preferences-state="failed">{t(state === 'offline' ? 'menuPreferencesOffline' : 'menuPreferencesFailed')}</p>}
    </section>
  );
}

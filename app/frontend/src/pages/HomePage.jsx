import React, { useState } from 'react';
import { Plus } from 'lucide-react';
import { useApp } from '../utils/AppContext';
import TimelinePage from '../social/TimelinePage.tsx';
import './HomePage.css';

/** Social (the view is still called 'home' inside, so saved places, start pages and links keep working): the posts in
 * one readable column, with Trending beside them on a wide screen. ST-164: one's own work, reminders and shopping are
 * in My Studio, and what is shared with one is in My Library > Shared, so Social carries neither. */
export default function HomePage({ onNavigate, onAddRecipe, workQueueDock }) {
  const { t } = useApp();
  // ST-158: the feed puts its way to write a post here, beside Import pattern; the feed keeps the composer.
  const [postSlot, setPostSlot] = useState(null);
  // ST-164: where Trending stands on a wide screen. The feed fills it, and folds it into one line on a narrow one.
  const [trendingSlot, setTrendingSlot] = useState(null);
  return <div className="home-page home-social" data-social-home>
    <header className="projects-head home-head">
      <h1>{t('navHome')}</h1>
      <div className="home-head-actions">
        <button type="button" className="project-button" onClick={onAddRecipe} data-home-import><Plus size={18}/>{t('importRecipe')}</button>
        <span className="home-post-slot" ref={setPostSlot} data-post-slot/>
      </div>
    </header>
    {workQueueDock}
    <div className="home-social-layout">
      <main className="home-feed">
        <TimelinePage embedded postSlot={postSlot} trendingSlot={trendingSlot} onSettings={()=>onNavigate('account')}/>
      </main>
      <aside className="home-trending" aria-label={t('trendingTitle')} ref={setTrendingSlot} data-trending-side/>
    </div>
  </div>;
}

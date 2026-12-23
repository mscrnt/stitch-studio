import React, { useEffect, useRef, useState } from 'react';
import { useApp } from '../utils/AppContext';
import TimelinePage from '../social/TimelinePage.tsx';
import './HomePage.css';

/** Social (the view is still called 'home' inside, so saved places, start pages and links keep working): the posts in
 * one readable column, with Trending beside them on a wide screen. ST-164: one's own work, reminders and shopping are
 * in My Studio, and what is shared with one is in My Library > Shared, so Social carries neither.
 * ST-165: the heading, the Post action and both columns share one centred frame, so they line up. Importing a
 * pattern is My Library's (Add pattern), not Social's. */
export default function HomePage({ onNavigate, workQueueDock }) {
  const { t } = useApp();
  // ST-158: the feed puts its way to write a post here; the feed keeps the composer.
  const [postSlot, setPostSlot] = useState(null);
  // ST-164: where Trending stands on a wide screen. The feed fills it; on a narrow one it opens from the feed's bar.
  const [trendingSlot, setTrendingSlot] = useState(null);
  // ST-165: Trending starts level with the first post, under the feed's bar of controls rather than beside it. The
  // app shell clips sideways, so `position: sticky` cannot hold Trending: it scrolls with the page, as the posts do.
  const layout = useRef(null);
  useEffect(() => {
    const box = layout.current;
    if (!box) return undefined;
    const measure = () => {
      const feed = box.querySelector('.home-feed');
      const seat = feed?.querySelector('.scroll-chrome-slot');
      const below = seat ? Math.max(0, Math.round(seat.getBoundingClientRect().bottom - feed.getBoundingClientRect().top)) : 0;
      box.style.setProperty('--social-chrome-seat', `${below}px`);
    };
    const watch = new ResizeObserver(measure);
    const feed = box.querySelector('.home-feed');
    if (feed) watch.observe(feed);
    measure();
    return () => watch.disconnect();
  }, []);
  return <div className="home-page home-social" data-social-home>
    <div className="home-social-frame">
      <header className="projects-head home-head">
        <h1>{t('navHome')}</h1>
        <div className="home-head-actions">
          <span className="home-post-slot" ref={setPostSlot} data-post-slot/>
        </div>
      </header>
      {workQueueDock}
      <div className="home-social-layout" ref={layout}>
        <main className="home-feed">
          <TimelinePage embedded postSlot={postSlot} trendingSlot={trendingSlot} onSettings={()=>onNavigate('account')}/>
        </main>
        <aside className="home-trending" aria-label={t('trendingTitle')} ref={setTrendingSlot} data-trending-side/>
      </div>
    </div>
  </div>;
}

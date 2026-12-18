import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity, BookOpen, CheckCircle, Dice5,
  FolderOpen, Github, LibraryBig, Package, Plus, Sparkles,
} from 'lucide-react';
import { useApp } from '../utils/AppContext';
import { fetchRecipes, fetchStats, thumbnailUrl } from '../utils/api';
import { browseProjects } from '../projects/api';
import { useStatus } from '../offline/Offline';
import ProjectCard from '../projects/ProjectCard';
import Upcoming from '../projects/Upcoming';
import ShoppingSummary from '../stash/ShoppingSummary.tsx';
import { isEnded } from '../projects/types';
import AppBrand from '../components/AppBrand';
import './HomePage.css';

function StatBubble({ icon, value, label }) {
  return (
    <div className="home-stat">
      <div className="home-stat-icon">{icon}</div>
      <strong>{value ?? '0'}</strong>
      <span>{label}</span>
    </div>
  );
}

function MiniRecipeCard({ recipe, onOpen }) {
  const { t } = useApp();
  const [imgError, setImgError] = useState(false);
  return (
    <button className="home-recipe-card home-recipe-card--discover" onClick={() => onOpen(recipe.id)}>
      <div className="home-recipe-thumb">
        {recipe.thumbnail_path && !imgError ? (
          <img
            src={thumbnailUrl(recipe.id, recipe.thumbnail_version)}
            alt=""
            loading="lazy"
            onError={() => setImgError(true)}
          />
        ) : (
          <span>{{ pdf: 'PDF', text: 'TXT' }[recipe.file_type] || 'IMG'}</span>
        )}
      </div>
      <div className="home-recipe-copy">
        <div className="home-recipe-meta-row">
          <span className="home-recipe-kicker">
            <Sparkles size={12} /> {(recipe.project_status || 'none') === 'none' ? t('projectNone') : t('navInspiration')}
          </span>
        </div>
        <strong>{recipe.title}</strong>
        {recipe.categories?.length > 0 && <span>{recipe.categories.slice(0, 2).join(' · ')}</span>}
      </div>
    </button>
  );
}

function MobileLatestRelease({ release }) {
  const { t } = useApp();
  if (!release) return null;
  const title = release.title || release.name || release.tag_name || t('githubReleaseNotes');
  const url = release.html_url || 'https://github.com/ZeetLex/knitting-library/releases';
  return (
    <a className="home-latest-release" href={url} target="_blank" rel="noreferrer">
      <Github size={15} />
      <span>{release.prerelease ? t('releasePrerelease') : t('latestRelease')}</span>
      <strong>{title}</strong>
    </a>
  );
}

function PanelItem({ panel, item, onOpenRecipe, onOpenProject }) {
  return panel.mode === 'discover'
    ? <MiniRecipeCard recipe={item} onOpen={onOpenRecipe} />
    : <ProjectCard project={item} onOpen={onOpenProject} />;
}

function HomeProjectPanel({ panelKey, panel, loading, onOpenRecipe, onOpenProject, onNavigate, onAddRecipe, onShuffle, t }) {
  const action = panelKey === 'discover' ? onShuffle : () => onNavigate('projects');
  const actionLabel = panelKey === 'discover' ? t('homeShuffle') : t('tabProjects');

  return (
    <section className={`home-project-column home-project-column--${panel.mode}`}>
      <div className="home-column-top">
        <div>
          <h2>{panel.title}</h2>
        </div>
        {panelKey === 'discover' && (
          <button className="home-column-icon-btn" onClick={onShuffle} title={t('homeShuffle')} aria-label={t('homeShuffle')}>
            <Dice5 size={17} />
          </button>
        )}
      </div>

      <div className="home-column-list">
        {loading ? (
          Array.from({ length: 3 }).map((_, i) => <div key={i} className="home-card-skeleton skeleton" />)
        ) : panel.items.length > 0 ? (
          panel.items.slice(0, 6).map(item => (
            <PanelItem key={item.id} panel={panel} item={item} onOpenRecipe={onOpenRecipe} onOpenProject={onOpenProject} />
          ))
        ) : (
          <div className="home-empty home-empty--column">
            <FolderOpen size={28} />
            <p>{panel.empty}</p>
            <button onClick={action}>{actionLabel}</button>
          </div>
        )}
      </div>
    </section>
  );
}

export default function HomePage({ onOpenRecipe, onOpenProject, onNavigate, onAddRecipe, latestRelease, workQueueDock }) {
  const { t } = useApp();
  const [stats, setStats] = useState(null);
  const [projects, setProjects] = useState(null);
  const [randomPool, setRandomPool] = useState([]);
  const [loading, setLoading] = useState(true);
  const [local, setLocal] = useState(false);
  const { online } = useStatus();
  const [panel, setPanel] = useState('active');
  const [randomSeed, setRandomSeed] = useState(0);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [statsData, projectData, recipesData] = await Promise.all([
        online ? fetchStats().catch(() => null) : null,
        browseProjects().catch(() => null),
        online ? fetchRecipes({ per_page: 80 }).catch(() => ({ recipes: [] })) : { recipes: [] },
      ]);
      setStats(statsData);
      setProjects(projectData?.projects ?? null);
      setLocal(Boolean(projectData?.local));
      setRandomPool(recipesData.recipes || []);
    } finally {
      setLoading(false);
    }
  }, [online]);

  useEffect(() => { load(); }, [load]);

  const discoverRecipes = useMemo(() => {
    const unfinished = randomPool.filter(r => (r.project_status || 'none') !== 'completed');
    const fallback = randomPool.filter(r => (r.project_status || 'none') === 'completed');
    const source = unfinished.length >= 3 ? unfinished : [...unfinished, ...fallback];
    return [...source]
      .sort((a, b) => {
        const av = Math.sin((a.id || '').split('').reduce((sum, ch) => sum + ch.charCodeAt(0), randomSeed));
        const bv = Math.sin((b.id || '').split('').reduce((sum, ch) => sum + ch.charCodeAt(0), randomSeed + 9));
        return av - bv;
      })
      .slice(0, 10);
  }, [randomPool, randomSeed]);

  const open = (projects || []).filter(project => !isEnded(project.status));
  const finished = (projects || []).filter(project => project.status === 'completed');
  // The list is newest first, so this is the project worked on last.
  const latest = open.find(project => project.status === 'active') || open[0];
  const failed = !loading && !projects ? t('projectsLoadFailed') : '';
  const panels = {
    active: { title: t('homeActiveProjects'), items: open, empty: failed || t(local ? 'projectsNoneOffline' : 'homeNoActive'), mode: 'active' },
    finished: { title: t('homeFinishedProjects'), items: finished, empty: failed || t('homeNoFinished'), mode: 'finished' },
    discover: { title: t('homeDiscover'), items: discoverRecipes, empty: t(online ? 'homeNoDiscover' : 'needsConnection'), mode: 'discover' },
  };
  const current = panels[panel];
  // Nothing here yet: then there is one thing to do, and it is said first.
  const first = !loading && online && projects?.length === 0 && stats?.recipes === 0;
  const shuffleDiscover = () => setRandomSeed(s => s + 1);

  return (
    <div className="home-page">
      <section className="home-hero">
        <MobileLatestRelease release={latestRelease} />
        <div className="home-brand-hero">
          <AppBrand variant="home" />
        </div>
        <div className="home-botanical home-botanical--desktop" aria-hidden="true">
          <span className="home-stem home-stem--one" />
          <span className="home-stem home-stem--two" />
          <span className="home-leaf home-leaf--one" />
          <span className="home-leaf home-leaf--two" />
          <span className="home-leaf home-leaf--three" />
          <span className="home-bloom home-bloom--one" />
          <span className="home-bloom home-bloom--two" />
        </div>
      </section>

      <section className="home-stats" aria-label={t('statistics')}>
        <StatBubble icon={<BookOpen size={22} />} value={online ? stats?.recipes : '–'} label={t('statsRecipes')} />
        <StatBubble icon={<Activity size={22} />} value={projects ? open.length : '–'} label={t('statsOpen')} />
        <StatBubble icon={<Package size={22} />} value={online ? stats?.inventory_items : '–'} label={t('statsInventory')} />
        <StatBubble icon={<CheckCircle size={22} />} value={projects ? finished.length : '–'} label={t('statsFinished')} />
      </section>

      {latest && (
        <section className="home-continue">
          <ProjectCard project={latest} onOpen={onOpenProject} highlight={t('projectContinue')} />
        </section>
      )}

      <Upcoming onOpen={onOpenProject} />

      {!first && <ShoppingSummary onOpen={() => onNavigate('shopping')} />}

      {first && (
        <section className="home-first">
          <h1>{t('homeFirstTitle')}</h1>
          <p>{t('homeFirstText')}</p>
          <button type="button" className="project-button project-button--main" onClick={onAddRecipe}><Plus size={18} /> {t('addFirstRecipe')}</button>
          <button type="button" className="project-button" onClick={() => onNavigate('community')}><LibraryBig size={18} /> {t('communityBrowse')}</button>
        </section>
      )}

      {workQueueDock}

      {!first && <section className="home-projects">
        <div className="home-slider-top">
          <div>
            <p className="home-section-kicker">{t('homeToday')}</p>
            <h1>{current.title}</h1>
          </div>
          {panel === 'discover' && (
            <button className="home-shuffle" onClick={shuffleDiscover}>
              <Dice5 size={17} />
              <span>{t('homeShuffle')}</span>
            </button>
          )}
        </div>

        <div className="home-segmented" role="group" aria-label={t('homeProjectViews')}>
          {Object.keys(panels).map(key => (
            <button
              key={key}
              className={panel === key ? 'active' : ''}
              aria-pressed={panel === key}
              onClick={() => setPanel(key)}
            >
              {panels[key].title}
            </button>
          ))}
        </div>

        <div className="home-card-strip">
          {loading ? (
            Array.from({ length: 3 }).map((_, i) => <div key={i} className="home-card-skeleton skeleton" />)
          ) : current.items.length > 0 ? (
            current.items.map(item => (
              <PanelItem key={item.id} panel={current} item={item} onOpenRecipe={onOpenRecipe} onOpenProject={onOpenProject} />
            ))
          ) : (
            <div className="home-empty">
              <FolderOpen size={30} />
              <p>{current.empty}</p>
              <button onClick={panel === 'discover' ? onAddRecipe : () => onNavigate('projects')}>
                {panel === 'discover' ? t('addRecipe') : t('tabProjects')}
              </button>
            </div>
          )}
        </div>

        <div className="home-project-columns">
          {Object.entries(panels).map(([key, projectPanel]) => (
            <HomeProjectPanel
              key={key}
              panelKey={key}
              panel={projectPanel}
              loading={loading}
              onOpenRecipe={onOpenRecipe}
              onOpenProject={onOpenProject}
              onNavigate={onNavigate}
              onAddRecipe={onAddRecipe}
              onShuffle={shuffleDiscover}
              t={t}
            />
          ))}
        </div>
      </section>}
    </div>
  );
}

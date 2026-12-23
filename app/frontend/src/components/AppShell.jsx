import {browserStorage} from '../utils/preview.mjs';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  BarChart2, BookOpen, Boxes, ChevronDown, ChevronLeft, ChevronRight, ChevronUp,
  CheckCircle2, CircleHelp, FolderHeart, Github, Images, Import, LibraryBig, Menu, MessagesSquare, MoreHorizontal, PackagePlus, PauseCircle, Play, Plus, Settings, UserRound, Wrench, X,
} from 'lucide-react';
import { useApp } from '../utils/AppContext';
import WorkQueueDock from './WorkQueueDock';
import AppBrand from './AppBrand';
import { Dialog, useDialog } from './dialog.tsx';
import { isShown, usePreferences } from '../projects/preferences.ts';
import { LIBRARY_ENTRY, primarySection, STUDIO_ENTRY } from '../projects/navigationModel.ts';
import './AppShell.css';

const STASH_VIEWS = ['inventory', 'yarnDatabase', 'shopping', 'calculators'];

function AddActionMenu({ open, variant, onClose, onImportRecipe, onCommunity, onAddYarn, onAddTool }) {
  const { t } = useApp();
  const ref = useRef(null);
  useDialog(ref, { open, onClose, modal: false });

  if (!open) return null;

  const actions = [
    { key:'create', icon: <BookOpen size={18}/>, label:t('authorTitle'), sub:t('authorAbout'), onClick:()=>onImportRecipe('create') },
    { key:'import', icon: <Import size={18} />, label: t('importRecipe') || t('importWizardTitle'), sub: t('importRecipeHint') || t('workThroughFolder'), onClick: onImportRecipe },
    { key:'community', icon: <LibraryBig size={18} />, label: t('communityTitle'), sub: t('navCommunityHint'), onClick: onCommunity },
    { key:'yarn', icon: <PackagePlus size={18} />, label: t('addYarn'), sub: t('navAddYarnHint'), onClick: onAddYarn },
    { key:'tool', icon: <Wrench size={18} />, label: t('addToolToInventory'), sub: t('navAddToolHint'), onClick: onAddTool },
  ];

  return (
    <div className={`add-menu add-menu--${variant}`} ref={ref} role="dialog" aria-label={t('navAddSomething')} tabIndex={-1}>
      <div className="add-menu-header">
        <span>{t('navAddSomething')}</span>
        <button onClick={onClose} aria-label={t('cancel')}><X size={16} /></button>
      </div>
      {actions.map(action => (
        <button
          key={action.label}
          className="add-menu-item"
          data-add-action={action.key}
          onClick={() => {
            onClose();
            action.onClick();
          }}
        >
          <span className="add-menu-icon">{action.icon}</span>
          <span className="add-menu-copy">
            <span className="add-menu-label">{action.label}</span>
            <span className="add-menu-sub">{action.sub}</span>
          </span>
          <ChevronRight size={16} />
        </button>
      ))}
    </div>
  );
}

function AppMenu({ open, onClose, onNavigate, onAdd }) {
  const { t, logout, visit } = useApp();
  // Only the person's own choice of what to see. Settings, signing out and the four places are always here.
  const { preferences } = usePreferences(visit);

  if (!open) return null;

  // ST-164: the four destinations in the order the owner chose, then the utilities. None of the four can be hidden.
  const places = [
    { key: LIBRARY_ENTRY, nav: 'library', icon: <BookOpen size={18} />, label: t('navWorkshop') },
    { key: 'home', nav: 'home', icon: <MessagesSquare size={18} />, label: t('navHome') },
    { key: STUDIO_ENTRY, nav: 'studio', icon: <FolderHeart size={18} />, label: t('navStudio') },
    { key: 'account', nav: 'account', icon: <UserRound size={18} />, label: t('account') },
  ];
  const items = [
    ...[
      { key: 'stats', icon: <BarChart2 size={18} />, label: t('statistics') },
      { key: 'help', icon: <CircleHelp size={18} />, label: t('helpTooltip') },
      { key: 'settings', icon: <Settings size={18} />, label: t('settings') },
    ].filter(item => isShown(preferences, item.key)),
  ];

  return (
    <Dialog label={t('navMenu')} overlay="app-menu-overlay" className="app-menu" onClose={onClose}>
      {() => <>
        <div className="app-menu-top">
          <AppBrand />
          <button className="app-menu-close" onClick={onClose} aria-label={t('cancel')}>
            <X size={20} />
          </button>
        </div>
        <div className="app-menu-items">
          {places.map(item => (
            <button key={item.key} className="app-menu-item" data-menu-item={item.nav} onClick={() => { onClose(); onNavigate(item.key); }}>
              {item.icon}
              <span>{item.label}</span>
            </button>
          ))}
          <button className="app-menu-create" onClick={() => { onClose(); onAdd(); }}>
            <Plus size={18} /><span>{t('navAddSomething')}</span>
          </button>
          {items.map(item => (
            <button
              key={item.key}
              className="app-menu-item"
              data-menu-item={item.key}
              onClick={() => {
                onClose();
                onNavigate(item.key);
              }}
            >
              {item.icon}
              <span>{item.label}</span>
            </button>
          ))}
        </div>
        <button className="app-menu-logout" onClick={() => { onClose(); logout(); }}>{t('logout')}</button>
      </>}
    </Dialog>
  );
}

function LatestReleaseCard({ release, collapsed = false }) {
  const { t } = useApp();
  if (!release) return null;
  const title = release.title || release.name || release.tag_name || t('githubReleaseNotes');
  const url = release.html_url || 'https://github.com/ZeetLex/knitting-library/releases';

  if (collapsed) {
    return (
      <a
        className="latest-release-card latest-release-card--collapsed"
        href={url}
        target="_blank"
        rel="noreferrer"
        title={`${t('latestRelease')}: ${title}`}
      >
        <Github size={19} />
      </a>
    );
  }

  return (
    <a className="latest-release-card" href={url} target="_blank" rel="noreferrer">
      <span className="latest-release-icon"><Github size={16} /></span>
      <span className="latest-release-copy">
        <span className="latest-release-label">{release.prerelease ? t('releasePrerelease') : t('latestRelease')}</span>
        <strong>{title}</strong>
      </span>
    </a>
  );
}

function MobileNav({
  activeView,
  section,
  collapsed,
  recipeMode,
  recipeAuthoring,
  recipeProjectStatus,
  recipeHasImages,
  recipeImagesVisible,
  recipeReviewMode,
  recipeReviewSaving,
  menuOpen,
  onOpenTools,
  onToggleCollapsed,
  onNavigate,
  onInventoryClick,
  onMenuClick,
  onRecipeBack,
  onRecipeRead,
  onRecipeActions,
  onRecipeProjectAction,
  onRecipeTools,
  onRecipeImagesToggle,
  onReviewApprove,
  onReviewPause,
  onReviewCancel,
}) {
  const { t, visit } = useApp();
  const isHome = section === 'home';
  const projectStarted = recipeProjectStatus !== 'none';

  if (collapsed) {
    return (
      <button
        className="mobile-nav-peek"
        onClick={onToggleCollapsed}
        aria-label={t('navShowNavigation')}
      >
        <ChevronUp size={24} />
      </button>
    );
  }

  if (recipeMode && recipeReviewMode) {
    return (
      <nav className="mobile-nav mobile-nav--recipe mobile-nav--review" aria-label={t('reviewText') || 'Review'}>
        <button
          className="mobile-nav-collapse"
          onClick={onToggleCollapsed}
          aria-label={t('navHideNavigation')}
        >
          <ChevronDown size={18} />
        </button>
        <button
          className="mobile-nav-item-main"
          onClick={() => onNavigate('home')}
          aria-label={t('navHome')}
        >
          <MessagesSquare size={21} />
          <span>{t('navHomeShort')}</span>
        </button>
        <button
          className="mobile-nav-item-main mobile-nav-back"
          onClick={onRecipeBack}
          aria-label={t('backToPatterns')}
        >
          <ChevronLeft size={21} />
          <span>{t('navBack')}</span>
        </button>
        <button
          className="mobile-nav-review-approve"
          onClick={onReviewApprove}
          disabled={recipeReviewSaving}
          aria-label={t('acceptPage') || 'Approve page'}
        >
          <CheckCircle2 size={22} />
          <span>{t('acceptPage') || 'Approve'}</span>
        </button>
        <button
          className="mobile-nav-item-main"
          onClick={onReviewPause}
          disabled={recipeReviewSaving}
          aria-label={t('doLater') || 'Pause'}
        >
          <PauseCircle size={21} />
          <span>{t('doLater') || 'Pause'}</span>
        </button>
        <button
          className="mobile-nav-item-main mobile-nav-item-main--danger"
          onClick={onReviewCancel}
          disabled={recipeReviewSaving}
          aria-label={t('cancel') || 'Cancel'}
        >
          <X size={21} />
          <span>{t('cancel') || 'Cancel'}</span>
        </button>
      </nav>
    );
  }

  // Reading a pattern keeps the app's own navigation; the reader's own bar belongs to Edit, where those actions are.
  if (recipeMode && recipeAuthoring) {
    return (
      <nav className="mobile-nav mobile-nav--recipe" aria-label={t('projectPattern')}>
        <button
          className="mobile-nav-collapse"
          onClick={onToggleCollapsed}
          aria-label={t('navHideNavigation')}
        >
          <ChevronDown size={18} />
        </button>
        {/* ST-159: Edit is entered from reading, so the editor's first button goes back there. The pattern closes from
          * reading, to the collection it was opened from. */}
        <button
          className="mobile-nav-item-main mobile-nav-back"
          data-back-to-reading
          onClick={onRecipeRead}
          aria-label={t('patternBackToReading')}
        >
          <BookOpen size={21} />
          <span>{t('navReadShort')}</span>
        </button>
        <div className="mobile-nav-recipe-split" aria-label={t('toolbarTitle') || 'Recipe tools'}>
          <button
            className={`mobile-nav-recipe-split-btn ${projectStarted ? 'mobile-nav-recipe-split-btn--status' : ''}`}
            onClick={onRecipeProjectAction}
            aria-label={projectStarted ? (t('status') || 'Status') : t('startProject')}
          >
            {projectStarted ? <CheckCircle2 size={19} /> : <Play size={19} />}
            <span>{projectStarted ? (t('status') || 'Status') : (t('start') || t('startProject'))}</span>
          </button>
          <button
            className="mobile-nav-recipe-split-btn mobile-nav-recipe-split-btn--tools"
            onClick={onRecipeTools}
            aria-label={t('toolbarTitle') || 'Tools'}
          >
            <Wrench size={19} />
            <span>{t('navToolsShort')}</span>
          </button>
        </div>
        <button
          className={`mobile-nav-item-main ${recipeImagesVisible ? 'active' : ''}`}
          onClick={onRecipeImagesToggle}
          disabled={!recipeHasImages}
          aria-label={recipeImagesVisible ? (t('hideImages') || 'Hide images') : (t('showImages') || t('mobileTabImages') || 'Images')}
          aria-pressed={recipeImagesVisible}
        >
          <Images size={21} />
          <span>{t('mobileTabImages') || 'Images'}</span>
        </button>
        <button
          className="mobile-nav-item-main"
          onClick={onRecipeActions}
          aria-label={t('recipeActions') || 'Actions'}
        >
          <MoreHorizontal size={21} />
          <span>{t('recipeActions') || 'Actions'}</span>
        </button>
      </nav>
    );
  }

  return (
    <nav className={`mobile-nav ${isHome ? 'mobile-nav--home' : 'mobile-nav--compact'}`} aria-label={t('navPrimary')}>
      <button
        className="mobile-nav-collapse"
        onClick={onToggleCollapsed}
        aria-label={t('navHideNavigation')}
      >
        <ChevronDown size={18} />
      </button>
      {/* ST-164: My Library, Social, My Studio and the Menu, where My Account follows them in the same order. */}
      <button
        className={`mobile-nav-item-main ${section === 'library' ? 'active' : ''}`}
        data-nav="library"
        onClick={() => onNavigate(LIBRARY_ENTRY)}
        aria-label={t('navWorkshop')}
        aria-current={section === 'library' ? 'page' : undefined}
      >
        <BookOpen size={21} />
        <span>{t('navWorkshopShort')}</span>
      </button>
      <button
        className={`mobile-nav-item-main ${isHome ? 'active' : ''}`}
        data-nav="home"
        onClick={() => onNavigate('home')}
        aria-label={t('navHome')}
        aria-current={isHome ? 'page' : undefined}
      >
        <MessagesSquare size={21} />
        <span>{t('navHomeShort')}</span>
      </button>
      <button
        className={`mobile-nav-item-main ${section === 'studio' ? 'active' : ''}`}
        data-nav="studio"
        onClick={() => onNavigate(STUDIO_ENTRY)}
        aria-label={t('navStudio')}
        aria-current={section === 'studio' ? 'page' : undefined}
      >
        <FolderHeart size={21} />
        <span>{t('navStudio')}</span>
      </button>
      <button className={`mobile-nav-item-main ${['stats', 'help', 'account'].includes(section) ? 'active' : ''}`} data-nav="menu" onClick={onMenuClick} aria-label={t('navMenu')} aria-expanded={menuOpen}>
        <Menu size={21} />
        <span>{t('navMenu')}</span>
      </button>
    </nav>
  );
}

function DesktopSidebar({ activeView, section, collapsed, latestRelease, onToggleCollapsed, onNavigate, onAddClick, onInventoryClick, queue, onOpenImport, onOpenRecipe, onCancelAI, onDismissAI, onOpenTools, toolsOpen }) {
  const { t, branding, visit } = useApp();
  const { preferences } = usePreferences(visit);
  // A hidden section stays in the list while it is open, so nobody loses the way back.
  const shown = item => isShown(preferences, item.key) || activeView === item.key || (item.key === 'inventory' && STASH_VIEWS.includes(activeView));
  const primary = [
    { key: LIBRARY_ENTRY, group: 'library', icon: <BookOpen size={19} />, label: t('navWorkshop') },
    { key: 'home', group: 'home', icon: <MessagesSquare size={19} />, label: t('navHome') },
    { key: STUDIO_ENTRY, group: 'studio', icon: <FolderHeart size={19} />, label: t('navStudio') },
    { key: 'account', group: 'account', icon: <UserRound size={19} />, label: t('account') },
  ];
  const secondary = [
    { key: 'stats', icon: <BarChart2 size={18} />, label: t('statistics') },
    { key: 'help', icon: <CircleHelp size={18} />, label: t('helpTooltip') },
    { key: 'settings', icon: <Settings size={18} />, label: t('settings') },
  ].filter(shown);

  return (
    <aside className={`desktop-sidebar ${collapsed ? 'desktop-sidebar--collapsed' : ''}`}>
      <div className="desktop-sidebar-top">
        <button className="desktop-brand-button" onClick={() => onNavigate(LIBRARY_ENTRY)} title={collapsed ? branding.title : undefined}>
          <AppBrand compact={collapsed} />
        </button>
        <button
          className="desktop-sidebar-toggle"
          onClick={onToggleCollapsed}
          title={collapsed ? t('navShowNavigation') : t('navHideNavigation')}
          aria-label={collapsed ? t('navShowNavigation') : t('navHideNavigation')}
          aria-pressed={collapsed}
        >
          {collapsed ? <ChevronRight size={18} /> : <ChevronLeft size={18} />}
        </button>
      </div>
      <LatestReleaseCard release={latestRelease} collapsed={collapsed} />
      <button className="desktop-add-btn" onClick={onAddClick} title={collapsed ? t('navAddSomething') : undefined}>
        <Plus size={18} />
        <span>{t('navAddSomething')}</span>
      </button>
      <nav className="desktop-nav-group" aria-label={t('navPrimary')}>
        {primary.map(item => (
          <button
            key={item.key}
            className={`desktop-nav-item ${section === item.group ? 'active' : ''}`}
            data-nav={item.group}
            onClick={() => onNavigate(item.key)}
            title={collapsed ? item.label : undefined}
            aria-current={section === item.group ? 'page' : undefined}
          >
            {item.icon}
            <span>{item.label}</span>
          </button>
        ))}
      </nav>
      {!collapsed && (
        <WorkQueueDock
          queue={queue}
          variant="desktop"
          onOpenImport={onOpenImport}
          onOpenRecipe={onOpenRecipe}
          onCancelAI={onCancelAI}
          onDismissAI={onDismissAI}
        />
      )}
      <nav className="desktop-nav-group desktop-nav-group--secondary" aria-label={t('navMore')}>
        {secondary.map(item => (
          <button
            key={item.key}
            className={`desktop-nav-item ${activeView === item.key ? 'active' : ''}`}
            onClick={() => onNavigate(item.key)}
            title={collapsed ? item.label : undefined}
            aria-current={activeView === item.key ? 'page' : undefined}
          >
            {item.icon}
            <span>{item.label}</span>
          </button>
        ))}
      </nav>
    </aside>
  );
}

export default function AppShell({
  activeView,
  latestRelease,
  recipeMode = false,
  onNavigate,
  onAddRecipe,
  onImportFolder,
  onImportRecipe,
  onAddYarn,
  onAddTool,
  onRecipeBack,
  queue,
  onOpenImport,
  onOpenRecipe,
  onCancelAI,
  onDismissAI,
  onOpenTools,
  toolsOpen = false,
  children,
}) {
  const { t } = useApp();
  const [addOpen, setAddOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [mobileNavCollapsed, setMobileNavCollapsed] = useState(false);
  const [recipeMobileState, setRecipeMobileState] = useState({
    projectStatus: 'none',
    hasImages: false,
    imagesVisible: false,
    authoring: false,
    reviewMode: false,
    reviewSaving: false,
    toolOpen: false,
  });
  const [desktopSidebarCollapsed, setDesktopSidebarCollapsed] = useState(() => {
    try {
      return browserStorage().getItem('knitting_desktop_sidebar_collapsed') === 'true';
    } catch (_) {
      return false;
    }
  });
  const isHome = activeView === 'home';
  // ST-159: editing a pattern is work in My Studio, also while the pattern itself belongs to My Library. The reader says
  // when it edits, and says so again when it is left, closed or changed, so the mark never stays behind.
  const section = recipeMode && recipeMobileState.authoring ? 'studio' : primarySection(activeView);

  const handleContentWheel = useCallback((event) => {
    if (window.matchMedia('(max-width: 899px)').matches) return;
    if (event.defaultPrevented || event.ctrlKey) return;

    const direction = Math.sign(event.deltaY);
    let node = event.target instanceof HTMLElement ? event.target : event.target?.parentElement;
    while (node && node !== event.currentTarget) {
      const style = window.getComputedStyle(node);
      const canScrollY = /(auto|scroll)/.test(style.overflowY) && node.scrollHeight > node.clientHeight + 1;
      if (canScrollY) {
        const atTop = node.scrollTop <= 0;
        const atBottom = node.scrollTop + node.clientHeight >= node.scrollHeight - 1;
        if ((direction < 0 && !atTop) || (direction > 0 && !atBottom)) return;
      }
      node = node.parentElement;
    }

    const maxScroll = Math.max(document.documentElement.scrollHeight, document.body.scrollHeight) - window.innerHeight;
    if (maxScroll <= 0) return;
    const before = window.scrollY;
    window.scrollBy({ top: event.deltaY, left: event.deltaX, behavior: 'auto' });
    if (window.scrollY !== before) event.preventDefault();
  }, []);

  useEffect(() => {
    const openMenu = () => setMenuOpen(true);
    window.addEventListener('knitting-open-app-menu', openMenu);
    return () => window.removeEventListener('knitting-open-app-menu', openMenu);
  }, []);

  useEffect(() => {
    const updateRecipeMobileState = (event) => {
      setRecipeMobileState(state => ({ ...state, ...(event.detail || {}) }));
    };
    window.addEventListener('knitting-recipe-mobile-state', updateRecipeMobileState);
    return () => window.removeEventListener('knitting-recipe-mobile-state', updateRecipeMobileState);
  }, []);

  useEffect(() => {
    document.documentElement.classList.toggle('recipe-view-lock', recipeMode);
    document.body.classList.toggle('recipe-view-lock', recipeMode);

    return () => {
      document.documentElement.classList.remove('recipe-view-lock');
      document.body.classList.remove('recipe-view-lock');
    };
  }, [recipeMode]);

  const collapseMobileNav = () => {
    setAddOpen(false);
    setMenuOpen(false);
    setMobileNavCollapsed(true);
  };

  const toggleDesktopSidebar = () => {
    setDesktopSidebarCollapsed(collapsed => {
      const next = !collapsed;
      try { browserStorage().setItem('knitting_desktop_sidebar_collapsed', String(next)); } catch (_) {}
      return next;
    });
  };

  return (
    <div className={`app-shell ${isHome ? 'app-shell--home' : 'app-shell--compact'} ${recipeMode ? 'app-shell--recipe' : ''} ${mobileNavCollapsed ? 'app-shell--nav-collapsed' : ''} ${desktopSidebarCollapsed ? 'app-shell--desktop-sidebar-collapsed' : ''}`}>
      <button type="button" className="project-button project-button--main skip-link" onClick={() => document.getElementById('page').focus()}>{t('skipToPage')}</button>
      <DesktopSidebar
        activeView={activeView}
        section={section}
        collapsed={desktopSidebarCollapsed}
        latestRelease={latestRelease}
        onToggleCollapsed={toggleDesktopSidebar}
        onNavigate={onNavigate}
        onAddClick={() => setAddOpen(o => !o)}
        onInventoryClick={() => onNavigate('inventory')}
        queue={queue}
        onOpenImport={onOpenImport}
        onOpenRecipe={onOpenRecipe}
        onCancelAI={onCancelAI}
        onDismissAI={onDismissAI}
        onOpenTools={onOpenTools}
        toolsOpen={toolsOpen}
      />
      <main id="page" tabIndex={-1} className="app-content" onWheel={handleContentWheel}>
        {children}
      </main>
      {/* Hidden, not gone, while the tools are open: the keyboard returns to the button that opened them. */}
      <div style={{ display: toolsOpen ? 'none' : 'contents' }}><MobileNav
        activeView={activeView}
        section={section}
        collapsed={mobileNavCollapsed}
        recipeMode={recipeMode}
        recipeAuthoring={recipeMobileState.authoring}
        recipeProjectStatus={recipeMobileState.projectStatus}
        recipeHasImages={recipeMobileState.hasImages}
        recipeImagesVisible={recipeMobileState.imagesVisible}
        recipeReviewMode={recipeMobileState.reviewMode}
        recipeReviewSaving={recipeMobileState.reviewSaving}
        menuOpen={menuOpen}
        onOpenTools={onOpenTools}
        onToggleCollapsed={mobileNavCollapsed ? () => setMobileNavCollapsed(false) : collapseMobileNav}
        onNavigate={onNavigate}
        onInventoryClick={() => onNavigate('inventory')}
        onMenuClick={() => setMenuOpen(true)}
        onRecipeBack={onRecipeBack}
        onRecipeRead={() => window.dispatchEvent(new CustomEvent('knitting-recipe-read'))}
        onRecipeActions={() => window.dispatchEvent(new CustomEvent('knitting-recipe-mobile-panel', { detail: 'actions' }))}
        onRecipeProjectAction={() => window.dispatchEvent(new CustomEvent('knitting-recipe-project-action'))}
        onRecipeTools={() => window.dispatchEvent(new CustomEvent('knitting-recipe-open-tools'))}
        onRecipeImagesToggle={() => window.dispatchEvent(new CustomEvent('knitting-recipe-toggle-images'))}
        onReviewApprove={() => window.dispatchEvent(new CustomEvent('knitting-review-mobile-approve'))}
        onReviewPause={() => window.dispatchEvent(new CustomEvent('knitting-review-mobile-pause'))}
        onReviewCancel={() => window.dispatchEvent(new CustomEvent('knitting-review-mobile-cancel'))}
      /></div>
      <AddActionMenu
        open={addOpen}
        variant="responsive"
        onClose={() => setAddOpen(false)}
        onImportRecipe={onImportRecipe || onImportFolder || onAddRecipe}
        onCommunity={() => onNavigate('community')}
        onAddYarn={onAddYarn}
        onAddTool={onAddTool}
      />
      <AppMenu open={menuOpen} onClose={() => setMenuOpen(false)} onNavigate={onNavigate} onAdd={() => setAddOpen(true)} />
    </div>
  );
}

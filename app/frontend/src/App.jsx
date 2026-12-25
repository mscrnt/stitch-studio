import {browserStorage,previewMode} from './utils/preview.mjs';
import PreviewBoundary from './household/PreviewBoundary.tsx';
import React, { useState, useCallback, useEffect, useRef, useSyncExternalStore } from 'react';
import { AppProvider, useApp } from './utils/AppContext';
import LoginPage from './pages/LoginPage';
import SetupPage from './pages/SetupPage';
import HomePage from './pages/HomePage';
import Library from './pages/Library';
import RecipeViewer from './pages/RecipeViewer';
import ProjectsPage from './projects/ProjectsPage';
import ProjectWorkbench from './projects/ProjectWorkbench';
import { closeProjects, resumeWaiting, sendWaiting } from './projects/api';
import { NeedsConnection, NoticeBar, SignOutDialog, useStatus } from './offline/Offline';
import { askSignIn, useSigningIn } from './offline/Ended.tsx';
import { renewKept } from './offline/keep';
import CommunityPage from './community/CommunityPage';
import SharedPage from './sharing/SharedPage.tsx';
import FavoritesPage from './ravelry/Favorites.tsx';
import LibraryPage from './ravelry/Library.tsx';
import { LibraryPlace, StudioNav, StudioPlace } from './projects/WorkshopNav.tsx';
import PatternEditor from './projects/PatternEditor.tsx';
import { STUDIO_ENTRY, patternOrigin, placeOf, primarySection, resolveNavigation, startView } from './projects/navigationModel.ts';
import { guestTarget } from './social/GuestTimeline.tsx';
import { patternWanted } from './community/link.ts';
import { invited } from './access/invite.ts';
import { ConfirmDialog, WelcomeDialog, WelcomeNote } from './mail/EmailPanel.tsx';
import { mailed, purposeOf } from './mail/link.ts';
import YarnLibrary from './pages/YarnLibrary';
import YarnViewer from './pages/YarnViewer';
import StashPage from './stash/StashPage';
import ShoppingPage from './stash/ShoppingPage';
import ShoppingSummary from './stash/ShoppingSummary.tsx';
import CalculatorsPage from './stash/CalculatorsPage';
import SettingsPage from './pages/SettingsPage';
import StatisticsPage from './pages/StatisticsPage';
import HelpPage from './pages/HelpPage';
import YarnUploadModal from './components/YarnUploadModal';
import ImportWizard from './components/ImportWizard';
import AppShell from './components/AppShell';
import { Dialog, Questions } from './components/dialog.tsx';
import KnittingToolbar from './components/KnittingToolbar';
import WorkQueueDock from './components/WorkQueueDock';
import { getImportQueue, fetchWorkQueue, cancelAIJob, dismissAIJob, fetchNavigationProgress, saveNavigationProgress } from './utils/api';
import { status as offlineStatus } from './offline/session';
import { isShown, loginStart, usePreferences } from './projects/preferences.ts';
import { markPlacedInTab, placedInTab } from './projects/placed.ts';
import { isCurrent } from './offline/visit.ts';
import { fill } from './projects/text.ts';
import { FormDialog } from './stash/parts.tsx';
import { connectionsWanted, returned as ravelryReturned } from './ravelry/returned.ts';
import './App.css';
import './touch.css';

const APP_RESUME_PREFIX = 'knitting_app_resume_v1';

function appResumeKey(user) {
  return `${APP_RESUME_PREFIX}_${user?.id || user?.username || 'guest'}`;
}

// What works without a connection. Everything else says so instead of failing.
const OFFLINE_VIEWS = new Set(['home', 'projects', 'calculators', 'help']);

// `unsent`: the server has not heard of this place yet, so for whoever starts where they left off, its own older one does
// not count. ST-164: it no longer decides a sign-in or a new tab by itself; the start page does, and a reload in the same
// tab returns to the place (projects/placed.ts).
function saveAppResume(user, data) {
  if (!user || !data?.activeView) return null;
  const record = JSON.stringify({ ...data, library: user.library, unsent: true, updatedAt: Date.now() });
  try { browserStorage().setItem(appResumeKey(user), record); } catch (_) {}
  return record;
}

// The server has it now. Only the record it was about may change: by the time the answer
// arrives, the person may have moved on, or signed out and removed it.
function confirmAppResume(user, record) {
  try {
    if (record && browserStorage().getItem(appResumeKey(user)) === record) {
      browserStorage().setItem(appResumeKey(user), JSON.stringify({ ...JSON.parse(record), unsent: false }));
    }
  } catch (_) {}
}

function readAppResume(user) {
  if (!user) return null;
  try {
    const record = JSON.parse(browserStorage().getItem(appResumeKey(user)));
    // A place in the library before a restore leads nowhere.
    return record && (!record.library || record.library === user.library) ? record : null;
  } catch (_) {
    return null;
  }
}

function AppInner() {
  const { user, visit, loading, setupRequired, signingOut, logout, cancelLogout, finishLogout, t } = useApp();
  const { online } = useStatus();
  // Only to know which Workshop sections this person kept, for where My Workshop opens.
  const { preferences } = usePreferences(visit);
  const [needsConnection, setNeedsConnection] = useState(false);
  const signingIn                             = useSigningIn();
  const invitation = useSyncExternalStore(invited.subscribe, invited.get).code;
  const mailLink = useSyncExternalStore(mailed.subscribe, mailed.get).code;
  const ravelryOutcome = useSyncExternalStore(ravelryReturned.subscribe, ravelryReturned.get).code;
  const connectionsAsked = useSyncExternalStore(connectionsWanted.subscribe, connectionsWanted.get);
  // ST-164: My Library until the start page is known, since that is where most people start.
  const [activeView, setActiveView]           = useState('recipes');
  const [viewingRecipeId, setViewingRecipeId] = useState(null);
  const [viewingYarnId, setViewingYarnId]     = useState(null);
  const [viewingProjectId, setViewingProjectId] = useState(null);
  const [yarnUploadOpen, setYarnUploadOpen]   = useState(false);
  const [importOpen, setImportOpen]           = useState(false);
  const [importWay,setImportWay] = useState('files');
  const [patternEditorOpen, setPatternEditorOpen] = useState(false);
  const [importCount, setImportCount]         = useState(0);
  const [settingsSection, setSettingsSection] = useState('appearance');
  const [settingsPart, setSettingsPart]       = useState(null);   // a part of My Account to open, or its list
  const [settingsRevision, setSettingsRevision] = useState(0);
  const [showSettings, setShowSettings]       = useState(false);
  const [showStats, setShowStats]             = useState(false);
  const [showHelp, setShowHelp]               = useState(false);
  const [refreshKey, setRefreshKey]           = useState(0);
  const [yarnRefreshKey, setYarnRefreshKey]   = useState(0);
  const [inventoryAddRequest, setInventoryAddRequest] = useState(null);
  const [inventoryRefreshKey, setInventoryRefreshKey] = useState(0);
  const [workQueue, setWorkQueue]         = useState(null);
  const [recipeInitialView, setRecipeInitialView] = useState('original');
  // The collection the open pattern was reached from, so Back goes there. Kept on this device only.
  const [recipeOrigin, setRecipeOrigin] = useState('recipes');
  // ST-171: a pattern opened from the Pattern Editor opens to be edited; this is never kept for the next visit.
  const [recipeMode, setRecipeMode] = useState('read');
  const [globalToolsOpen, setGlobalToolsOpen] = useState(false);
  const resumeCheckedRef = useRef(false);
  const savingRef = useRef(Promise.resolve());
  const navigatedRef = useRef(false);
  const placeRef = useRef({ activeView: 'home' });

  const checkImport = useCallback(() => {
    getImportQueue().then(r => setImportCount(r.count || 0)).catch(() => {});
  }, []);

  const refreshWorkQueue = useCallback(() => {
    if (!user) return;
    fetchWorkQueue()
      .then(data => {
        setWorkQueue(data);
        setImportCount(data?.imports?.count || 0);
      })
      .catch(() => {});
  }, [user]);

  const persistAppLocation = useCallback((data) => {
    if (!user || !data?.activeView) return;
    // Only going somewhere is stopped. A page that is already open keeps its unsaved work when the connection drops.
    setNeedsConnection(!online && !OFFLINE_VIEWS.has(data.activeView));
    if (!isCurrent(visit)) return;
    navigatedRef.current = true;
    const payload = {
      activeView: data.activeView,
      recipeId: data.recipeId || '',
      initialViewMode: data.initialViewMode || 'original',
      yarnId: data.yarnId || '',
      projectId: data.projectId || '',
    };
    placeRef.current = payload;
    const record = saveAppResume(user, payload);
    // One after the other, and only the newest: two at once could arrive in the wrong order.
    // By its turn somebody else may be signed in, or another library be here. Then it is nobody's any more.
    if (online&&!previewMode) savingRef.current = savingRef.current.then(() => (placeRef.current === payload
      ? saveNavigationProgress(payload, visit).then(() => confirmAppResume(user, record)) : undefined)).catch(() => {});
  }, [user, visit, online]);

  useEffect(() => { if (online) setNeedsConnection(false); }, [online]);
  const { ended } = useStatus();
  useEffect(() => { if (!ended) askSignIn(false); }, [ended]);

  // Only poll import queue once user is confirmed logged in.
  useEffect(() => { if (user && online) { checkImport(); refreshWorkQueue(); } }, [user, online, checkImport, refreshWorkQueue]);

  useEffect(() => {
    if (!user) {
      setWorkQueue(null);
      return undefined;
    }
    if (!online) return undefined;
    const timer = setInterval(refreshWorkQueue, 3000);
    return () => clearInterval(timer);
  }, [user, online, refreshWorkQueue]);

  // Work that an earlier visit could not deliver belongs to this user only.
  const userId = user?.id;
  useEffect(() => {
    if (!userId) return undefined;
    resumeWaiting(userId);
    const look = () => { if (document.visibilityState === 'visible') sendWaiting(); };
    window.addEventListener('online', sendWaiting);
    document.addEventListener('visibilitychange', look);
    return () => {
      window.removeEventListener('online', sendWaiting);
      document.removeEventListener('visibilitychange', look);
      closeProjects();
    };
  }, [userId]);

  // Pages show another library after a restore (the key of AppShell), and so do the copies on this device.
  const library = user?.library;
  useEffect(() => { if (userId && online) renewKept(userId); }, [userId, library, online]);

  const handleNavigate = (view) => {
    setActiveView(view);
    setViewingProjectId(null);
    setViewingRecipeId(null);
    setViewingYarnId(null);
    setRecipeInitialView('original');
    setShowStats(false);
    setShowSettings(false);
    setShowHelp(false);
    persistAppLocation({ activeView: view });
  };

  const navigateApp = (request) => {
    // Only the My Library and My Studio buttons ask for a section rather than a place. A saved start page is never resolved here, so
    // somebody who chose Projects as their start page still lands on Projects.
    const view = resolveNavigation(request, preferences.hidden, { online });
    if (view === 'settings' || view === 'account') {
      setSettingsRevision(value=>value+1);
      setSettingsSection(view === 'account' ? 'account' : 'appearance');
      setSettingsPart(null);
      setShowSettings(true);
      setShowStats(false);
      setShowHelp(false);
      setViewingRecipeId(null);
      setViewingYarnId(null);
      persistAppLocation({ activeView: 'settings' });
      return;
    }
    if (view === 'stats') {
      setShowStats(true);
      setShowSettings(false);
      setShowHelp(false);
      setViewingRecipeId(null);
      setViewingYarnId(null);
      persistAppLocation({ activeView: 'stats' });
      return;
    }
    if (view === 'help') {
      setShowHelp(true);
      setShowSettings(false);
      setShowStats(false);
      setViewingRecipeId(null);
      setViewingYarnId(null);
      persistAppLocation({ activeView: 'help' });
      return;
    }
    handleNavigate(view);
  };

  const openRecipe = (id, initialView = 'original', from = 'recipes', mode = 'read') => {
    setActiveView('recipes');
    setRecipeMode(mode === 'edit' ? 'edit' : 'read');
    setGlobalToolsOpen(false);
    setShowSettings(false);
    setShowStats(false);
    setShowHelp(false);
    setRecipeInitialView(initialView);
    setRecipeOrigin(patternOrigin(from));
    setViewingRecipeId(id);
    persistAppLocation({ activeView: 'recipes', recipeId: id, initialViewMode: initialView });
  };

  // Closing a pattern returns to the collection it was opened from: one's own patterns, Shared with me or Community.
  const closeRecipe = () => {
    setViewingRecipeId(null);
    setActiveView(recipeOrigin);
    persistAppLocation({ activeView: recipeOrigin });
  };

  const openProject = (id) => {
    setActiveView('projects');
    setGlobalToolsOpen(false);
    setShowSettings(false);
    setShowStats(false);
    setShowHelp(false);
    setViewingRecipeId(null);
    setViewingProjectId(id);
    persistAppLocation({ activeView: 'projects', projectId: id });
  };

  const openYarn = (id) => {
    setActiveView('yarnDatabase');
    setViewingYarnId(id);
    persistAppLocation({ activeView: 'yarnDatabase', yarnId: id });
  };

  const handleImportRecipe = (way) => {
    setImportWay(way==='create'?'create':'files');
    // ST-159: writing a pattern from scratch is work of My Studio, so its form opens there, over the section one is in
    // or over the one My Studio opens. Importing one still fills My Library.
    if (way === 'create') {
      if (primarySection(activeView) !== 'studio' || showSettings || showStats || showHelp) handleNavigate(resolveNavigation(STUDIO_ENTRY, preferences.hidden, { online }));
      setImportOpen(online);
      return;
    }
    setActiveView('recipes');
    setViewingRecipeId(null);
    setRecipeInitialView('original');
    setImportOpen(online);
    persistAppLocation({ activeView: 'recipes' });
  };

  const handleImportFolder = () => {
    handleImportRecipe();
  };

  const handleAddYarn = () => {
    setActiveView('inventory');
    setViewingYarnId(null);
    setYarnUploadOpen(online);
    persistAppLocation({ activeView: 'inventory' });
  };

  const handleAddTool = () => {
    setActiveView('inventory');
    setViewingRecipeId(null);
    setViewingYarnId(null);
    setShowSettings(false);
    setShowStats(false);
    setShowHelp(false);
    if (online) setInventoryAddRequest({ type: 'tool', nonce: Date.now() });
    persistAppLocation({ activeView: 'inventory' });
  };

  // Back from Ravelry (ST-152): My Account opens on Connections, which says how it went and clears the word.
  const openConnections = () => {
    setSettingsRevision(value=>value+1);
    setSettingsSection('account');
    setSettingsPart('connections');
    setShowSettings(true);
    setShowStats(false);
    setShowHelp(false);
    setViewingRecipeId(null);
    setViewingYarnId(null);
    persistAppLocation({ activeView: 'settings' });
  };
  useEffect(() => { if (user && ravelryOutcome) openConnections(); }, [user, ravelryOutcome]);
  // Connect again on a page (ST-153 R2): used up at once, and followed only for the sign-in that asked.
  useEffect(() => {
    if (!connectionsAsked.at) return;
    connectionsWanted.set({ at: 0, visit: null });
    if (user && connectionsAsked.visit === visit) openConnections();
  }, [connectionsAsked]);

  // A link to a post or a person opens it on the timeline, also for somebody who is signed in.
  useEffect(() => { if (user && guestTarget(window.location.hash)) navigateApp('timeline'); }, [user]);
  // ST-181: so does a link to a Community pattern, on the Community page (CommunityPage opens it).
  useEffect(() => { if (user && patternWanted(window.location.hash)) navigateApp('community'); }, [user]);

  useEffect(() => {
    if (!user || resumeCheckedRef.current) return;
    resumeCheckedRef.current = true;
    let cancelled = false;
    const applySaved = (saved) => {
      if (!cancelled) markPlacedInTab(user.id);
      // Whoever already went somewhere stays there when the saved place arrives late.
      if (!saved?.activeView || cancelled || navigatedRef.current) return;
      placeRef.current = saved;
      setShowSettings(saved.activeView === 'settings');
      setShowStats(saved.activeView === 'stats');
      setShowHelp(saved.activeView === 'help');
      if (saved.activeView === 'settings' || saved.activeView === 'stats' || saved.activeView === 'help') {
        setViewingRecipeId(null);
        setViewingYarnId(null);
        return;
      }
      const view = placeOf(saved.activeView);   // Home's former Shared opens in My Library now
      setActiveView(view);
      setNeedsConnection(!offlineStatus.get().online && !OFFLINE_VIEWS.has(view));
      setViewingRecipeId(saved.activeView === 'recipes' && saved.recipeId ? saved.recipeId : null);
      setViewingYarnId(saved.activeView === 'yarnDatabase' && saved.yarnId ? saved.yarnId : null);
      setViewingProjectId(saved.activeView === 'projects' && saved.projectId ? saved.projectId : null);
      setRecipeInitialView(saved.initialViewMode || 'original');
    };
    const here = readAppResume(user);
    // A reload in a tab that already placed this person goes back to where they were; signing in opens the start page.
    if (here?.activeView && placedInTab(user.id)) applySaved(here);
    else Promise.all([fetchNavigationProgress().catch(() => null), loginStart(visit)])
      // Where one left off only for whoever chose that; everybody else opens their start page, My Library unless chosen.
      .then(([saved, { start, hidden }]) => applySaved(start === 'resume' ? (here?.unsent || !saved?.exists ? here : saved) : { activeView: startView(start, hidden) }))
      .catch(() => applySaved({ activeView: startView('library') }));
    return () => { cancelled = true; };
  }, [user]);

  // Mounted as the second child of every `.app` branch (with a stable key) so the
  // settings/stats/help early returns reconcile it to the same instance instead of
  // remounting — the panel must survive navigation with its state intact.
  const globalToolsPanel = (
    <KnittingToolbar
      key="global-tools"
      scope="global"
      t={t}
      open={globalToolsOpen}
      onClose={() => setGlobalToolsOpen(false)}
    />
  );

  if (loading) return (
    <div style={{ display:'flex', alignItems:'center', justifyContent:'center', height:'100vh', background:'var(--bg-primary)' }}>
      <div style={{ width:36, height:36, border:'3px solid var(--border)', borderTopColor:'var(--terracotta)', borderRadius:'50%', animation:'spin 0.8s linear infinite' }} />
    </div>
  );

  if (setupRequired) return <SetupPage />;
  if (!user) return <LoginPage />;

  // ST-165: where one is in My Library, for the heading that chooses between its collections (WorkshopNav LibraryHeading).
  const libraryPlace = primarySection(activeView) === 'library' && !viewingRecipeId ? { view: activeView, onNavigate: navigateApp } : null;
  // ST-171: the pages of My Studio choose their section, or the Pattern Editor, in their own heading (WorkshopNav StudioHeading).
  const studioPlace = primarySection(activeView) === 'studio' && !viewingProjectId && !viewingYarnId
    ? { view: activeView, onNavigate: navigateApp, onPatternEditor: () => setPatternEditorOpen(true) } : null;
  const shellProps = {
    onNavigate: navigateApp,
    onAddRecipe: handleImportRecipe,
    onImportFolder: handleImportFolder,
    onImportRecipe: handleImportRecipe,
    onAddYarn: handleAddYarn,
    onAddTool: handleAddTool,
    queue: workQueue,
    onOpenImport: () => setImportOpen(true),
    onOpenRecipe: (id, initialView = 'text') => openRecipe(id, initialView),
    onCancelAI: async (id) => { await cancelAIJob(id).catch(() => {}); refreshWorkQueue(); },
    onDismissAI: async (id) => { await dismissAIJob(id).catch(() => {}); refreshWorkQueue(); },
    // The general counter lives on the server.
    onOpenTools: () => (online ? setGlobalToolsOpen(true) : setNeedsConnection(true)),
    toolsOpen: globalToolsOpen,
  };
  const inPattern = activeView === 'recipes' && Boolean(viewingRecipeId);
  const notices = <NoticeBar onReload={() => saveAppResume(user, placeRef.current)} connectionOnly={inPattern && !needsConnection && !showSettings && !showStats && !showHelp} />;
  const dialogs = (
    <>
      {signingOut && <SignOutDialog onDone={finishLogout} onCancel={cancelLogout} />}
      {signingIn && (
        <Dialog label={t('signIn')} overlay="sign-in-again" className="sign-in-again-box" onClose={() => askSignIn(false)}>
          {close => <><button type="button" className="project-button" onClick={close}>{t('cancel')}</button><LoginPage overlay /></>}
        </Dialog>
      )}
      {/* It makes a new account, so it is nothing for whoever is signed in. Their own sign-out decides about unsent work. */}
      {invitation && !signingOut && !signingIn && (
        <FormDialog title={t('inviteOpened')} action={t('inviteSignOut')} t={t} local onSubmit={logout} onClose={() => invited.set({ code: '' })}>
          <p>{fill(t('inviteOpenedText'), { name: user.username })}</p>
        </FormDialog>
      )}
      {!signingOut && !signingIn && <WelcomeNote />}
      {mailLink && !invitation && !signingOut && !signingIn && (purposeOf(mailLink) === 'address' ? <ConfirmDialog key={`${user.id} ${mailLink}`} link={mailLink} />
        : purposeOf(mailLink) === 'welcome' ? <WelcomeDialog key={`${user.id} ${mailLink}`} link={mailLink} /> : (
        <FormDialog title={t('linkOpened')} action={t('inviteSignOut')} t={t} local onSubmit={logout} onClose={() => mailed.set({ code: '' })}>
          <p>{fill(t(purposeOf(mailLink) === 'reset' ? 'linkOpenedReset' : 'linkOpenedJoin'), { name: user.username })}</p>
        </FormDialog>
      ))}
    </>
  );

  if (needsConnection) return (
    <div className="app">
      <AppShell key={user.library} activeView={showSettings ? 'settings' : showStats ? 'stats' : activeView} {...shellProps}>
        {notices}
        <NeedsConnection onProjects={() => navigateApp('projects')} canSignOut={showSettings} />
      </AppShell>
      {globalToolsPanel}
      {dialogs}
    </div>
  );

  if (showSettings) return (
    <div className="app">
      <AppShell key={user.library} activeView="settings" {...shellProps}>
        {notices}
        <SettingsPage initialSection={settingsSection} initialPart={settingsPart} refreshKey={settingsRevision} onBack={() => setShowSettings(false)} />
      </AppShell>
      {globalToolsPanel}
      {dialogs}
    </div>
  );

  if (showStats) return (
    <div className="app">
      <AppShell key={user.library} activeView="stats" {...shellProps}>
        {notices}
        <StatisticsPage />
      </AppShell>
      {globalToolsPanel}
      {dialogs}
    </div>
  );

  if (showHelp) return (
    <div className="app">
      <AppShell key={user.library} activeView="help" {...shellProps}>
        {notices}
        <HelpPage onBack={() => setShowHelp(false)} />
      </AppShell>
      {globalToolsPanel}
      {dialogs}
    </div>
  );

  return (
    <div className="app">
      <AppShell
        key={user.library}
        activeView={activeView}
        recipeMode={inPattern}
        onRecipeBack={closeRecipe}
        {...shellProps}
      >
        {notices}
        {/* ST-165: the pages of My Library choose between their three collections in their own heading. */}
        <LibraryPlace.Provider value={libraryPlace}>
        <StudioPlace.Provider value={studioPlace}>
        {studioPlace && <StudioNav onOpenProject={openProject} />}

        {['home', 'timeline'].includes(activeView) && (
          <HomePage
            view={activeView}
            onOpenRecipe={openRecipe}
            onOpenProject={openProject}
            onNavigate={navigateApp}
            workQueueDock={(
              <WorkQueueDock
                queue={workQueue}
                variant="mobile"
                onOpenImport={() => setImportOpen(true)}
                onOpenRecipe={(id, initialView = 'text') => openRecipe(id, initialView)}
                onCancelAI={async (id) => { await cancelAIJob(id).catch(() => {}); refreshWorkQueue(); }}
                onDismissAI={async (id) => { await dismissAIJob(id).catch(() => {}); refreshWorkQueue(); }}
              />
            )}
          />
        )}

        {/* ── Projects ── */}
        {activeView === 'projects' && (
          viewingProjectId ? (
            <ProjectWorkbench
              key={viewingProjectId}
              projectId={viewingProjectId}
              onBack={() => handleNavigate('projects')}
              onOpenPattern={(id) => openRecipe(id)}
            />
          ) : (
            <ProjectsPage onOpen={openProject} onShopping={() => navigateApp('shopping')} />
          )
        )}

        {/* ── Recipes ── */}
        {activeView === 'recipes' && (
          viewingRecipeId ? (
            <RecipeViewer
              recipeId={viewingRecipeId}
              initialViewMode={recipeInitialView}
              initialMode={recipeMode}
              onBack={closeRecipe}
              onDeleted={() => { setRefreshKey(k => k + 1); closeRecipe(); }}
              onTextJobQueued={refreshWorkQueue}
              onOpenProject={openProject}
              onOpenRecipe={id => openRecipe(id, 'original')}
              toolOpen={globalToolsOpen}
              onOpenTools={() => setGlobalToolsOpen(true)}
              onCloseTools={() => setGlobalToolsOpen(false)}
            />
          ) : (
            <Library
              refreshKey={refreshKey}
              onRecipeClick={(id) => openRecipe(id, 'original')}
              onUploadClick={handleImportRecipe}
              onCommunity={() => navigateApp('community')}
            />
          )
        )}

        {activeView === 'community' && <CommunityPage onOpenRecipe={id => openRecipe(id, 'original', 'community')} />}
        {activeView === 'sharedPatterns' && <SharedPage library onOpenRecipe={id => openRecipe(id, 'original', 'sharedPatterns')} />}
        {activeView === 'ravelryFavorites' && <FavoritesPage />}
        {/* ST-169: one's own Ravelry library PDFs; an import waits in the same review as any other. */}
        {activeView === 'ravelryLibrary' && <LibraryPage onReview={() => { setImportWay('files'); setImportOpen(true); }}
          onOpenRecipe={id => openRecipe(id, 'original', 'ravelryLibrary')} />}

        {/* ── Inventory ── */}
        {/* ST-164: the shopping summary lives on Projects; for whoever hid Projects, Stash carries it instead. */}
        {activeView === 'inventory' && !isShown(preferences, 'projects') &&
          <div className="studio-shopping"><ShoppingSummary onOpen={() => navigateApp('shopping')} /></div>}
        {activeView === 'inventory' && (
          <StashPage
            onRequestAddYarn={handleAddYarn}
            addRequest={inventoryAddRequest}
            refreshKey={inventoryRefreshKey}
            onYarnClick={openYarn}
            onNavigate={navigateApp}
          />
        )}
        {activeView === 'shopping' && <ShoppingPage onNavigate={navigateApp} />}
        {activeView === 'calculators' && <CalculatorsPage onNavigate={navigateApp} onOpenTools={()=>setGlobalToolsOpen(true)} />}

        {/* ── Yarn/thread detail, opened from the merged Inventory ── */}
        {activeView === 'yarnDatabase' && (
          viewingYarnId ? (
            <YarnViewer
              yarnId={viewingYarnId}
              onBack={() => { setActiveView('inventory'); setViewingYarnId(null); persistAppLocation({ activeView: 'inventory' }); }}
              onDeleted={() => {
                setActiveView('inventory');
                setViewingYarnId(null);
                setYarnRefreshKey(k => k + 1);
                setInventoryRefreshKey(k => k + 1);
                persistAppLocation({ activeView: 'inventory' });
              }}
            />
          ) : (
            <YarnLibrary
              key={yarnRefreshKey}
              onYarnClick={openYarn}
            />
          )
        )}

        </StudioPlace.Provider>
        </LibraryPlace.Provider>
      </AppShell>
      {globalToolsPanel}
      {dialogs}

      {yarnUploadOpen && (
        <YarnUploadModal
          key={user.library}
          allowStockQuantity
          onClose={() => setYarnUploadOpen(false)}
          onSuccess={() => {
            setYarnUploadOpen(false);
            setYarnRefreshKey(k => k + 1);
            setInventoryRefreshKey(k => k + 1);
            setActiveView('inventory');
          }}
        />
      )}
      {patternEditorOpen && (
        <PatternEditor
          onClose={() => setPatternEditorOpen(false)}
          onWrite={() => handleImportRecipe('create')}
          onImport={() => handleImportRecipe()}
          onEdit={id => openRecipe(id, 'original', 'recipes', 'edit')}
        />
      )}
      {importOpen && (
        <ImportWizard
          initialWay={importWay}
          key={user.library}
          onClose={() => { setImportOpen(false); checkImport(); refreshWorkQueue(); }}
          onRecipeAdded={() => { setRefreshKey(k => k + 1); checkImport(); refreshWorkQueue(); }}
          onOpenRecipe={id => { setImportOpen(false); checkImport(); refreshWorkQueue(); openRecipe(id); }}
        />
      )}

    </div>
  );
}

// Whatever one person had open ends with them, also when the next one takes over without a sign-in page in between.
function Person() {
  return <AppInner key={useApp().visit.person} />;
}

export default function App() {
  return <AppProvider><PreviewBoundary><Person /><Questions /></PreviewBoundary></AppProvider>;
}

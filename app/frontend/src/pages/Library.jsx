import {browserStorage,tabStorage} from '../utils/preview.mjs';
import React, { useState, useEffect, useCallback, useRef } from 'react';
import { createPortal } from 'react-dom';
import {
  SlidersHorizontal, X, Grid2X2, LayoutGrid, Square, List,
  Trash2, CheckSquare, Square as SquareIcon, Settings2,
  Tag, ArrowUpDown, ChevronDown, Plus, Heart,
} from 'lucide-react';
import RecipeCard from '../components/RecipeCard';
import CollectionToolbar from '../components/CollectionToolbar';
import TaxonomyField, { TaxonomyManagerModal } from '../components/TaxonomyManager';

import { useApp } from '../utils/AppContext';
import { fetchRecipes, fetchCategories, fetchTags } from '../utils/api';
import { useDialog, useQuestions } from '../components/dialog.tsx';
import { isCurrent } from '../offline/visit.ts';
import { STATUSES } from '../projects/types.ts';
import { deletePattern, explain, labelPatterns, projectUse } from '../library/api.ts';
import { fill } from '../projects/text.ts';
import FolderTools from '../library/FolderTools.tsx';
import BulkPatternShare from '../library/BulkPatternShare.tsx';
import BulkCommunityDialog from '../publishing/BulkCommunityDialog.tsx';
import { IncludeRavelry, RavelryAlongside, useRavelryOn } from '../ravelry/RavelryAlongside.tsx';
import { SharedAlongside } from '../sharing/SharedAlongside.tsx';
import { LibraryHeading } from '../projects/WorkshopNav.tsx';
import './Library.css';

const LIBRARY_RETURN_PREFIX = 'library_return_state_v1';

function libraryReturnKey(user) {
  return `${LIBRARY_RETURN_PREFIX}_${user?.id || user?.username || 'guest'}`;
}

function readLibraryReturnState(user) {
  try {
    const raw = tabStorage().getItem(libraryReturnKey(user));
    if (!raw) return null;
    const saved = JSON.parse(raw);
    return {
      search: typeof saved.search === 'string' ? saved.search : '',
      folder: typeof saved.folder==='string'?saved.folder:'',
      category: typeof saved.category === 'string' ? saved.category : '',
      activeTags: Array.isArray(saved.activeTags)
        ? saved.activeTags.filter(tag => typeof tag === 'string')
        : [],
      statusFilter: STATUSES.includes(saved.statusFilter) ? saved.statusFilter : '',
      favorites: Boolean(saved.favorites),
      filtersOpen: Boolean(saved.filtersOpen),
      currentPage: Math.max(1, Number.parseInt(saved.currentPage, 10) || 1),
      scrollY: Math.max(0, Number(saved.scrollY) || 0),
    };
  } catch (_) {
    return null;
  }
}

export default function Library({ refreshKey, onRecipeClick, onUploadClick, onCommunity }) {
  const { t, user, visit } = useApp();
  const { ask, tell } = useQuestions();
  const [returnState] = useState(() => readLibraryReturnState(user));
  const pendingReturnState = useRef(returnState);

  const GRID_SIZES = {
    small:  { label: t('gridSmall'),  icon: <Grid2X2 size={16} />,    cols: 'grid-small'  },
    medium: { label: t('gridMedium'), icon: <LayoutGrid size={16} />, cols: 'grid-medium' },
    large:  { label: t('gridLarge'),  icon: <Square size={16} />,     cols: 'grid-large'  },
    list:   { label: t('gridList') || 'List', icon: <List size={16} />, cols: 'grid-list' },
  };

  // ── Data ──────────────────────────────────────────────────────────────────
  const [recipes, setRecipes]         = useState([]);
  const [loading, setLoading]         = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError]             = useState(null);
  const [currentPage, setCurrentPage] = useState(1);
  const [totalPages, setTotalPages]   = useState(1);
  const [totalCount, setTotalCount]   = useState(0);

  // ── Filters ───────────────────────────────────────────────────────────────
  const [search, setSearch]           = useState(() => returnState?.search || '');
  // ST-158: one search, with Ravelry's patterns only when this is ticked; off again on every new look at the page.
  const ravelryOn = useRavelryOn();
  const [withRavelry, setWithRavelry] = useState(false);
  const [folder,setFolder]=useState(()=>returnState?.folder||'');
  const [folderRefresh,setFolderRefresh]=useState(0),[shareMode,setShareMode]=useState(null);
  const [sharedCount,setSharedCount]=useState(0);   // ST-187: patterns shared with this person, shown below their own
  const [category, setCategory]       = useState(() => returnState?.category || '');
  const [activeTags, setActiveTags]   = useState(() => returnState?.activeTags || []);
  const [statusFilter, setStatusFilter] = useState(() => returnState?.statusFilter || '');
  const [favorites, setFavorites]     = useState(() => returnState?.favorites || false);
  const [categories, setCategories]   = useState([]);
  const [allTags, setAllTags]         = useState([]);
  const sortStorageKey = `library_recipe_sort_${user?.id || user?.username || 'guest'}`;
  const SORT_OPTIONS = [
    { key: 'default', label: t('sortDefault') },
    { key: 'title_asc', label: t('sortTitleAsc') },
    { key: 'title_desc', label: t('sortTitleDesc') },
    { key: 'created_desc', label: t('sortNewest') },
    { key: 'created_asc', label: t('sortOldest') },
    { key: 'last_completed_desc', label: t('sortLastCompleted') },
    { key: 'rating_desc', label: t('sortRating') },
  ];
  const [sortBy, setSortBy] = useState(() => {
    try {
      const saved = browserStorage().getItem(sortStorageKey);
      return SORT_OPTIONS.some(option => option.key === saved) ? saved : 'default';
    } catch (_) {
      return 'default';
    }
  });
  const [sortOpen, setSortOpen] = useState(false);
  const sortButtonRef = useRef(null);
  const sortMenuRef = useRef(null);
  const [sortMenuPosition, setSortMenuPosition] = useState({ top: 0, left: 0, width: 190 });
  const activeSortOption = SORT_OPTIONS.find(option => option.key === sortBy) || SORT_OPTIONS[0];

  // ── UI state ──────────────────────────────────────────────────────────────
  const viewStorageKey = `library_grid_size_${user?.id || user?.username || 'guest'}`;
  const [gridSize, setGridSize]       = useState(() => {
    try {
      const saved = browserStorage().getItem(viewStorageKey);
      return saved && GRID_SIZES[saved] ? saved : 'medium';
    } catch (_) {
      return 'medium';
    }
  });
  const [filtersOpen, setFiltersOpen] = useState(() => returnState?.filtersOpen || false);

  useEffect(() => {
    try {
      const saved = browserStorage().getItem(viewStorageKey);
      if (saved && GRID_SIZES[saved]) setGridSize(saved);
    } catch (_) {}
  }, [viewStorageKey]);

  useEffect(() => {
    try {
      const saved = browserStorage().getItem(sortStorageKey);
      setSortBy(SORT_OPTIONS.some(option => option.key === saved) ? saved : 'default');
    } catch (_) {}
  }, [sortStorageKey]);

  useDialog(sortMenuRef, { open: sortOpen, onClose: () => setSortOpen(false), modal: false });

  const updateSortMenuPosition = useCallback(() => {
    const button = sortButtonRef.current;
    if (!button) return;
    const rect = button.getBoundingClientRect();
    const width = Math.max(190, rect.width);
    const left = Math.min(Math.max(12, rect.left), window.innerWidth - width - 12);
    setSortMenuPosition({
      top: rect.bottom + 8,
      left,
      width,
    });
  }, []);

  useEffect(() => {
    if (!sortOpen) return undefined;
    updateSortMenuPosition();
    window.addEventListener('resize', updateSortMenuPosition);
    window.addEventListener('scroll', updateSortMenuPosition, true);
    return () => {
      window.removeEventListener('resize', updateSortMenuPosition);
      window.removeEventListener('scroll', updateSortMenuPosition, true);
    };
  }, [sortOpen, updateSortMenuPosition]);

  const handleGridSizeChange = (nextSize) => {
    setGridSize(nextSize);
    try { browserStorage().setItem(viewStorageKey, nextSize); } catch (_) {}
  };

  const handleSortChange = (nextSort) => {
    setSortBy(nextSort);
    setSortOpen(false);
    try { browserStorage().setItem(sortStorageKey, nextSort); } catch (_) {}
  };

  const [taxonomyModal, setTaxonomyModal] = useState(null);

  const refreshTaxonomy = useCallback(async () => {
    try {
      const nextCategories = await fetchCategories();
      setCategories(nextCategories);
      setCategory(prev => (prev && !nextCategories.includes(prev) ? '' : prev));
    } catch (e) { console.error(e); }
    try {
      const nextTags = await fetchTags();
      setAllTags(nextTags);
      // The same list if nothing is gone: another one would load the patterns again and clear the selection.
      setActiveTags(prev => (prev.every(tag => nextTags.includes(tag)) ? prev : prev.filter(tag => nextTags.includes(tag))));
    } catch (e) { console.error(e); }
  }, []);

  // ── Scroll restoration ────────────────────────────────────────────────────
  // Save the complete list context when a recipe card is opened. Library is
  // unmounted while the viewer is shown, so component state alone cannot retain
  // filters or the number of result pages that had been loaded.
  const handleRecipeClick = useCallback((id) => {
    try {
      tabStorage().setItem(libraryReturnKey(user), JSON.stringify({
        search,
        folder,
        category,
        activeTags,
        statusFilter,
        favorites,
        filtersOpen,
        currentPage,
        scrollY: window.scrollY,
      }));
    } catch (_) {}
    onRecipeClick(id);
  }, [
    user,
    search,
    folder,
    category,
    activeTags,
    statusFilter,
    favorites,
    filtersOpen,
    currentPage,
    onRecipeClick,
  ]);

  // Restore scroll after the same filtered result pages have loaded and painted.
  useEffect(() => {
    if (loading || !pendingReturnState.current) return;
    const saved = pendingReturnState.current;
    pendingReturnState.current = null;
    try { tabStorage().removeItem(libraryReturnKey(user)); } catch (_) {}
    // Wait one animation frame so the rebuilt grid is fully painted.
    requestAnimationFrame(() => window.scrollTo(0, saved.scrollY));
  }, [loading]); // intentionally omits recipes.length · only run after load completes

  // ── Selection state ───────────────────────────────────────────────────────
  // selectedIds is a Set of recipe IDs the user has ticked
  const [selectedIds, setSelectedIds]               = useState(new Set());
  const [selectionModeActive, setSelectionModeActive] = useState(false); // kept open while an error about it is shown
  const [deleting, setDeleting]                     = useState(false);

  // ── Bulk tag/category state ───────────────────────────────────────────────
  const [bulkModal, setBulkModal]     = useState(false);
  const [bulkTags, setBulkTags]       = useState([]);
  const [bulkCats, setBulkCats]       = useState([]);
  const [bulkApplying, setBulkApplying] = useState(false);
  const [bulkDone, setBulkDone]       = useState(false);
  const [bulkError, setBulkError]     = useState('');

  // Derived: cards are selectable while one is checked, or while the bar still says what went wrong with them
  const selectionMode = selectionModeActive || selectedIds.size > 0;

  // ── Load categories & tags ────────────────────────────────────────────────
  useEffect(() => {
    fetchCategories().then(setCategories).catch(console.error);
  }, [refreshKey]);

  useEffect(() => {
    fetchTags().then(setAllTags).catch(console.error);
  }, [refreshKey]);

  // ── Load recipes (debounced) ──────────────────────────────────────────────
  const latestLoad = useRef(0);
  const loadRecipes = useCallback(async () => {
    const load = ++latestLoad.current;   // the answer to an older search may come later
    setLoading(true);
    setError(null);
    // Reset to page 1 and clear selection whenever filters change
    setCurrentPage(1);
    setSelectedIds(new Set());
    try {
      const requestedPages = pendingReturnState.current?.currentPage || 1;
      const pageResults = await Promise.all(
        Array.from({ length: requestedPages }, (_, index) => (
          fetchRecipes({
            search,
            folder,
            category,
            tags: activeTags,
            status: statusFilter,
            favorites,
            sort: sortBy,
            page: index + 1,
          })
        ))
      );
      if (load !== latestLoad.current) return;
      const firstPage = pageResults[0];
      setRecipes(pageResults.flatMap(result => result.recipes));
      setCurrentPage(Math.min(requestedPages, firstPage.pages));
      setTotalPages(firstPage.pages);
      setTotalCount(firstPage.total);
    } catch (e) {
      if (load === latestLoad.current) setError(t('projectActionFailed'));
    } finally {
      if (load === latestLoad.current) setLoading(false);
    }
  }, [search, category, activeTags, statusFilter, favorites, sortBy, refreshKey, folder,folderRefresh]);

  useEffect(() => {
    const timer = setTimeout(loadRecipes, 300);
    return () => clearTimeout(timer);
  }, [loadRecipes]);

  // ── Load more (next page, appended to existing results) ──────────────────
  const loadMore = useCallback(async () => {
    const nextPage = currentPage + 1;
    const load = latestLoad.current;
    setLoadingMore(true);
    try {
      const data = await fetchRecipes({ search, folder, category, tags: activeTags, status: statusFilter, favorites, sort: sortBy, page: nextPage });
      if (load !== latestLoad.current) return;
      setRecipes(prev => [...prev, ...data.recipes]);
      setCurrentPage(nextPage);
      setTotalPages(data.pages);
      setTotalCount(data.total);
    } catch (e) {
      // Non-critical — leave existing recipes displayed
    } finally {
      setLoadingMore(false);
    }
  }, [search, folder, category, activeTags, statusFilter, favorites, sortBy, currentPage]);

  // ── Filter helpers ────────────────────────────────────────────────────────
  const toggleTag = (tag) => {
    setActiveTags(prev => prev.includes(tag) ? prev.filter(t => t !== tag) : [...prev, tag]);
  };

  const clearFilters = () => { setSearch(''); setCategory(''); setActiveTags([]); setStatusFilter(''); setFavorites(false); };
  const hasActiveFilters = search || category || activeTags.length > 0 || statusFilter || favorites;
  // ST-190: none of one's own to show, but patterns shared with one: the shared ones come straight under the folders.
  const onlyShared = !loading && !error && recipes.length === 0 && sharedCount > 0;

  const recipeCountLabel = () => {
    if (totalCount === 0) return t('recipeCount_zero');
    if (totalCount === 1) return t('recipeCount_one');
    return `${totalCount} ${t('recipeCount_other')}`;
  };

  // ── Selection helpers ─────────────────────────────────────────────────────
  const toggleSelect = useCallback((id) => {
    setSelectedIds(prev => {
      const next = new Set(prev);
      if (next.has(id)) { next.delete(id); } else { next.add(id); }
      return next;
    });
  }, []);

  // Select all = the IDs currently visible (after filter)
  const allFilteredIds = recipes.map(r => r.id);
  const allSelected    = allFilteredIds.length > 0 && allFilteredIds.every(id => selectedIds.has(id));

  const toggleSelectAll = () => {
    if (allSelected) {
      // Deselect everything
      setSelectedIds(new Set());
    } else {
      // Select every visible recipe
      setSelectedIds(new Set(allFilteredIds));
    }
  };

  const clearSelection = () => {
    setSelectedIds(new Set());
    setSelectionModeActive(false);
    setBulkModal(false);
    setBulkTags([]);
    setBulkCats([]);
    setBulkDone(false);
    setBulkError('');
  };

  // ── Bulk apply tags/categories ────────────────────────────────────────────
  const handleBulkApply = async () => {
    const tags = bulkTags.map(s => s.trim()).filter(Boolean);
    const cats = bulkCats.map(s => s.trim()).filter(Boolean);
    if (!tags.length && !cats.length) return;
    setBulkApplying(true);
    setBulkError('');
    try {
      await labelPatterns(Array.from(selectedIds), { tags, categories: cats });
      setBulkDone(true);
      setBulkTags([]);
      setBulkCats([]);
      refreshTaxonomy();
      // Reload to reflect updated tags/categories on cards
      loadRecipes();
      setTimeout(() => setBulkDone(false), 2000);
    } catch (error) {
      const gone = error.detail?.recipe_ids;
      if (gone?.length) {   // deleted by somebody in the meantime; the others can still be changed
        setSelectionModeActive(true);
        setSelectedIds(now => new Set([...now].filter(id => !gone.includes(id))));
        setRecipes(now => now.filter(recipe => !gone.includes(recipe.id)));   // loading them again would clear the selection
        setTotalCount(now => now - gone.length);
      }
      setBulkError(gone?.length ? fill(t('bulkGone'), { n: gone.length }) : explain(error, t));
    } finally {
      setBulkApplying(false);
    }
  };

  // ── Mass delete ───────────────────────────────────────────────────────────
  const handleDeleteSelected = async () => {
    const ids = Array.from(selectedIds);
    const uses = new Map();
    try {
      for (const id of ids) {
        uses.set(id, await projectUse(id));
        if (!isCurrent(visit)) return;
      }
    } catch (error) { await tell(explain(error, t)); return; }
    const projects = [...uses.values()].reduce((total, use) => total + use.own, 0);
    const attached = [...uses.values()].reduce((total, use) => total + (use.attached ?? 0), 0);   // ST-160: they keep their copy
    let removeProjects = false;
    if (!await ask({
      title: t('deleteConfirmTitle'), text: fill(t('bulkDeleteText'), { n: ids.length }) + (projects ? '\n' + fill(t('patternKeepProjects'), { n: projects }) : '')
        + (attached ? '\n' + fill(t('patternKeepAdded'), { n: attached }) : ''),
      ...(projects ? { choice: { label: t('patternDeleteAlsoProjects'), hint: fill(t('patternDeleteProjectsWarning'), { n: projects }),
        confirmWhenChecked: t('patternDeleteTogether'), onConfirm: checked => { removeProjects = checked; } } } : {}),
      confirm: `${t('delete')} (${ids.length})`, danger: true,
    })) return;
    setDeleting(true);
    let used = 0;
    let failed = null;
    for (const id of ids) {
      try { await deletePattern(id, removeProjects && uses.get(id).own ? uses.get(id).project_ids : undefined, Boolean(uses.get(id).own && !removeProjects)); } catch (e) { if (e.code === 'pattern_in_use') used += 1; else failed = e; }
      if (!isCurrent(visit)) { setDeleting(false); return; }   // nobody who is here now agreed to the next ones
    }
    setDeleting(false);
    setSelectedIds(new Set());
    loadRecipes();
    // What was left is said, and why.
    if (used || failed) void tell([used && fill(t('bulkDeleteUsed'), { n: used }), failed && explain(failed, t)].filter(Boolean).join('\n'));
  };

  // ─────────────────────────────────────────────────────────────────────────
  return (
    <div className={`library${selectionMode ? ' library--selecting' : ''}`}>
      {shareMode==='community'?<BulkCommunityDialog ids={[...selectedIds]} onClose={()=>setShareMode(null)} onSent={()=>{setShareMode(null);clearSelection();}}/>
        :shareMode&&<BulkPatternShare ids={[...selectedIds]} mode={shareMode} onClose={()=>setShareMode(null)} onShared={()=>{setShareMode(null);clearSelection();}}/>}
      <CollectionToolbar
        title={t('recipeLibraryTitle')}
        heading={<LibraryHeading>{t('recipeLibraryTitle')}</LibraryHeading>}
        subtitle={t('recipeLibrarySubtitle')}
        primaryAction={{ label: t('addRecipe'), icon: <Plus size={20} />, onClick: onUploadClick }}
        searchType="text"
        searchValue={search}
        onSearchChange={setSearch}
        placeholder={t('searchPlaceholder')}
        searchLabel={t('searchPlaceholder')}
        filterButton={(
          <button
            type="button"
            className={`collection-filter-btn ${filtersOpen || hasActiveFilters ? 'active' : ''}`}
            onClick={() => setFiltersOpen(o => !o)}
            aria-label={t('filters')}
            aria-expanded={filtersOpen}
          >
            <SlidersHorizontal size={18} />
            <span>{t('filters')}</span>
            {hasActiveFilters && <span className="collection-filter-badge" role="img" aria-label={t('filtersOn')} />}
          </button>
        )}
        middleControls={(<>
          {ravelryOn && <IncludeRavelry checked={withRavelry} onChange={setWithRavelry} />}
          <div className="collection-sort">
            <button
              ref={sortButtonRef}
              type="button"
              className={`collection-sort-btn ${sortOpen || sortBy !== 'default' ? 'active' : ''}`}
              onClick={() => {
                updateSortMenuPosition();
                setSortOpen(open => !open);
              }}
              aria-expanded={sortOpen}
              title={`${t('sortBy')}: ${activeSortOption.label}`}
            >
              <ArrowUpDown size={17} />
              <span>{activeSortOption.label}</span>
              <ChevronDown size={13} className={sortOpen ? 'rotated' : ''} />
            </button>
            {sortOpen && createPortal(
              <div
                ref={sortMenuRef}
                className="collection-sort-menu"
                role="dialog"
                aria-label={t('sortBy')}
                tabIndex={-1}
                style={{
                  top: sortMenuPosition.top,
                  left: sortMenuPosition.left,
                  minWidth: sortMenuPosition.width,
                }}
              >
                {SORT_OPTIONS.map(option => (
                  <button
                    type="button"
                    key={option.key}
                    className={`collection-sort-option ${sortBy === option.key ? 'active' : ''}`}
                    onClick={() => handleSortChange(option.key)}
                    aria-pressed={sortBy === option.key}
                  >
                    {option.label}
                  </button>
                ))}
              </div>,
              document.body
            )}
          </div>
        </>)}
        viewOptions={Object.entries(GRID_SIZES).map(([key, val]) => ({ key, label: val.label, icon: val.icon }))}
        viewValue={gridSize}
        onViewChange={handleGridSizeChange}
        compactSearch
      >
        {filtersOpen && (
          <div className="filter-panel fade-in">
            <div className="filter-panel-inner">

              <div className="filter-group">
                <span className="filter-label">{t('filterMyProjects')}</span>
                <div className="filter-pills">
                  <button className={`pill ${!statusFilter ? 'pill-active' : ''}`} aria-pressed={!statusFilter} onClick={() => setStatusFilter('')}>
                    {t('all')}
                  </button>
                  {STATUSES.map(status => (
                    <button key={status} className={`pill ${statusFilter === status ? 'pill-active' : ''}`} aria-pressed={statusFilter === status}
                      onClick={() => setStatusFilter(statusFilter === status ? '' : status)}>
                      {t(`project_${status}`)}
                    </button>
                  ))}
                </div>
              </div>

              <div className="filter-group">
                <span className="filter-label">{t('favorites')}</span>
                <div className="filter-pills">
                  <button
                    className={`pill pill-favorites ${favorites ? 'pill-active' : ''}`}
                    aria-pressed={favorites}
                    onClick={() => setFavorites(on => !on)}
                  >
                    <Heart size={14} /> {t('favorites')}
                  </button>
                </div>
              </div>

              <div className="filter-group">
                <div className="filter-label-row">
                  <span className="filter-label">{t('category')}</span>
                  <button
                    className="cat-manage-btn"
                    onClick={() => setTaxonomyModal('category')}
                    title={t('manageCategoriesHint')}
                    aria-label={`${t('manage')}: ${t('category')}`}
                  >
                    <Settings2 size={13} />
                    {t('manage')}
                  </button>
                </div>

                <div className="filter-pills">
                  <button className={`pill ${!category ? 'pill-active' : ''}`} aria-pressed={!category} onClick={() => setCategory('')}>
                    {t('all')}
                  </button>
                  {categories.map(cat => (
                    <button
                      key={cat}
                      className={`pill ${category === cat ? 'pill-active' : ''}`}
                      aria-pressed={category === cat}
                      onClick={() => setCategory(category === cat ? '' : cat)}
                    >
                      {cat}
                    </button>
                  ))}
                </div>
              </div>

              <div className="filter-group">
                <div className="filter-label-row">
                  <span className="filter-label">{t('tags')}</span>
                  <button
                    className="cat-manage-btn"
                    onClick={() => setTaxonomyModal('tag')}
                    title={t('manageTagsHint')}
                    aria-label={`${t('manage')}: ${t('tags')}`}
                  >
                    <Settings2 size={13} />
                    {t('manage')}
                  </button>
                </div>
                <div className="filter-pills">
                  {allTags.length === 0 && <span className="filter-empty-note">{t('noTagsShort')}</span>}
                  {allTags.map(tag => (
                    <button
                      key={tag}
                      className={`pill ${activeTags.includes(tag) ? 'pill-active' : ''}`}
                      aria-pressed={activeTags.includes(tag)}
                      onClick={() => toggleTag(tag)}
                    >
                      {tag}
                    </button>
                  ))}
                </div>
              </div>

              {hasActiveFilters && (
                <button className="clear-filters-btn" onClick={clearFilters}>
                  <X size={14} />
                  {t('clearFilters')}
                </button>
              )}
            </div>
          </div>
        )}
      </CollectionToolbar>
      <FolderTools active={folder} onOpen={setFolder} selected={selectedIds} onSelection={ids=>{setSelectedIds(ids);setSelectionModeActive(ids.size>0);}}
        onChanged={()=>setFolderRefresh(value=>value+1)} onShare={setShareMode} refreshKey={`${refreshKey}:${folderRefresh}`}/>

      {/* ── Meta row: recipe count + selection controls ── (none when there are only shared patterns to show) */}
      {!onlyShared && <div className="library-meta">
        {!loading && <p className="recipe-count">{recipeCountLabel()}</p>}
        {!loading && recipes.length > 0 && (
          <div className="meta-selection-btns">
            {/* ST-165: every card has its own checkbox, so there is no Select mode to turn on: once one is ticked,
              * Select all (or Select none, when all are) is offered here. */}
            {selectionMode && (
              <button
                type="button"
                className={`select-all-btn ${allSelected ? 'active' : ''}`}
                onClick={toggleSelectAll}
                data-select-all={allSelected ? 'none' : 'all'}
              >
                {allSelected
                  ? <><CheckSquare size={15} /> {t('selectNone')}</>
                  : <><SquareIcon  size={15} /> {t('selectAll')}</>
                }
              </button>
            )}
          </div>
        )}
      </div>}

      {/* ── Recipe grid ── */}
      {!onlyShared && <div className={`recipe-grid ${GRID_SIZES[gridSize].cols}`}>
        {loading ? (
          Array.from({ length: 8 }).map((_, i) => (
            <div key={i} className="recipe-card-skeleton">
              <div className="skeleton" style={{ aspectRatio: '3/4', borderRadius: 'var(--radius)' }} />
              <div style={{ padding: '12px 0 0' }}>
                <div className="skeleton" style={{ height: 18, width: '70%', marginBottom: 8 }} />
                <div className="skeleton" style={{ height: 14, width: '50%' }} />
              </div>
            </div>
          ))
        ) : error ? (
          <div className="library-empty" role="alert">
            <p className="library-empty-title">{error}</p>
            <button className="library-empty-btn" onClick={loadRecipes}>{t('saveRetryNow')}</button>
          </div>
        ) : recipes.length === 0 ? (
          <div className="library-empty">
            <p className="library-empty-icon">🧶</p>
            {user.records_waiting && !hasActiveFilters && <p className="project-note">{t('recordsWaiting')}</p>}
            <p className="library-empty-title">
              {hasActiveFilters ? t('noRecipesFiltered') : t('noRecipes')}
            </p>
            <p className="library-empty-sub">
              {hasActiveFilters ? t('noRecipesFilteredSub') : t('noRecipesSub')}
            </p>
            {!hasActiveFilters && (
              <button className="library-empty-btn" onClick={onUploadClick}>
                {t('addFirstRecipe')}
              </button>
            )}
            {!hasActiveFilters && (
              <button className="library-empty-btn secondary" onClick={onCommunity}>
                {t('communityBrowse')}
              </button>
            )}
            {hasActiveFilters && (
              <button className="library-empty-btn secondary" onClick={clearFilters}>
                {t('clearFiltersBtn')}
              </button>
            )}
          </div>
        ) : (
          recipes.map((recipe, i) => (
            <RecipeCard
              key={recipe.id}
              recipe={recipe}
              onClick={() => handleRecipeClick(recipe.id)}
              style={{ animationDelay: `${Math.min(i * 30, 300)}ms` }}
              selectionMode={selectionMode}
              selected={selectedIds.has(recipe.id)}
              onToggleSelect={toggleSelect}
              variant={gridSize === 'list' ? 'list' : 'card'}
            />
          ))
        )}
      </div>}

      {/* ── Load more ── */}
      {!loading && !error && currentPage < totalPages && (
        <div className="load-more-wrap">
          <button
            className="load-more-btn"
            onClick={loadMore}
            disabled={loadingMore}
          >
            {loadingMore ? t('loading') : `${t('loadMore')} (${totalCount - recipes.length} ${t('recipeCount_other')})`}
          </button>
        </div>
      )}

      <SharedAlongside query={search} folder={folder} hidden={Boolean(category || activeTags.length || statusFilter || favorites)}
        refreshKey={`${refreshKey}:${folderRefresh}`} gridClass={GRID_SIZES[gridSize].cols} variant={gridSize === 'list' ? 'list' : 'card'} onCount={setSharedCount} onChanged={()=>setFolderRefresh(value=>value+1)}
        onOpenRecipe={id => handleRecipeClick(id)} />

      <RavelryAlongside query={search} on={ravelryOn && withRavelry} gridClass={GRID_SIZES[gridSize].cols} />

      {/* ── Floating selection toolbar — appears when ≥1 card is selected ── */}
      {selectionMode && (
        <div className="selection-toolbar">
          <div className="selection-toolbar-inner">
            <span className="selection-count" data-selection-count>
              <CheckSquare size={16} />
              {selectedIds.size === 1 ? t('folderSelected_one') : fill(t('folderSelected'), { n: selectedIds.size })}
            </span>

            <div className="selection-actions">
                <>
                  <button
                    className="selection-btn selection-btn--ghost"
                    onClick={clearSelection}
                  >
                    <X size={14} /> {t('cancel')}
                  </button>
                  {selectedIds.size > 0 && (
                    <button
                      className={`selection-btn selection-btn--tag ${bulkModal ? 'active' : ''}`}
                      onClick={() => { setBulkModal(m => !m); setBulkDone(false); }}
                      aria-expanded={bulkModal}
                    >
                      <Tag size={14} /> {t('bulkAddTags')}
                    </button>
                  )}
                  {selectedIds.size > 0 && (
                    <button
                      className="selection-btn selection-btn--danger"
                      onClick={handleDeleteSelected}
                      disabled={deleting}
                    >
                      <Trash2 size={14} /> {deleting ? t('deleting') : `${t('delete')} (${selectedIds.size})`}
                    </button>
                  )}
                </>
            </div>
          </div>

          {/* ── Bulk tag/category popover ── */}
          {bulkModal && (
            <div className="bulk-tag-panel">
              <p className="bulk-tag-hint">
                {t('bulkAddTags')} &amp; {t('bulkAddCategories')}
              </p>
              <TaxonomyField
                type="tag"
                label={t('tagsLabel')}
                values={bulkTags}
                onChange={setBulkTags}
                onChanged={refreshTaxonomy}
              />
              <TaxonomyField
                type="category"
                label={t('category')}
                values={bulkCats}
                onChange={setBulkCats}
                onChanged={refreshTaxonomy}
              />
              {bulkError && <p className="project-error" role="alert">{bulkError}</p>}
              <div className="bulk-tag-actions">
                <button
                  className="selection-btn selection-btn--ghost"
                  onClick={() => setBulkModal(false)}
                  disabled={bulkApplying}
                >
                  {t('cancel')}
                </button>
                <button
                  className="selection-btn selection-btn--primary"
                  onClick={handleBulkApply}
                  disabled={bulkApplying || !selectedIds.size || (!bulkTags.length && !bulkCats.length)}
                >
                  {bulkDone ? t('bulkApplied') : bulkApplying ? t('bulkApplying') : t('bulkApply')}
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {taxonomyModal && (
        <TaxonomyManagerModal
          type={taxonomyModal}
          selected={[]}
          onChange={() => {}}
          selectionEnabled={false}
          onClose={() => setTaxonomyModal(null)}
          onChanged={refreshTaxonomy}
        />
      )}
    </div>
  );
}

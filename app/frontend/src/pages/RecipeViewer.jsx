import {browserStorage} from '../utils/preview.mjs';
import React, { useState, useEffect, useLayoutEffect, useRef, useCallback } from 'react';
import { BookOpenCheck } from 'lucide-react';
import { ArrowLeft, ChevronLeft, ChevronRight, ChevronUp, ChevronDown, ZoomIn, ZoomOut, Maximize2, Pencil, Trash2, Tag, FolderOpen, X, Image as LucideImage, Download, GripVertical, RotateCw, RotateCcw, Scissors, ImagePlus, SlidersHorizontal, FileText, Info, Sparkles, Save, Grid3X3, CheckCircle2, Clock3, Minus, Plus, Wrench, Heart, History, Type, Share2, GitFork, Send, ScanText, LayoutGrid, BookOpen, Play, StickyNote, MoreHorizontal, FolderHeart, FolderPlus } from 'lucide-react';
import { useApp } from '../utils/AppContext';
import { fetchRecipe, pdfUrl, imageUrl, fetchPdfPages, convertPdf, convertImagesToPdf, pdfPageUrl, setThumbnail, thumbnailUrl, rotateImage, deleteRecipeImage, cropImage, addImagesToRecipe, adjustImage, restoreOriginalImage, fetchTextVersion, fetchViewerProgress, saveViewerProgress as saveViewerProgressApi, createTextVersionJob, fetchReviewSession, fetchWorkQueue, saveReviewPage, pauseReviewSession, cancelReviewSession, completeReviewSession, createReviewDiagram, createReviewLegend, reviewAssetUrl } from '../utils/api';
import { clampIndex, createLatestPayloadThrottle, mergeLocalViewerPresentation, normalizeViewerResume, pdfPagesReadyForAnchor, pdfScrollTopForAnchor, readViewerResume, recipeViewAvailability, resolveRecipeSourceMode, resolveViewerResume, viewerResumeKey } from '../utils/viewerResume.mjs';
import { ImageAnnotationCanvas } from '../components/AnnotationCanvas';
import ReaderSurface from '../reading/ReaderSurface.tsx';
import { KeepControls } from '../reading/Immersive.tsx';
import { closeMenu, useCloseOutside } from '../reading/closeOutside.ts';
import { useBarAway } from '../reading/barAway.ts';
import PatternNotes from '../library/PatternNotes.tsx';
import ProjectStatus from '../components/ProjectStatus';
import ProjectChooser from '../projects/ProjectChooser.tsx';
import RecipeToolbar from '../components/RecipeToolbar';
import { readingViewSelection } from '../utils/recipeToolbar.mjs';
import CropModal from '../components/CropModal';
import ReorderModal from '../components/ReorderModal';
import ImageAdjustPanel from '../components/ImageAdjustPanel';
import RepairPdfModal from '../components/RepairPdfModal';
import DetailsFields, { DetailsList } from '../library/DetailsFields.tsx';
import ExportDialog from '../library/ExportDialog.tsx';
import HistoryDialog from '../library/HistoryDialog.tsx';
import ExtractionDialog from '../library/ExtractionDialog.tsx';
import ChartDialog from '../library/ChartDialog.tsx';
import NativeImport from '../library/NativeImport.tsx';
import OriginalPreview from '../library/OriginalPreview.tsx';
import {FormDialog} from '../stash/parts.tsx';
import { startConversion, getConversion, stopConversion, resumeAuthored } from '../library/conversion.ts';
import {originalFirst} from '../utils/readerPolicy.mjs';
import { newId as nativeImportId } from '../projects/api.ts';
import { deletePattern, explain, projectUse, savePattern, saveText, setFavorite } from '../library/api.ts';
import { fill } from '../projects/text.ts';
import RecipeReader, { RecipeTextEditor } from '../components/RecipeReader';
import { Dialog, useDialog, useDirty, useQuestions } from '../components/dialog.tsx';
import { isCurrent } from '../offline/visit.ts';
import TaxonomyField from '../components/TaxonomyManager';
import { CopyOrigin } from '../community/Pattern.tsx';
import ShareDialog from '../sharing/ShareDialog.tsx';
import { SharedOrigin } from '../sharing/Shown.tsx';
import RemixDialog from '../publishing/RemixDialog.tsx';
import RemixOrigin from '../publishing/RemixOrigin.tsx';
import SubmitDialog from '../publishing/SubmitDialog.tsx';
import { getLanguageLocale } from '../utils/translations';
import './RecipeViewer.css';

export default function RecipeViewer({ recipeId, initialViewMode = 'original', initialMode = 'read', onBack, onDeleted, onOpenRecipe, onTextJobQueued, onOpenProject, toolOpen = false, onOpenTools, onCloseTools }) {
  const { t, language, user, visit, theme } = useApp();
  const { ask, tell } = useQuestions();
  const initialResume = readViewerResume(user, recipeId);
  const initialState = normalizeViewerResume(initialResume, initialViewMode);
  const [recipe, setRecipe]         = useState(null);
  const [loading, setLoading]       = useState(true);
  const [error, setError]           = useState(null);
  const [imageIndex, setImageIndex] = useState(() => initialState.imageIndex);
  const [zoom, setZoom]             = useState(() => initialState.zoom);
  const [fullscreen, setFullscreen] = useState(() => initialState.fullscreen);
  const [editing, setEditing]       = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [desktopInfoOpen, setDesktopInfoOpen] = useState(true);
  const [pdfPages, setPdfPages]     = useState([]);
  const [converting, setConverting] = useState(false);
  const [convertingImages, setConvertingImages] = useState(false);
  const [sourceMode, setSourceMode] = useState(initialState.sourceMode);
  const [thumbSet, setThumbSet]         = useState(null);  // filename of last set thumbnail
  const [thumbCacheBust, setThumbCacheBust] = useState(null); // timestamp to force browser re-fetch
  const [reordering, setReordering]     = useState(false);
  const [imageVersions, setImageVersions] = useState({}); // { filename: timestamp } for cache-busting after rotate
  const [cropOpen, setCropOpen] = useState(false);
  const [adjustOpen, setAdjustOpen] = useState(false);
  const [addingImages, setAddingImages] = useState(false);
  const [viewMode, setViewMode] = useState(initialState.viewMode);
  const [sourceShown, setSourceShown] = useState(false);
  // Reading is what a pattern opens to. Everything that changes it (the pages, the cover, the drawing, the crochet
  // tools, the editable copy) belongs to Edit, one explicit step away and with nothing taken out of it.
  const [mode, setMode] = useState(initialMode === 'edit' ? 'edit' : 'read');
  const readMode = mode === 'read';
  // Reading is the pattern itself: the details beside it, and the project they hold, come when they are asked for.
  useEffect(() => { setDesktopInfoOpen(!readMode); }, [readMode]);
  const [notesOpen, setNotesOpen] = useState(false);
  const [choosing, setChoosing] = useState(false);   // ST-160: Add to project
  const [immersive, setImmersive] = useState(false);
  const readerApi = useRef(null);
  const readMenuRef = useRef(null);
  const editMenuRef = useRef(null);
  useCloseOutside(readMenuRef);
  useCloseOutside(editMenuRef);
  const viewerRoot = useRef(null);
  /** Where the reading is in the pages now: the page and how far into it, kept with the rest of the reading place. */
  const readPlace = useRef({ page: initialState.pdfAnchor?.pageIndex ?? 0, offset: initialState.pdfAnchor?.offsetRatio ?? 0 });
  const readerSurface = (recipe?.native_import && !sourceShown) || viewMode !== 'original' ? 'text' : 'document';
  // The page canvas owns the safe areas too, so Safari never samples wallpaper
  // above or below a document. Restore the chosen wallpaper when leaving it.
  useLayoutEffect(() => {
    const root = document.documentElement;
    const previous = root.getAttribute('data-recipe-surface');
    root.setAttribute('data-recipe-surface', readerSurface);
    return () => {
      if (previous == null) root.removeAttribute('data-recipe-surface');
      else root.setAttribute('data-recipe-surface', previous);
    };
  }, [readerSurface]);
  useEffect(() => {
    const meta = document.querySelector('meta[name="theme-color"]');
    if (!meta) return undefined;
    const previous = meta.getAttribute('content');
    // Read after the app's theme effect has updated the root CSS variables.
    const frame = requestAnimationFrame(() => {
      meta.setAttribute('content', getComputedStyle(document.documentElement).backgroundColor);
    });
    return () => {
      cancelAnimationFrame(frame);
      if (previous == null) meta.removeAttribute('content');
      else meta.setAttribute('content', previous);
    };
  }, [readerSurface, theme]);
  const [textVersion, setTextVersion] = useState(null);
  const [aiAllowed, setAiEnabled] = useState(false);
  const [writing, setWriting] = useState(false);      // typing the text of a scan
  const [exporting, setExporting] = useState(null);   // what the export dialog is about
  const [sharing, setSharing] = useState(false);
  const [remixing, setRemixing] = useState(false);
  const [offering, setOffering] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [extractOpen, setExtractOpen] = useState(false);
  const refreshedImports = useRef(new Set());
  const nativeRunChanged = useCallback(run => {
    setRecipe(current => current?.id === run.recipe_id
      && (current.native_import?.id !== run.id || current.native_import?.version !== run.version) ? { ...current, native_import: run } : current);
    const key=`${visit.person}:${visit.library}:${run.id}:${run.version}`;
    if(run.state==='approved'&&!refreshedImports.current.has(key)){
      refreshedImports.current.add(key);
      void fetchRecipe(run.recipe_id).then(fresh=>{
      if(isCurrent(visit))setRecipe(current=>current?.id===fresh.id&&current.native_import?.id===run.id?{...fresh,native_import:current.native_import}:current);
      }).catch(()=>{});
    }
  }, [visit]);
  const arranging = useRef(false);
  const convertNative = async () => {
    if(arranging.current)return;
    arranging.current=true;
    try {
      const attempt=()=>recipe?.authoring_id&&recipe.native_import?.state!=='approved'?resumeAuthored(recipeId,recipe.authoring_id,nativeImportId()):startConversion(recipeId,nativeImportId());
      let answer;
      try{answer=await attempt();}
      catch(reason){
        if(reason.code!=='conversion_pending')throw reason;
        const previous=(await getConversion(recipeId)).run;
        if(!isCurrent(visit))return;
        if(previous)await stopConversion(recipeId,nativeImportId(),previous);
        if(!isCurrent(visit))return;
        answer=await attempt();
      }
      if (isCurrent(visit)) { nativeRunChanged(answer.run); setSourceShown(false); }
    }
    catch { if (isCurrent(visit)) setError(t('nativeImportFailed')); }
    finally { arranging.current=false; }
  };
  useEffect(() => setSourceShown(false), [recipeId]);
  const [chartOpen, setChartOpen] = useState(false);
  const textOnly = recipe?.file_type === 'text';
  const aiEnabled = aiAllowed && !textOnly;           // there are no pages to scan
  const hasText = !!(textVersion?.exists || textVersion?.content_markdown || writing);
  const { showText: showTextView, showTabs } = recipeViewAvailability(viewMode, aiEnabled, hasText, textOnly,true);
  const [textLoading, setTextLoading] = useState(false);
  const [reviewSession, setReviewSession] = useState(null);
  const [reviewLoading, setReviewLoading] = useState(false);
  const addImagesInputRef = useRef(null);
  // Controls panel: open by default on desktop, closed on mobile
  const [controlsOpen, setControlsOpen] = useState(() =>
    typeof window !== 'undefined' ? window.innerWidth >= 641 : true
  );
  // Mobile bottom sheet: null = closed, 'info' | 'actions' = open panel.
  // The global AppShell mobile nav dispatches events to open these panels.
  const [mobilePanel, setMobilePanel] = useState(null);
  const openToolsRef = useRef(onOpenTools);
  const closeToolsRef = useRef(onCloseTools);
  openToolsRef.current = onOpenTools;
  closeToolsRef.current = onCloseTools;
  const [mobileImageEditing, setMobileImageEditing] = useState(false);
  const [mobileImagesVisible, setMobileImagesVisible] = useState(initialState.mobileImagesVisible);
  const [panelDragY, setPanelDragY] = useState(0);
  const panelDragStartY = useRef(null);
  const touchStartX = useRef(null);
  const pendingScrollY = useRef(initialState.scrollY);
  const pendingPdfScrollY = useRef(initialState.pdfScrollY);
  const pendingPdfAnchor = useRef(initialState.pdfAnchor);
  const pendingTextScrollY = useRef(initialState.textScrollY);
  const lastTextScrollYRef = useRef(initialState.textScrollY || 0);
  const restoredScrollRef = useRef(false);
  const restoredPdfScrollRef = useRef(false);
  const restoredTextScrollRef = useRef(false);
  const textPanelRef = useRef(null);
  const pdfPagesRef = useRef(null);
  const lastPdfScrollYRef = useRef(initialState.pdfScrollY || 0);
  const lastPdfAnchorRef = useRef(initialState.pdfAnchor);
  const serverProgressThrottleRef = useRef(null);
  const serverProgressThrottleKeyRef = useRef('');
  const progressRevisionRef = useRef(initialState.revision || 0);
  const viewerStateRef = useRef(null);
  viewerStateRef.current = { viewMode, sourceMode, imageIndex, zoom, mobileImagesVisible, fullscreen };

  useEffect(() => {
    const openPanel = (event) => {
      setPanelDragY(0);
      setMobileImageEditing(false);
      closeToolsRef.current?.();
      setMobilePanel(prev => prev === event.detail ? null : event.detail);
    };
    const openTools = () => {
      setPanelDragY(0);
      setMobileImageEditing(false);
      setMobilePanel(null);
      setMobileImagesVisible(false);
      openToolsRef.current?.();
    };
    // ST-159: the first button of the phone editor's bar goes back to reading, as Back to reading does on a wide screen.
    const backToReading = () => { setMobilePanel(null); setEditing(false); setMode('read'); };
    window.addEventListener('knitting-recipe-mobile-panel', openPanel);
    window.addEventListener('knitting-recipe-open-tools', openTools);
    window.addEventListener('knitting-recipe-read', backToReading);
    return () => {
      window.removeEventListener('knitting-recipe-mobile-panel', openPanel);
      window.removeEventListener('knitting-recipe-open-tools', openTools);
      window.removeEventListener('knitting-recipe-read', backToReading);
    };
  }, []);

  useEffect(() => {
    const handleProjectAction = () => {
      if ((recipe?.project_status || 'none') === 'none') {
        window.dispatchEvent(new CustomEvent('knitting-recipe-start-project'));
        return;
      }
      setPanelDragY(0);
      setMobileImageEditing(false);
      closeToolsRef.current?.();
      setMobileImagesVisible(false);
      setMobilePanel(panel => panel === 'info' ? null : 'info');
    };
    const handleImageToggle = () => {
      if (recipe?.file_type !== 'images' || (recipe.images || []).length <= 1) return;
      setMobileImageEditing(false);
      closeToolsRef.current?.();
      setMobilePanel(null);
      setMobileImagesVisible(visible => !visible);
    };
    window.addEventListener('knitting-recipe-project-action', handleProjectAction);
    window.addEventListener('knitting-recipe-toggle-images', handleImageToggle);
    return () => {
      window.removeEventListener('knitting-recipe-project-action', handleProjectAction);
      window.removeEventListener('knitting-recipe-toggle-images', handleImageToggle);
    };
  }, [recipe?.project_status, recipe?.file_type, recipe?.images?.length]);

  const beginPanelDrag = (event) => {
    panelDragStartY.current = event.clientY;
    setPanelDragY(0);
    event.currentTarget.setPointerCapture?.(event.pointerId);
  };

  const movePanelDrag = (event) => {
    if (panelDragStartY.current == null) return;
    setPanelDragY(Math.max(0, event.clientY - panelDragStartY.current));
  };

  const endPanelDrag = () => {
    if (panelDragStartY.current == null) return;
    if (panelDragY > 70) setMobilePanel(null);
    setPanelDragY(0);
    panelDragStartY.current = null;
  };

  const applyPdfInvalidation = (result) => {
    if (!result?.pdf_invalidated) return;
    setPdfPages([]);
    setRecipe(current => ({ ...current, has_pdf: false, pdf_generated: false, preferred_source: 'images' }));
    setSourceMode('images');
  };

  const handleSetThumbnail = async (source, filename) => {
    try {
      const result = await setThumbnail(recipeId, source, filename);
      // Update the recipe's thumbnail_version in local state so the sidebar
      // cover preview re-fetches immediately without needing a page reload.
      if (result.thumbnail_version !== undefined) {
        setRecipe(r => ({ ...r, thumbnail_version: result.thumbnail_version }));
      }
      setThumbCacheBust(Date.now());
      setThumbSet(filename);
      setTimeout(() => setThumbSet(null), 2500);
    } catch (e) {
      tell(explain(e, t));
    }
  };

  const handleRotate = async (direction) => {
    const filename = recipe?.images?.[imageIndex];
    if (!filename) return;
    try {
      const result = await rotateImage(recipeId, filename, direction);
      // Bust the image cache for this file so the viewer reloads it
      setImageVersions(v => ({ ...v, [filename]: Date.now() }));
      // Update thumbnail_version if the thumbnail was regenerated
      if (result.thumbnail_version !== undefined) {
        setRecipe(r => ({ ...r, thumbnail_version: result.thumbnail_version }));
        setThumbCacheBust(Date.now());
      }
      applyPdfInvalidation(result);
    } catch (e) {
      tell(explain(e, t));
    }
  };

  const handleDeleteImage = async () => {
    const filename = recipe?.images?.[imageIndex];
    if (!filename || !await ask({ title: t('deleteImageConfirm'), text: t('deleteImageConfirmText'), confirm: t('delete'), danger: true })) return;
    try {
      const result = await deleteRecipeImage(recipeId, filename);
      const newImages = recipe.images.filter(img => img !== filename);
      setRecipe(r => ({ ...r, images: newImages }));
      setImageIndex(i => Math.min(i, Math.max(0, newImages.length - 1)));
      if (result.thumbnail_version !== undefined) {
        setRecipe(r => ({ ...r, thumbnail_version: result.thumbnail_version }));
        setThumbCacheBust(Date.now());
      }
      applyPdfInvalidation(result);
    } catch (e) {
      tell(explain(e, t));
    }
  };

  const handleCrop = async (points) => {
    const filename = recipe?.images?.[imageIndex];
    if (!filename) return;
    try {
      const result = await cropImage(recipeId, filename, points);
      setImageVersions(v => ({ ...v, [filename]: Date.now() }));
      setCropOpen(false);
      if (result.thumbnail_version !== undefined) {
        setRecipe(r => ({ ...r, thumbnail_version: result.thumbnail_version }));
        setThumbCacheBust(Date.now());
      }
      applyPdfInvalidation(result);
    } catch (e) {
      tell(explain(e, t));
    }
  };

  const handleAdjust = async (adjustments) => {
    const filename = recipe?.images?.[imageIndex];
    if (!filename) return;
    const result = await adjustImage(recipeId, filename, adjustments);
    setImageVersions(v => ({ ...v, [filename]: Date.now() }));
    if (result.thumbnail_version !== undefined) {
      setRecipe(r => ({ ...r, thumbnail_version: result.thumbnail_version }));
      setThumbCacheBust(Date.now());
    }
    applyPdfInvalidation(result);
    setAdjustOpen(false);
  };

  const handleRestoreOriginal = async () => {
    const filename = recipe?.images?.[imageIndex];
    if (!filename) return;
    const result = await restoreOriginalImage(recipeId, filename);
    setImageVersions(v => ({ ...v, [filename]: Date.now() }));
    if (result.thumbnail_version !== undefined) {
      setRecipe(r => ({ ...r, thumbnail_version: result.thumbnail_version }));
      setThumbCacheBust(Date.now());
    }
    applyPdfInvalidation(result);
    setAdjustOpen(false);
  };

  const handleAddImages = async (e) => {
    const files = Array.from(e.target.files || []);
    if (!files.length) return;
    setAddingImages(true);
    try {
      const updated = await addImagesToRecipe(recipeId, files);
      setRecipe(updated);
      if (!updated.has_pdf) {
        setPdfPages([]);
        setSourceMode('images');
      }
    } catch (err) {
      tell(explain(err, t));
    } finally {
      setAddingImages(false);
      // Reset the input so the same file can be re-selected if needed
      if (addImagesInputRef.current) addImagesInputRef.current.value = '';
    }
  };

  // Shared by the inline "Rebuild PDF" button and the Repair PDF modal so the
  // post-conversion state sync (recipe, pages, scroll, source mode) can never
  // drift between the two entry points.
  const applyConversionResult = (result) => {
    setRecipe(result.recipe);
    setPdfPages(result.pages || []);
    pendingPdfScrollY.current = 0;
    lastPdfScrollYRef.current = 0;
    restoredPdfScrollRef.current = true;
    setSourceMode('pdf');
    setMobilePanel(null);
    setMobileImageEditing(false);
  };

  const handleConvertImagesToPdf = async () => {
    if (convertingImages || !(recipe?.images || []).length) return;
    setConvertingImages(true);
    try {
      const result = await convertImagesToPdf(recipeId);
      applyConversionResult(result);
    } catch (err) {
      tell(explain(err, t));
    } finally {
      setConvertingImages(false);
    }
  };

  const [repairOpen, setRepairOpen] = useState(false);

  // Edits inside the Repair PDF modal are applied to the server immediately —
  // there's no real "cancel". If the user closes without converting, resync
  // with the server so a stale has_pdf/pdfPages view is never shown.
  const handleRepairClose = async (didEdit) => {
    setRepairOpen(false);
    if (!didEdit) return;
    try {
      const fresh = await fetchRecipe(recipeId);
      setRecipe(fresh);
      if (fresh.has_pdf) {
        const pages = await fetchPdfPages(recipeId);
        setPdfPages(pages.pages || []);
      } else {
        setPdfPages([]);
        setSourceMode('images');
      }
    } catch (_) {
      // Best-effort resync — the next full reload will still catch up.
    }
  };

  useEffect(() => {
    let cancelled = false;
    const localSaved = readViewerResume(user, recipeId);
    const fallbackResume = normalizeViewerResume(localSaved, initialViewMode);
    pendingScrollY.current = fallbackResume.scrollY;
    pendingPdfScrollY.current = fallbackResume.pdfScrollY;
    pendingPdfAnchor.current = fallbackResume.pdfAnchor;
    pendingTextScrollY.current = fallbackResume.textScrollY;
    lastPdfScrollYRef.current = fallbackResume.pdfScrollY || 0;
    lastPdfAnchorRef.current = fallbackResume.pdfAnchor;
    lastTextScrollYRef.current = fallbackResume.textScrollY || 0;
    restoredScrollRef.current = false;
    restoredPdfScrollRef.current = false;
    restoredTextScrollRef.current = false;
    setLoading(true);
    setError(null);
    setMode(initialMode === 'edit' ? 'edit' : 'read');
    setNotesOpen(false);
    setImmersive(false);
    readPlace.current = { page: fallbackResume.pdfAnchor?.pageIndex ?? 0, offset: fallbackResume.pdfAnchor?.offsetRatio ?? 0 };
    setMobileImageEditing(false);
    setMobilePanel(null);
    setMobileImagesVisible(fallbackResume.mobileImagesVisible);
    setViewMode(fallbackResume.viewMode);
    setSourceMode(fallbackResume.sourceMode);
    setImageIndex(fallbackResume.imageIndex);
    setZoom(fallbackResume.zoom);
    setFullscreen(fallbackResume.fullscreen && fallbackResume.viewMode === 'original');
    setTextVersion(null);
    setWriting(false);
    setExporting(null);
    setHistoryOpen(false);
    setExtractOpen(false);
    setChartOpen(false);
    setAiEnabled(false);
    setReviewSession(null);

    const load = async () => {
      try {
        const [r, serverSaved, text] = await Promise.all([
          fetchRecipe(recipeId),
          fetchViewerProgress(recipeId).catch(() => null),
          fetchTextVersion(recipeId).catch(() => ({ exists: false, ai_enabled: false })),
        ]);
        if (cancelled) return;
        const saved = mergeLocalViewerPresentation(resolveViewerResume(localSaved, serverSaved), localSaved);
        const resume = normalizeViewerResume(saved, initialViewMode);
        // A saved tab or queue link must not reopen a disabled AI view.
        resume.viewMode = recipeViewAvailability(resume.viewMode, !!text.ai_enabled, !!(text.exists || text.content_markdown), r.file_type === 'text',true).viewMode;
        setAiEnabled(!!text.ai_enabled);
        setTextVersion(text);
        pendingScrollY.current = resume.scrollY;
        pendingPdfScrollY.current = resume.pdfScrollY;
        pendingPdfAnchor.current = resume.pdfAnchor;
        pendingTextScrollY.current = resume.textScrollY;
        lastPdfScrollYRef.current = resume.pdfScrollY || 0;
        lastPdfAnchorRef.current = resume.pdfAnchor;
        lastTextScrollYRef.current = resume.textScrollY || 0;
        readPlace.current = { page: resume.pdfAnchor?.pageIndex ?? 0, offset: resume.pdfAnchor?.offsetRatio ?? 0 };
        progressRevisionRef.current = Math.max(progressRevisionRef.current, resume.revision || 0);
        restoredScrollRef.current = false;
        restoredPdfScrollRef.current = false;
        restoredTextScrollRef.current = false;
        setMobileImagesVisible(resume.mobileImagesVisible);
        setViewMode(resume.viewMode);
        const resolvedSourceMode = resolveRecipeSourceMode(resume.sourceMode, r);
        setSourceMode(resolvedSourceMode);
        setFullscreen(resume.fullscreen && resume.viewMode === 'original' && (resolvedSourceMode === 'pdf' || resolvedSourceMode === 'images'));
        setImageIndex(resume.imageIndex);
        setZoom(resume.zoom);
        setRecipe(r);
        setSourceShown(originalFirst(r));
        if (r.file_type === 'images') {
          setImageIndex(index => clampIndex(index, (r.images || []).length - 1));
        }
        if (r.has_pdf || r.file_type === 'pdf') {
          fetchPdfPages(recipeId).then(d => {
            const pages = d.pages || [];
            if (pages.length > 0) {
              setPdfPages(pages);
            } else {
              // Auto-convert on first view
              setConverting(true);
              convertPdf(recipeId)
                .then(d2 => setPdfPages(d2.pages || []))
                .catch(() => {})
                .finally(() => setConverting(false));
            }
          }).catch(() => {});
        }
      } catch (_) {
        if (!cancelled) setError(t('projectActionFailed'));
      } finally {
        if (!cancelled) setLoading(false);
      }
    };

    load();
    return () => { cancelled = true; };
  }, [recipeId, initialViewMode, initialMode, user]);

  useEffect(() => {
    if (loading || viewMode !== 'text' || !showTextView) return;
    let cancelled = false;
    setTextLoading(true);
    fetchTextVersion(recipeId)
      .then(text => { if (!cancelled) { setTextVersion(text); setAiEnabled(!!text.ai_enabled); } })
      .catch(() => {})
      .finally(() => { if (!cancelled) setTextLoading(false); });
    return () => { cancelled = true; };
  }, [recipeId, viewMode, loading, showTextView]);

  useEffect(() => {
    if (loading) return;
    const availableMode = recipeViewAvailability(viewMode, aiEnabled, hasText, textOnly,true).viewMode;
    if (availableMode !== viewMode) setViewMode(availableMode);
  }, [loading, aiEnabled, hasText, textOnly, viewMode]);

  useEffect(() => {
    if (loading || !aiEnabled || viewMode !== 'review') return;
    setReviewLoading(true);
    fetchReviewSession(recipeId)
      .then(setReviewSession)
      .catch(() => setReviewSession({ exists: false, error: true }))
      .finally(() => setReviewLoading(false));
  }, [recipeId, viewMode, loading, aiEnabled]);

  const capturePdfAnchor = useCallback(() => {
    const container = pdfPagesRef.current;
    if (!container) return null;
    const pages = Array.from(container.querySelectorAll('.pdf-page-block'));
    if (pages.length === 0) return null;
    const containerRect = container.getBoundingClientRect();
    const focusY = containerRect.top + (container.clientHeight / 2);
    let bestIndex = 0;
    let bestDistance = Number.POSITIVE_INFINITY;
    pages.forEach((page, index) => {
      const pageRect = page.getBoundingClientRect();
      const top = pageRect.top;
      const height = Math.max(1, pageRect.height);
      const bottom = top + height;
      const distance = focusY < top ? top - focusY : (focusY > bottom ? focusY - bottom : 0);
      if (distance < bestDistance) {
        bestIndex = index;
        bestDistance = distance;
      }
    });
    const page = pages[bestIndex];
    const pageRect = page.getBoundingClientRect();
    const height = Math.max(1, pageRect.height);
    return {
      pageIndex: bestIndex,
      offsetRatio: Math.max(0, Math.min((focusY - pageRect.top) / height, 1)),
    };
  }, []);

  const saveViewerResume = useCallback((flushServer = false) => {
    if (!isCurrent(visit)) return;   // also while this page closes because the person left
    const current = viewerStateRef.current;
    const revision = Math.max(Date.now(), progressRevisionRef.current + 1);
    progressRevisionRef.current = revision;
    const currentPdfAnchor = capturePdfAnchor() || lastPdfAnchorRef.current;
    if (currentPdfAnchor) lastPdfAnchorRef.current = currentPdfAnchor;
    const localProgress = {
      recipeId,
      viewMode: current.viewMode,
      sourceMode: current.sourceMode,
      imageIndex: current.imageIndex,
      zoom: current.zoom,
      scrollY: window.scrollY || 0,
      pdfScrollY: pdfPagesRef.current?.scrollTop ?? lastPdfScrollYRef.current ?? 0,
      textScrollY: textPanelRef.current?.scrollTop ?? lastTextScrollYRef.current ?? 0,
      mobileImagesVisible: current.mobileImagesVisible,
      fullscreen: current.fullscreen,
      pdfAnchor: currentPdfAnchor,
      revision,
      updatedAt: revision,
    };
    try {
      browserStorage().setItem(viewerResumeKey(user, recipeId), JSON.stringify(localProgress));
    } catch (_) {}
    if (!user || !recipeId) return;
    const { fullscreen: _fullscreen, pdfAnchor: _pdfAnchor, ...serverProgress } = localProgress;
    const throttleKey = `${user.id || user.username || ''}:${recipeId}`;
    if (!serverProgressThrottleRef.current || serverProgressThrottleKeyRef.current !== throttleKey) {
      serverProgressThrottleRef.current?.cancel();
      serverProgressThrottleKeyRef.current = throttleKey;
      serverProgressThrottleRef.current = createLatestPayloadThrottle(
        (latestProgress, options) => {
          saveViewerProgressApi(recipeId, latestProgress, { ...options, visit }).catch(() => {});
        },
      );
    }
    serverProgressThrottleRef.current.queue(serverProgress, { flush: flushServer });
  }, [user, visit, recipeId, capturePdfAnchor]);

  useEffect(() => {
    if (!recipeId) return undefined;
    const saveOnPageHide = () => saveViewerResume(true);
    const saveOnVisibility = () => {
      if (document.visibilityState === 'hidden') saveViewerResume(true);
    };
    let scrollFrame = null;
    const saveOnScroll = () => {
      if (scrollFrame != null) return;
      scrollFrame = requestAnimationFrame(() => {
        scrollFrame = null;
        saveViewerResume();
      });
    };

    window.addEventListener('pagehide', saveOnPageHide);
    document.addEventListener('visibilitychange', saveOnVisibility);
    window.addEventListener('scroll', saveOnScroll, { passive: true });
    return () => {
      saveViewerResume(true);
      if (scrollFrame != null) cancelAnimationFrame(scrollFrame);
      serverProgressThrottleRef.current?.cancel();
      serverProgressThrottleRef.current = null;
      serverProgressThrottleKeyRef.current = '';
      window.removeEventListener('pagehide', saveOnPageHide);
      document.removeEventListener('visibilitychange', saveOnVisibility);
      window.removeEventListener('scroll', saveOnScroll);
    };
  }, [recipeId, saveViewerResume]);

  useEffect(() => {
    if (!recipeId || loading) return;
    if (pendingScrollY.current != null && !restoredScrollRef.current) return;
    if (!readMode && viewMode === 'original' && sourceMode === 'pdf' && pendingPdfScrollY.current != null && !restoredPdfScrollRef.current) return;
    if (viewMode === 'text' && pendingTextScrollY.current != null && !restoredTextScrollRef.current) return;
    saveViewerResume();
  }, [recipeId, loading, readMode, viewMode, sourceMode, imageIndex, zoom, mobileImagesVisible, fullscreen, saveViewerResume]);

  useLayoutEffect(() => {
    // The reading view keeps its own place (readPlace); this belongs to the annotated pages of Edit.
    const pdfActive = !readMode && viewMode === 'original' && sourceMode === 'pdf';
    if (!pdfActive) return undefined;
    pendingPdfScrollY.current = lastPdfScrollYRef.current;
    restoredPdfScrollRef.current = false;
    return () => {
      if (pdfPagesRef.current) {
        lastPdfScrollYRef.current = pdfPagesRef.current.scrollTop;
      }
    };
  }, [recipeId, readMode, viewMode, sourceMode]);

  useEffect(() => {
    if (loading || restoredScrollRef.current || pendingScrollY.current == null) return;
    if (viewMode === 'text' && textLoading) return;
    if (viewMode === 'review' && reviewLoading) return;
    if (viewMode === 'original' && sourceMode === 'pdf' && pdfPages.length === 0 && !converting) return;

    const targetY = Math.max(0, pendingScrollY.current);
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        window.scrollTo(0, targetY);
        restoredScrollRef.current = true;
      });
    });
  }, [loading, viewMode, sourceMode, textLoading, reviewLoading, pdfPages.length, converting]);

  // PDF pages render as canvases that stay 0-height until their image finishes
  // loading (see ImageAnnotationCanvas), so scrollHeight right after pdfPages
  // populates is nowhere near the final page layout. Keep reasserting the
  // target scroll position as pages load in (via ResizeObserver) instead of
  // clamping once against a container that hasn't grown yet.
  useEffect(() => {
    if (loading || readMode || viewMode !== 'original' || sourceMode !== 'pdf' || pdfPages.length === 0 || restoredPdfScrollRef.current || pendingPdfScrollY.current == null) return;
    const targetY = Math.max(0, pendingPdfScrollY.current);
    const targetAnchor = pendingPdfAnchor.current;
    const container = pdfPagesRef.current;
    if (!container) return;

    let done = false;
    let settleTimer = null;
    let quietTimer = null;
    let initialFrame = null;
    let initialSettleFrame = null;
    let quietFrame = null;
    let quietSettleFrame = null;
    let layoutRevision = 0;

    const finish = () => {
      if (done) return;
      done = true;
      restoredPdfScrollRef.current = true;
      ro.disconnect();
      if (settleTimer != null) clearTimeout(settleTimer);
      if (quietTimer != null) clearTimeout(quietTimer);
      if (initialFrame != null) cancelAnimationFrame(initialFrame);
      if (initialSettleFrame != null) cancelAnimationFrame(initialSettleFrame);
      if (quietFrame != null) cancelAnimationFrame(quietFrame);
      if (quietSettleFrame != null) cancelAnimationFrame(quietSettleFrame);
      container.removeEventListener('wheel', onUserInteract);
      container.removeEventListener('touchstart', onUserInteract);
      lastPdfAnchorRef.current = capturePdfAnchor() || targetAnchor || lastPdfAnchorRef.current;
      saveViewerResume();
    };

    // If the user takes the wheel/touch before we've finished settling,
    // stop fighting them — respect wherever they scroll to.
    const onUserInteract = () => finish();

    const restoreAnchor = () => {
      if (done || !pdfPagesRef.current) return;
      const el = pdfPagesRef.current;
      const maxScroll = Math.max(0, el.scrollHeight - el.clientHeight);
      if (targetAnchor) {
        const pages = Array.from(el.querySelectorAll('.pdf-page-block'));
        const pageLayouts = pages.map(pageBlock => {
          const canvas = pageBlock.querySelector('.iac-canvas');
          const canvasRect = canvas?.getBoundingClientRect();
          const wrap = pageBlock.querySelector('.iac-wrap');
          return {
            isSized: Boolean(canvas?.style.width && canvas?.style.height),
            canvasWidth: canvasRect?.width,
            canvasHeight: canvasRect?.height,
            wrapWidth: wrap?.clientWidth,
          };
        });
        if (!pdfPagesReadyForAnchor(targetAnchor, pageLayouts)) return false;
        const page = pages[targetAnchor.pageIndex];
        const canvas = page?.querySelector('.iac-canvas');
        const wrap = page?.querySelector('.iac-wrap');
        if (!page || !canvas || !wrap) return false;
        const containerRect = el.getBoundingClientRect();
        const pageRect = page.getBoundingClientRect();
        const pageTop = el.scrollTop + pageRect.top - containerRect.top;
        const anchoredScrollTop = pdfScrollTopForAnchor(
          targetAnchor,
          pageTop,
          pageRect.height,
          el.clientHeight,
          maxScroll,
        );
        if (anchoredScrollTop == null) return false;
        el.scrollTop = anchoredScrollTop;
        lastPdfScrollYRef.current = el.scrollTop;
        return true;
      }
      el.scrollTop = Math.min(targetY, maxScroll);
      lastPdfScrollYRef.current = el.scrollTop;
      if (maxScroll >= targetY) finish();
      return true;
    };

    const applyScroll = () => {
      if (!restoreAnchor() || !targetAnchor || done) return;
      const revision = ++layoutRevision;
      if (quietTimer != null) clearTimeout(quietTimer);
      if (quietFrame != null) cancelAnimationFrame(quietFrame);
      if (quietSettleFrame != null) cancelAnimationFrame(quietSettleFrame);
      // ResizeObserver callbacks for the individual canvases are not reliably
      // delivered in one batch on iPad Safari. Keep the anchor in place until
      // the observed layout has been quiet, then confirm it across two paints.
      quietTimer = setTimeout(() => {
        quietTimer = null;
        quietFrame = requestAnimationFrame(() => {
          quietFrame = null;
          quietSettleFrame = requestAnimationFrame(() => {
            quietSettleFrame = null;
            if (revision !== layoutRevision || !restoreAnchor()) return;
            finish();
          });
        });
      }, 120);
    };

    const ro = new ResizeObserver(applyScroll);
    ro.observe(container);
    container.querySelectorAll('.pdf-page-block').forEach(page => ro.observe(page));
    container.addEventListener('wheel', onUserInteract, { passive: true });
    container.addEventListener('touchstart', onUserInteract, { passive: true });

    initialFrame = requestAnimationFrame(() => {
      initialFrame = null;
      initialSettleFrame = requestAnimationFrame(() => {
        initialSettleFrame = null;
        applyScroll();
      });
    });
    // Best-effort cutoff in case a page image never loads — keep whatever
    // clamped position we've reached rather than waiting forever.
    settleTimer = setTimeout(finish, 8000);

    return () => {
      done = true;
      ro.disconnect();
      if (settleTimer != null) clearTimeout(settleTimer);
      if (quietTimer != null) clearTimeout(quietTimer);
      if (initialFrame != null) cancelAnimationFrame(initialFrame);
      if (initialSettleFrame != null) cancelAnimationFrame(initialSettleFrame);
      if (quietFrame != null) cancelAnimationFrame(quietFrame);
      if (quietSettleFrame != null) cancelAnimationFrame(quietSettleFrame);
      container.removeEventListener('wheel', onUserInteract);
      container.removeEventListener('touchstart', onUserInteract);
    };
  }, [loading, readMode, viewMode, sourceMode, pdfPages.length, fullscreen, capturePdfAnchor, saveViewerResume]);

  useEffect(() => {
    if (loading || viewMode !== 'text' || textLoading || restoredTextScrollRef.current || pendingTextScrollY.current == null) return;
    const targetY = Math.max(0, pendingTextScrollY.current);
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        if (textPanelRef.current) {
          textPanelRef.current.scrollTop = Math.min(targetY, textPanelRef.current.scrollHeight);
          lastTextScrollYRef.current = textPanelRef.current.scrollTop;
        }
        restoredTextScrollRef.current = true;
      });
    });
  }, [loading, viewMode, textLoading, textVersion?.content_markdown]);

  const handleTextPanelScroll = useCallback(() => {
    if (viewMode !== 'text') return;
    if (pendingTextScrollY.current != null && !restoredTextScrollRef.current) return;
    lastTextScrollYRef.current = textPanelRef.current?.scrollTop || 0;
    saveViewerResume();
  }, [viewMode, saveViewerResume]);

  const handlePdfPanelScroll = useCallback(() => {
    if (viewMode !== 'original' || sourceMode !== 'pdf') return;
    if (pendingPdfScrollY.current != null && !restoredPdfScrollRef.current) return;
    lastPdfScrollYRef.current = pdfPagesRef.current?.scrollTop || 0;
    lastPdfAnchorRef.current = capturePdfAnchor() || lastPdfAnchorRef.current;
    saveViewerResume();
  }, [viewMode, sourceMode, capturePdfAnchor, saveViewerResume]);

  const updateFullscreen = useCallback((nextValue) => {
    const next = typeof nextValue === 'function' ? nextValue(fullscreen) : Boolean(nextValue);
    if (next === fullscreen) return;
    if (viewMode === 'original' && sourceMode === 'pdf') {
      const anchor = capturePdfAnchor();
      if (anchor) {
        pendingPdfAnchor.current = anchor;
        lastPdfAnchorRef.current = anchor;
      }
      pendingPdfScrollY.current = pdfPagesRef.current?.scrollTop ?? lastPdfScrollYRef.current;
      restoredPdfScrollRef.current = false;
    }
    setFullscreen(next);
  }, [fullscreen, viewMode, sourceMode, capturePdfAnchor]);

  const updateViewMode = useCallback((nextMode) => {
    if (nextMode !== 'original') updateFullscreen(false);
    setViewMode(nextMode);
  }, [updateFullscreen]);

  const handleKey = useCallback((e) => {
    if (recipe?.native_import && !sourceShown) return;
    if (e.target instanceof Element && e.target.closest('input, textarea, select, [role="dialog"], [role="alertdialog"]')) return;
    if (e.key === 'Escape') updateFullscreen(false);
    if (!recipe || recipe.file_type !== 'images') return;
    if (e.key === 'ArrowLeft')  setImageIndex(i => Math.max(0, i - 1));
    if (e.key === 'ArrowRight') setImageIndex(i => Math.min(recipe.images.length - 1, i + 1));
  }, [recipe, updateFullscreen, sourceShown]);

  useEffect(() => {
    window.addEventListener('keydown', handleKey);
    return () => window.removeEventListener('keydown', handleKey);
  }, [handleKey]);

  const handleTouchStart = (e) => { touchStartX.current = e.touches[0].clientX; };
  const handleTouchEnd   = (e) => {
    if (touchStartX.current === null || !recipe) return;
    const delta = touchStartX.current - e.changedTouches[0].clientX;
    if (Math.abs(delta) > 50) {
      if (delta > 0) setImageIndex(i => Math.min(recipe.images.length - 1, i + 1));
      else           setImageIndex(i => Math.max(0, i - 1));
    }
    touchStartX.current = null;
  };

  const handleMobileThumbClick = (index, event) => {
    setImageIndex(index);
  };

  const formatStartedDate = (iso) => {
    if (!iso) return '';
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return '';
    return date.toLocaleString(getLanguageLocale(language), {
      day: 'numeric',
      month: 'short',
      hour: '2-digit',
      minute: '2-digit',
    });
  };

  const isRecipeStarted = recipe?.project_status === 'active';
  const startedAtLabel = formatStartedDate(recipe?.active_started_at);

  useEffect(() => {
    window.dispatchEvent(new CustomEvent('knitting-recipe-mobile-state', {
      detail: {
        projectStatus: recipe?.project_status || 'none',
        hasImages: recipe?.file_type === 'images' && (recipe.images || []).length > 1,
        imagesVisible: mobileImagesVisible,
        authoring: !readMode,
        toolOpen,
      },
    }));
    return () => {
      window.dispatchEvent(new CustomEvent('knitting-recipe-mobile-state', {
        detail: { projectStatus: 'none', hasImages: false, imagesVisible: false, authoring: false, toolOpen: false },
      }));
    };
  }, [recipe?.project_status, recipe?.file_type, recipe?.images?.length, mobileImagesVisible, readMode, toolOpen]);

  const toggleFavorite = async () => {
    const favorite = !recipe.favorite;
    setRecipe(now => ({ ...now, favorite }));
    try { await setFavorite(recipeId, favorite); }
    catch (e) { setRecipe(now => ({ ...now, favorite: !favorite })); tell(explain(e, t)); }
  };
  const startWriting = () => { setWriting(true); setMobilePanel(null); setMode('edit'); updateViewMode('text'); };

  const inUse = ({ own }) => tell(`${t('patternHasProjects')}\n${fill(t('patternUseOwn'), { n: own })}`);
  const handleDelete = async () => {
    try {
      // Known before the question is asked, so that nobody agrees to something that is refused afterwards.
      const use = await projectUse(recipeId);
      let removeProjects = false;
      if (!await ask({
        title: t('deleteConfirmTitle'), text: `${t('deleteConfirmText')} “${recipe.title}” ${t('deleteConfirmText2')}`
          + (use.own ? '\n' + fill(t('patternKeepProjects'), { n: use.own }) : '')
          + (use.attached ? '\n' + fill(t('patternKeepAdded'), { n: use.attached }) : ''),
        ...(use.own ? { choice: { label: t('patternDeleteAlsoProjects'), hint: fill(t('patternDeleteProjectsWarning'), { n: use.own }),
          confirmWhenChecked: t('patternDeleteTogether'), onConfirm: checked => { removeProjects = checked; } } } : {}),
        confirm: t('deleteRecipe'), cancel: t('cancel'), danger: true,
      })) return;
      await deletePattern(recipeId, removeProjects ? use.project_ids : undefined, Boolean(use.own && !removeProjects));
      onDeleted();
    } catch (e) { await (e.detail?.projects ? inUse(e.detail.projects) : tell(explain(e, t))); }
  };
  const actionsPanel = useRef(null);
  const infoPanel = useRef(null);
  const closePanel = () => setMobilePanel(null);
  useDialog(actionsPanel, { open: mobilePanel === 'actions' && !loading && !!recipe, onClose: closePanel, modal: false });
  useDialog(infoPanel, { open: mobilePanel === 'info' && !loading && !!recipe, onClose: closePanel, modal: false });

  // While reading down a pattern its own bar goes up out of sight, and a small push up brings it back (ST-157).
  const barAway = useBarAway(viewerRoot, readMode && !immersive && !loading && Boolean(recipe), `${recipeId}:${viewMode}:${sourceMode}`);

  if (loading) return (
    <div className="viewer-loading">
      <div className="spinner" /><p>{t('loading')}</p>
    </div>
  );

  if (error || !recipe) return (
    <div className="viewer-error">
      <p role="alert">{error ? t('projectActionFailed') : t('patternGone')}</p>
      <button className="btn-back" onClick={onBack}>← {t('backToPatterns')}</button>
    </div>
  );

  const readingToolbar = !readMode && !fullscreen && !textOnly && viewMode !== 'review' ? (
    <RecipeToolbar recipe={recipe} showText={showTextView}
      activeView={viewMode === 'text' ? 'text' : sourceMode || 'original'}
      onSelect={view => {
        const selection = readingViewSelection(view);
        updateViewMode(selection.viewMode);
        if (selection.sourceMode) setSourceMode(selection.sourceMode);
      }}
      onFullscreen={() => updateFullscreen(true)} t={t}
      suspended={!!mobilePanel || toolOpen || mobileImageEditing || editing || repairOpen || cropOpen || adjustOpen || reordering}
    />
  ) : null;

  // Only what came with recorded rights can be remixed; one's own imports are simply edited.
  const remixable = Boolean(recipe.community || recipe.shared_copy || recipe.remix);

  // ── Reading ───────────────────────────────────────────────────────────────
  // The pages as they are, a way back, and one menu for everything else.
  const readPagesExist = Boolean(recipe.has_pdf || recipe.file_type === 'pdf' || (recipe.file_type === 'images' && (recipe.images || []).length > 0));
  // A text is read only when there is one; an empty text belongs to Edit, where it can be written.
  const readSource = (viewMode === 'text' || !readPagesExist) && (hasText || textOnly) ? 'text' : (sourceMode || 'pdf');
  const readSources = [
    ...(recipe.has_pdf || recipe.file_type === 'pdf' ? ['pdf'] : []),
    ...(recipe.file_type === 'images' && (recipe.images || []).length > 0 ? ['images'] : []),
    ...(hasText || textOnly ? ['text'] : []),
  ];
  const readPages = readSource === 'images'
    ? (recipe.images || []).map((file, index) => ({ key: file, src: imageUrl(recipeId, file, imageVersions[file] || recipe.thumbnail_version), alt: fill(t('projectPage'), { n: index + 1 }) }))
    : pdfPages.map((page, index) => ({ key: page, src: pdfPageUrl(recipeId, page), alt: fill(t('projectPage'), { n: index + 1 }) }));
  // The full screen holds only the pages and their own bar. Whatever opens elsewhere (the notes, the details, a dialog,
  // the text in place of the pages) is shown after leaving it, or it would open out of sight (ST-157).
  const leaveReader = () => { readerApi.current?.leave(false); setImmersive(false); };
  const chooseReadSource = (next) => {
    setSourceShown(true);
    if (next === 'text') { leaveReader(); updateViewMode('text'); return; }
    updateViewMode('original');
    setSourceMode(next);
  };
  const showDetails = () => {
    if (window.innerWidth < 900) setMobilePanel(panel => (panel === 'info' ? null : 'info'));
    else setDesktopInfoOpen(open => !open);
  };
  const rememberReadPlace = (at, scrollTop) => {
    readPlace.current = at;
    lastPdfAnchorRef.current = { pageIndex: at.page, offsetRatio: at.offset };
    lastPdfScrollYRef.current = scrollTop;
    saveViewerResume();
  };
  // ST-159: reading first, then the one project action, then sharing in a group of its own; editing, versions,
  // source extraction and chart drafts are in the editor, behind one Edit in My Studio.
  const readMenu = (
    <details className="viewer-action-menu" data-viewer-action-menu ref={readMenuRef} onKeyDown={event => {
      if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); closeMenu(event.currentTarget); event.currentTarget.querySelector('summary')?.focus(); }
    }}>
      <summary className={`viewer-action-btn ${immersive ? '' : 'viewer-action-labelled'}`} aria-label={t('viewerMoreActions')}>
        {immersive ? <MoreHorizontal size={18} /> : <>{t('viewerMoreActions')} <ChevronDown size={16} /></>}
      </summary>
      <div className="viewer-action-menu-list" onClick={event => {
        // After the action itself (its button's own handler has run by now): only what stays inside the full screen
        // keeps it. Not in the capture phase: React would render between the phases, and the menu over the pattern,
        // with the button that was pressed, would be gone before its handler ran.
        const pressed = event.target.closest('button');
        if (immersive && pressed && !pressed.closest('[data-stays-immersive]')) leaveReader();
        if (pressed) {
          // Closed on the next frame, so that a button's own fading has somewhere to end.
          const menu = event.currentTarget.closest('details');
          requestAnimationFrame(() => { closeMenu(menu); menu.querySelector('summary')?.focus({ preventScroll: true }); });
        }
      }}>
        {readSources.length > 1 && (
          <div className="viewer-read-sources" role="group" aria-label={t('recipeSourceView')}>
            {readSources.map(item => (
              <button key={item} className="viewer-action-btn" data-read-source={item} aria-pressed={item === readSource} onClick={() => chooseReadSource(item)}
                data-stays-immersive={item === 'text' ? undefined : ''}>
                {item === 'images' ? <LucideImage size={18} /> : item === 'text' ? <Type size={18} /> : <FileText size={18} />}
                <span>{t(item === 'pdf' ? 'pdfView' : item === 'images' ? 'imagesView' : 'readingTextView')}</span>
              </button>
            ))}
          </div>
        )}
        {readSource !== 'text' && readPages.length > 0 && !immersive && (
          <button className="viewer-action-btn" data-read-full onClick={() => readerApi.current?.enter()} aria-label={t('openFull')}>
            <Maximize2 size={18} /><span>{t('openFull')}</span>
          </button>
        )}
        {immersive && <span data-stays-immersive style={{ display: 'contents' }}><KeepControls t={t} className="viewer-action-btn" /></span>}
        <button className="viewer-action-btn" data-read-info onClick={showDetails} title={t('showInfo')} aria-label={t('showInfo')}>
          <Info size={18} /><span>{t('showInfo')}</span>
        </button>
        <button className="viewer-action-btn" data-read-notes aria-pressed={notesOpen} onClick={() => setNotesOpen(open => !open)} aria-label={t('readNotesLinks')}>
          <StickyNote size={18} /><span>{t('readNotesLinks')}</span>
        </button>
        <button className={`viewer-action-btn ${recipe.favorite ? 'viewer-action-btn--favorite' : ''}`} onClick={toggleFavorite} aria-pressed={!!recipe.favorite} title={t('favorite')} aria-label={t('favorite')}
          data-stays-immersive>
          <Heart size={18} fill={recipe.favorite ? 'currentColor' : 'none'} /><span>{t('favorite')}</span>
        </button>
        <hr className="viewer-action-rule" aria-hidden="true" />
        {/* ST-160: one way in. The chooser opens a project that has this pattern, adds it to another, or starts a new one. */}
        <button className="viewer-action-btn" data-read-project onClick={() => { leaveReader(); setChoosing(true); }} aria-label={t('projectAddTitle')}>
          <FolderPlus size={18} /><span>{t('projectAddTitle')}</span></button>
        <details className="viewer-action-group" data-read-share-group>
          <summary className="viewer-action-btn"><Share2 size={18} /><span>{t('readShareGroup')}</span><ChevronDown size={16} className="viewer-action-group-mark" /></summary>
          <div className="viewer-action-group-list">
            <button className="viewer-action-btn" onClick={() => setSharing(true)} title={t('shareAction')} aria-label={t('shareAction')} data-share-pattern>
              <Share2 size={18} /><span>{t('shareAction')}</span>
            </button>
            <button className="viewer-action-btn" onClick={() => setExporting({ recipe: recipeId })} title={t('exportAction')} aria-label={t('exportAction')} data-export-pattern>
              <Download size={18} /><span>{t('exportAction')}</span>
            </button>
            {remixable && (
              <button className="viewer-action-btn" onClick={() => setRemixing(true)} title={t('remixAction')} aria-label={t('remixAction')} data-remix-pattern>
                <GitFork size={18} /><span>{t('remixAction')}</span>
              </button>
            )}
            <button className="viewer-action-btn" onClick={() => setOffering(true)} title={t('publishAction')} aria-label={t('publishAction')} data-offer-pattern>
              <Send size={18} /><span>{t('publishAction')}</span>
            </button>
          </div>
        </details>
        <hr className="viewer-action-rule" aria-hidden="true" />
        <button className="viewer-action-btn" data-edit-mode onClick={() => { readerApi.current?.leave(); setNotesOpen(false); setMode('edit'); }}
          title={t('patternEditInStudio')} aria-label={t('patternEditInStudio')}>
          <Pencil size={18} /><span>{t('patternEditInStudio')}</span>
        </button>
      </div>
    </details>
  );
  const readHeader = (
    <div className={`viewer-topbar viewer-topbar--read${barAway ? ' viewer-topbar--away' : ''}`} data-read-bar>
      <button className="viewer-back" data-read-back onClick={onBack} aria-label={t('backToPatterns')}>
        <ArrowLeft size={20} /><span>{t('backToPatterns')}</span>
      </button>
      <h2 className="viewer-read-title">{recipe.title}</h2>
      <div className="viewer-actions">{readMenu}</div>
    </div>
  );
  // The private notes go beside whatever is being read: the pages, the text, or a pattern made here (ST-157). ST-161: named
  // Notes and links, for the errata and stitch references kept there (not the project notes, which keep their own name).
  const readNotes = notesOpen && (
    <section className="reading-aside" aria-label={t('readNotesLinks')} data-reading-notes>
      <div className="reading-aside-head">
        <h2>{t('readNotesLinks')}</h2>
        <button type="button" className="viewer-action-btn" onClick={() => setNotesOpen(false)} aria-label={t('close')}><X size={18} /></button>
      </div>
      <PatternNotes recipeId={recipeId} t={t} onClose={() => setNotesOpen(false)} />
    </section>
  );
  const readSourceView = recipe.native_import && !sourceShown ? (
    <NativeImport key={`${recipeId}:${visit.person}:${visit.library}`} recipe={recipe} initial={recipe.native_import}
      onRun={nativeRunChanged} onCharts={() => setChartOpen(true)} onOpenProject={onOpenProject} reading />
  ) : readSource === 'text' ? (
    <TextVersionPanel
      t={t} recipeId={recipeId} language={language} aiEnabled={aiEnabled} textVersion={textVersion}
      setTextVersion={text => { setTextVersion(text); setRecipe(now => ({ ...now, text_state: text.text_state ?? now.text_state })); }}
      loading={textLoading} setLoading={setTextLoading} onTextJobQueued={onTextJobQueued}
      onReviewReady={() => undefined} simple reading
      originalPages={pdfPages} originalImages={recipe.images || []}
      panelRef={textPanelRef} onPanelScroll={handleTextPanelScroll}
    />
  ) : (
      <ReaderSurface
        source={`${recipeId}:${readSource}`} pages={readPages} zoom={zoom} t={t} label={recipe.title}
        at={readPlace.current} onAt={rememberReadPlace} api={readerApi} onImmersive={setImmersive}
        bar={immersive ? readMenu : null}
        onZoom={(next, at) => {
          setZoom(next);
          if (at) { readPlace.current = at; lastPdfAnchorRef.current = { pageIndex: at.page, offsetRatio: at.offset }; }
        }}
      >
        <div className="pdf-convert-prompt">
          {converting ? <><div className="spinner" /><p role="status">{t('convertingPdf')}</p></> : <>
            <p role="status">{t('pdfNotConverted')}</p>
            <button className="btn-primary" onClick={async () => {
              setConverting(true);
              try { setPdfPages((await convertPdf(recipeId)).pages || []); }
              catch (e) { tell(explain(e, t)); }
              finally { setConverting(false); }
            }}>{t('convertPdfBtn')}</button>
          </>}
        </div>
      </ReaderSurface>
  );
  const readContent = (
    <div className={`viewer-read-body ${notesOpen ? 'viewer-read-body--notes' : ''}`}>
      {readSourceView}
      {readNotes}
      {choosing && <ProjectChooser pattern={{ id: recipeId, title: recipe.title }} onClose={() => setChoosing(false)}
        onOpen={projectId => { setChoosing(false); onOpenProject?.(projectId); }}
        onNew={() => { setChoosing(false); window.dispatchEvent(new CustomEvent('knitting-recipe-start-project')); }} />}
    </div>
  );

  return (
    <div ref={viewerRoot} className={`viewer ${readMode ? 'viewer--read' : ''} ${immersive ? 'viewer--immersive' : ''} ${viewMode === 'review' ? 'viewer--review-mode' : ''} ${viewMode === 'review' && reviewSession?.exists ? 'viewer--review-active' : ''} ${mobileImageEditing ? 'viewer--mobile-editing' : ''} ${mobileImagesVisible ? 'viewer--mobile-images-visible' : ''} ${mobilePanel ? 'viewer--mobile-panel-open' : ''} ${toolOpen ? 'viewer--tool-open' : ''} ${desktopInfoOpen ? '' : 'viewer--info-collapsed'}`}>
      <h1 className="unseen">{recipe.title}</h1>
      {readMode ? (!immersive && readHeader) : (
      <div className="viewer-topbar">
        <button className="viewer-back" onClick={onBack}>
          <ArrowLeft size={20} /><span>{t('backToPatterns')}</span>
        </button>
        <div className="viewer-topbar-right">
          {/* ST-159: the editor is part of My Studio, and the way back to reading this pattern is always in sight. */}
          <span className="viewer-studio-place" data-studio-place><FolderHeart size={15} aria-hidden="true" />{t('navStudio')}</span>
          <button className="viewer-action-btn viewer-action-labelled viewer-back-to-reading" data-read-mode data-back-to-reading onClick={() => { setEditing(false); setMode('read'); }}>
            <BookOpen size={18} /><span>{t('patternBackToReading')}</span>
          </button>
          {isRecipeStarted && (
            <div className="recipe-started-badge" title={`${t('recipeStarted')}: ${startedAtLabel || t('projectActive')}`}>
              <CheckCircle2 size={15} />
              <span className="recipe-started-badge-main">{t('recipeStarted')}</span>
              {startedAtLabel && <span className="recipe-started-badge-date">{startedAtLabel}</span>}
            </div>
          )}
          <div className="viewer-actions">
            <button className="viewer-action-btn viewer-action-labelled" data-native-convert onClick={() => void convertNative()} title={t('patternOrganiseSteps')} aria-label={t('patternOrganiseSteps')}>
              <BookOpenCheck size={18} /><span>{t('patternOrganiseSteps')}</span>
            </button>
            <button
              className="viewer-action-btn viewer-action-labelled"
              onClick={onOpenTools}
              title={t('toolbarTitle')}
              aria-label={t('toolbarTitle')}
            >
              <Wrench size={18} /><span>{t('toolbarTitle')}</span>
            </button>
            <details className="viewer-action-menu" data-viewer-action-menu ref={editMenuRef} onKeyDown={event => {
              if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); event.currentTarget.open = false; event.currentTarget.querySelector('summary')?.focus(); }
            }}>
              <summary className="viewer-action-btn viewer-action-labelled">{t('viewerMoreActions')} <ChevronDown size={16} /></summary>
              <div className="viewer-action-menu-list" onClick={event => {
                if (event.target.closest('button')) {
                  const menu = event.currentTarget.closest('details'); menu.open = false; menu.querySelector('summary')?.focus({ preventScroll: true });
                }
              }}>

            <button
              className="viewer-action-btn viewer-info-toggle"
              onClick={() => setDesktopInfoOpen(open => !open)}
              title={desktopInfoOpen ? t('hideInfo') : t('showInfo')}
              aria-label={desktopInfoOpen ? t('hideInfo') : t('showInfo')}
              aria-pressed={!desktopInfoOpen}
            >
              {desktopInfoOpen ? <ChevronRight size={18} /> : <ChevronLeft size={18} />}<span>{t(desktopInfoOpen ? 'hideInfo' : 'showInfo')}</span>
            </button>

            <button className={`viewer-action-btn ${recipe.favorite ? 'viewer-action-btn--favorite' : ''}`} onClick={toggleFavorite} aria-pressed={!!recipe.favorite} title={t('favorite')} aria-label={t('favorite')}>
              <Heart size={18} fill={recipe.favorite ? 'currentColor' : 'none'} /><span>{t('favorite')}</span>
            </button>
            <button className="viewer-action-btn" onClick={() => setHistoryOpen(true)} title={t('historyTitle')} aria-label={t('historyTitle')}>
              <History size={18} /><span>{t('historyTitle')}</span>
            </button>

            <button className="viewer-action-btn" onClick={() => setExtractOpen(true)} title={t('extractAction')} aria-label={t('extractAction')}>
              <ScanText size={18} /><span>{t('extractAction')}</span>
            </button>
            <button className="viewer-action-btn" onClick={() => setChartOpen(true)} title={t('chartAction')} aria-label={t('chartAction')} data-read-chart>
              <LayoutGrid size={18} /><span>{t('chartAction')}</span>
            </button>
            <button className="viewer-action-btn" onClick={() => setExporting({ recipe: recipeId })} title={t('exportAction')} aria-label={t('exportAction')}>
              <Download size={18} /><span>{t('exportAction')}</span>
            </button>
            <button className="viewer-action-btn" onClick={() => setSharing(true)} title={t('shareAction')} aria-label={t('shareAction')} data-share-pattern>
              <Share2 size={18} /><span>{t('shareAction')}</span>
            </button>
            {remixable && (
              <button className="viewer-action-btn" onClick={() => setRemixing(true)} title={t('remixAction')} aria-label={t('remixAction')} data-remix-pattern>
                <GitFork size={18} /><span>{t('remixAction')}</span>
              </button>
            )}
            <button className="viewer-action-btn" onClick={() => setOffering(true)} title={t('publishAction')} aria-label={t('publishAction')} data-offer-pattern>
              <Send size={18} /><span>{t('publishAction')}</span>
            </button>
            <button className="viewer-action-btn" onClick={() => setEditing(true)} title={t('editRecipe')} aria-label={t('editRecipe')}>
              <Pencil size={18} /><span>{t('editRecipe')}</span>
            </button>
            <button className="viewer-action-btn danger" onClick={handleDelete} title={t('deleteRecipe')} aria-label={t('deleteRecipe')}>
              <Trash2 size={18} /><span>{t('deleteRecipe')}</span>
            </button>
              </div>
            </details>
          </div>
        </div>
      </div>
      )}

      {!readMode && (recipe.native_import||['pdf','images'].includes(recipe.file_type)) && <div className="viewer-mode-tabs viewer-native-tabs" role="group" aria-label={t('recipeViewTabs')}>
        {!textOnly&&<button type="button" className={`viewer-mode-tab ${sourceShown&&viewMode==='original' ? 'active' : ''}`} aria-pressed={sourceShown&&viewMode==='original'} data-native-source onClick={() => {setSourceShown(true);updateViewMode('original');}}>{t('patternReadOriginal')}</button>}
        <button type="button" className={`viewer-mode-tab ${sourceShown&&viewMode==='text' ? 'active' : ''}`} aria-pressed={sourceShown&&viewMode==='text'} data-editable-copy onClick={() => {setSourceShown(true);setDesktopInfoOpen(false);updateViewMode('text');}}>{t('patternEditableCopy')}</button>
        {/* ST-173: from the original or the editable copy, approved steps are one press away again (lost in 29026f0). */}
        {!sourceShown ? <span className="viewer-mode-tab active" data-native-primary>{t('patternSteps')}</span>
          : recipe.native_import?.state === 'approved' && <button type="button" className="viewer-mode-tab" aria-pressed={false} data-native-primary onClick={() => setSourceShown(false)}>{t('patternSteps')}</button>}
      </div>}
      {!readMode && showTabs && !['pdf','images'].includes(recipe.file_type) && (!recipe.native_import || sourceShown) && <div className="viewer-mode-tabs" role="tablist" aria-label={t('recipeViewTabs')}>
        <button
          className={`viewer-mode-tab ${viewMode === 'original' ? 'active' : ''}`}
          onClick={() => updateViewMode('original')}
          role="tab"
          aria-selected={viewMode === 'original'}
        >
          <LucideImage size={16} />
          <span>{t('originalView')}</span>
        </button>
        <button
          className={`viewer-mode-tab ${viewMode === 'text' ? 'active' : ''}`}
          onClick={() => updateViewMode('text')}
          role="tab"
          aria-selected={viewMode === 'text'}
        >
          <FileText size={16} />
          <span>{t('textVersion')}</span>
        </button>
        {aiEnabled && <button
          className={`viewer-mode-tab viewer-mode-tab--review ${viewMode === 'review' ? 'active' : ''}`}
          onClick={() => updateViewMode('review')}
          role="tab"
          aria-selected={viewMode === 'review'}
        >
          <CheckCircle2 size={16} />
          <span>{t('reviewText')}</span>
        </button>}
      </div>}

      {!readMode && (!recipe.native_import || sourceShown) && viewMode === 'original' && recipe.file_type === 'images' && recipe.has_pdf && recipe.has_images && (
        <div className="viewer-source-tabs" role="group" aria-label={t('recipeSourceView')}>
          <button
            className={sourceMode === 'pdf' ? 'active' : ''}
            onClick={() => setSourceMode('pdf')}
            aria-pressed={sourceMode === 'pdf'}
          >
            <FileText size={15} /> {t('pdfView')}
          </button>
          <button
            className={sourceMode === 'images' ? 'active' : ''}
            onClick={() => setSourceMode('images')}
            aria-pressed={sourceMode === 'images'}
          >
            <LucideImage size={15} /> {t('imagesView')}
          </button>
        </div>
      )}

      <div className="viewer-body">
        <div className="viewer-content">
          {readMode ? readContent : recipe.native_import && !sourceShown ? <NativeImport key={`${recipeId}:${visit.person}:${visit.library}`} recipe={recipe} initial={recipe.native_import}
            onRun={nativeRunChanged} onCharts={() => setChartOpen(true)} onOpenProject={onOpenProject} /> : viewMode === 'text' ? (
            <TextVersionPanel
              t={t}
              recipeId={recipeId}
              language={language}
              aiEnabled={aiEnabled}
              textVersion={textVersion}
              setTextVersion={text => { setTextVersion(text); setRecipe(now => ({ ...now, text_state: text.text_state ?? now.text_state })); }}
              loading={textLoading}
              setLoading={setTextLoading}
              onTextJobQueued={onTextJobQueued}
              onReviewReady={(session) => {
                setReviewSession(session);
                updateViewMode('review');
              }}
              readingToolbar={readingToolbar}
              simple
              onOrganise={() => void convertNative()}
              originalPages={pdfPages}
              originalImages={recipe.images||[]}
              panelRef={textPanelRef}
              onPanelScroll={handleTextPanelScroll}
            />
          ) : viewMode === 'review' ? (
            <ReviewSessionPanel
              t={t}
              recipe={recipe}
              recipeId={recipeId}
              language={language}
              session={reviewSession}
              setSession={setReviewSession}
              loading={reviewLoading}
              setLoading={setReviewLoading}
              onTextJobQueued={onTextJobQueued}
              onCompleted={(textVersionResult) => {
                setTextVersion(textVersionResult || null);
                updateViewMode('text');
                onTextJobQueued?.();
              }}
            />
          ) : sourceMode === 'pdf' && (recipe.has_pdf || recipe.file_type === 'pdf') ? (
            <div className={`pdf-container ${fullscreen ? 'pdf-fullscreen' : ''}`}>
              <div className="pdf-controls">
                <button className="pdf-open-btn" onClick={() => updateFullscreen(value => !value)}>
                  <Maximize2 size={18} />
                  <span>{fullscreen ? t('exitFullscreen') : t('openFull')}</span>
                </button>
                {fullscreen && (
                  <button className="pdf-exit-btn" onClick={() => updateFullscreen(false)} aria-label={t('exitFullscreen')}>
                    <X size={18} />
                  </button>
                )}
                {/* Download original PDF */}
                <a href={pdfUrl(recipeId)} download className="pdf-download-btn">
                  ↓ PDF
                </a>
                {recipe.file_type === 'images' && (recipe.images || []).length > 0 && (
                  <button className="pdf-repair-btn" onClick={() => setRepairOpen(true)}>
                    <Wrench size={16} />
                    <span>{t('repairPdf')}</span>
                  </button>
                )}
              </div>

              <div className="pdf-reading-zoom" role="group" aria-label={t('imageControls')} data-pdf-zoom>
                <button type="button" aria-label={t('projectZoomOut')} disabled={zoom<=.5} onClick={()=>setZoom(value=>Math.max(.5,value-.5))}><ZoomOut size={18}/></button>
                <button type="button" onClick={()=>setZoom(1)}>{t('nativeFigureFit')}</button>
                <button type="button" aria-label={t('projectZoomIn')} disabled={zoom>=4} onClick={()=>setZoom(value=>Math.min(4,value+.5))}><ZoomIn size={18}/></button>
              </div>

              <div className="pdf-pages-wrap" data-recipe-scroll ref={pdfPagesRef} onScroll={handlePdfPanelScroll}>
                {readingToolbar}
                {pdfPages.length > 0 ? (
                  // Render each page as an annotatable image
                  pdfPages.map((page, i) => (
                    <div key={page} className="pdf-page-block" style={{width:`${zoom*100}%`}}>
                      <div className="pdf-page-number">
                        {t('pdfPage')} {i + 1}
                        <button
                          className={`set-cover-btn ${thumbSet === page ? 'set-cover-btn--done' : ''}`}
                          onClick={() => handleSetThumbnail('pdf_page', page)}
                        >
                          <LucideImage size={13} />
                          <span>{t(thumbSet === page ? 'coverSet' : 'setCover')}</span>
                        </button>
                      </div>
                      <ImageAnnotationCanvas
                        recipeId={recipeId}
                        pageKey={page}
                        src={pdfPageUrl(recipeId, page)}
                      />
                    </div>
                  ))
                ) : (
                  // Pages not generated yet — show convert button or spinner
                  <div className="pdf-convert-prompt">
                    {converting ? (
                      <div className="pdf-converting">
                        <div className="spinner" />
                        <p>{t('convertingPdf')}</p>
                      </div>
                    ) : (
                      <>
                        <p>{t('pdfNotConverted')}</p>
                        <button className="btn-primary" onClick={async () => {
                          setConverting(true);
                          try {
                            const d = await convertPdf(recipeId);
                            setPdfPages(d.pages || []);
                          } catch (e) { tell(explain(e, t)); }
                          finally { setConverting(false); }
                        }}>
                          {t('convertPdfBtn')}
                        </button>
                        <p className="pdf-convert-note">{t('pdfConvertNote')}</p>
                      </>
                    )}
                  </div>
                )}
              </div>
            </div>
          ) : (
            <div className={`image-viewer ${fullscreen ? 'fullscreen' : ''}`}
              onTouchStart={handleTouchStart} onTouchEnd={handleTouchEnd}>
              {fullscreen && (
                <button
                  className="fullscreen-exit-btn"
                  onClick={() => updateFullscreen(false)}
                  aria-label={t('exitFullscreen')}
                >
                  <ArrowLeft size={19} />
                  <span>{t('exitFullscreen')}</span>
                </button>
              )}
              {readingToolbar}
              <div className="image-viewer-main">
                {recipe.images.length > 0 ? (
                  <ImageAnnotationCanvas
                    recipeId={recipeId}
                    pageKey={recipe.images[imageIndex]}
                    src={imageUrl(recipeId, recipe.images[imageIndex], imageVersions[recipe.images[imageIndex]] || recipe.thumbnail_version)}
                    zoom={zoom}
                    fitToContainer
                  />
                ) : (
                  <div className="image-placeholder">{t('noImages')}</div>
                )}
              </div>

              {recipe.images.length > 1 && (
                <>
                  <button className="image-nav prev" onClick={() => setImageIndex(i => Math.max(0, i-1))}
                    disabled={imageIndex === 0} aria-label={t('previousPage')}><ChevronLeft size={28} /></button>
                  <button className="image-nav next" onClick={() => setImageIndex(i => Math.min(recipe.images.length-1, i+1))}
                    disabled={imageIndex === recipe.images.length-1} aria-label={t('nextPage')}><ChevronRight size={28} /></button>
                </>
              )}

              {/* ── Controls toggle handle ── */}
              <button
                className="controls-toggle"
                onClick={() => setControlsOpen(o => !o)}
                aria-label={t('imageControls')} aria-expanded={controlsOpen}
              >
                <span className="controls-toggle-track" />
                {controlsOpen ? <ChevronDown size={13} /> : <ChevronUp size={13} />}
              </button>

              {/* ── Collapsible controls panel ── */}
              <div className={`image-controls-wrap ${controlsOpen ? 'controls-open' : ''}`}>
                <div className="image-controls">
                  <button onClick={() => setZoom(z => Math.max(0.5, z-0.25))} aria-label={t('projectZoomOut')}><ZoomOut size={16} /></button>
                  <button onClick={() => setZoom(1)}>{t('resetZoom')}</button>
                  <button onClick={() => setZoom(z => Math.min(4, z+0.25))} aria-label={t('projectZoomIn')}><ZoomIn size={16} /></button>
                  <button onClick={() => updateFullscreen(value => !value)} aria-label={fullscreen ? t('exitFullscreen') : t('openFull')}><Maximize2 size={16} /></button>
                  {fullscreen && <button onClick={() => updateFullscreen(false)} aria-label={t('exitFullscreen')}><X size={16} /></button>}
                  {recipe.images.length > 0 && (
                    <>
                      <button onClick={() => handleRotate('ccw')} title={t('rotateCCW')} aria-label={t('rotateCCW')}>
                        <RotateCcw size={15} />
                      </button>
                      <button onClick={() => handleRotate('cw')} title={t('rotateCW')} aria-label={t('rotateCW')}>
                        <RotateCw size={15} />
                      </button>
                      <button onClick={() => setCropOpen(true)} title={t('cropImage')}>
                        <Scissors size={14} />
                        <span>{t('cropImage')}</span>
                      </button>
                      <button onClick={() => setAdjustOpen(true)} title={t('adjustImage')}>
                        <SlidersHorizontal size={14} />
                        <span>{t('adjustImage')}</span>
                      </button>
                      <button
                        className={`set-cover-btn ${thumbSet === recipe.images[imageIndex] ? 'set-cover-btn--done' : ''}`}
                        onClick={() => handleSetThumbnail('image', recipe.images[imageIndex])}
                      >
                        <LucideImage size={14} />
                        <span>{t(thumbSet === recipe.images[imageIndex] ? 'coverSet' : 'setCover')}</span>
                      </button>
                      <button
                        className="delete-image-btn"
                        onClick={handleDeleteImage}
                        title={t('deleteImage')}
                      >
                        <Trash2 size={14} />
                        <span>{t('deleteImage')}</span>
                      </button>
                    </>
                  )}
                  {recipe.images.length > 1 && (
                    <button
                      className="reorder-trigger-btn"
                      onClick={() => setReordering(true)}
                      title={t('reorderImages')}
                    >
                      <GripVertical size={14} />
                      <span>{t('reorderImages')}</span>
                    </button>
                  )}
                  {/* ── Add images to this recipe ── */}
                  <button
                    className="add-images-btn"
                    onClick={() => addImagesInputRef.current?.click()}
                    title={t('addImages')}
                    disabled={addingImages}
                  >
                    <ImagePlus size={14} />
                    <span>{addingImages ? t('addingImages') : t('addImages')}</span>
                  </button>
                  {(!recipe.has_pdf || recipe.pdf_generated) && (
                    <button
                      className="convert-images-pdf-btn"
                      onClick={handleConvertImagesToPdf}
                      title={recipe.pdf_generated ? t('rebuildPdf') : t('convertImagesToPdf')}
                      disabled={convertingImages || recipe.images.length === 0}
                    >
                      <FileText size={14} />
                      <span>{convertingImages ? t('creatingPdf') : (recipe.pdf_generated ? t('rebuildPdf') : t('convertImagesToPdf'))}</span>
                    </button>
                  )}
                  <input
                    ref={addImagesInputRef}
                    type="file"
                    accept="image/jpeg,image/png,image/webp"
                    multiple
                    style={{ display: 'none' }}
                    onChange={handleAddImages}
                  />
                </div>
              </div>

              {recipe.images.length > 1 && (
                <div className="image-indicator">
                  <span>{imageIndex + 1} / {recipe.images.length}</span>
                </div>
              )}

              {recipe.images.length > 1 && (
                <div className="image-strip">
                  {recipe.images.map((img, i) => (
                    <button key={img} className={`strip-thumb ${i === imageIndex ? 'active' : ''}`}
                      onClick={() => setImageIndex(i)}>
                      <img src={imageUrl(recipeId, img, imageVersions[img] || recipe.thumbnail_version)} alt={`${t('pdfPage')} ${i+1}`} loading="lazy" />
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>

        <aside className={`viewer-sidebar ${sidebarOpen ? 'sidebar-open' : ''}`}>
          {/* Mobile toggle handle */}
          <button
            className="sidebar-mobile-toggle"
            onClick={() => setSidebarOpen(o => !o)}
            aria-expanded={sidebarOpen}
          >
            <span className="sidebar-toggle-label">
              {sidebarOpen ? t('hideInfo') : t('showInfo')}
            </span>
            {sidebarOpen ? <ChevronDown size={16} /> : <ChevronUp size={16} />}
          </button>

          {/* Sidebar content — always visible on desktop, hidden on mobile (replaced by mobile tab bar) */}
          <div className="sidebar-content">
            <SidebarInfoContent
              recipe={recipe}
              recipeId={recipeId}
              thumbCacheBust={thumbCacheBust}
              thumbSet={thumbSet}
              onUpdated={setRecipe}
              onOpenProject={onOpenProject}
              onWrite={startWriting}
            />
          </div>{/* end sidebar-content */}
        </aside>
      </div>

      {exporting && (
        <ExportDialog subject={exporting} terms={!!recipe.community} title={recipe.title} kind={recipe.file_type}
          hasText={exporting.hasText ?? hasText} onClose={() => setExporting(null)} />
      )}
      {sharing && (
        <ShareDialog kind="pattern" id={recipeId} title={recipe.title} onClose={() => setSharing(false)}
          fixedBasis={recipe.community ? 'community' : recipe.shared_copy ? 'shared_copy' : recipe.remix ? 'remix' : undefined} />
      )}
      {remixing && (
        <RemixDialog source={{ recipe: recipeId }} title={recipe.title} onClose={() => setRemixing(false)}
          onOpen={made => { setRemixing(false); onOpenRecipe?.(made); }} />
      )}
      {offering && <SubmitDialog recipe={recipeId} title={recipe.title} onClose={() => setOffering(false)} />}
      {extractOpen && <ExtractionDialog recipe={recipe} onClose={() => setExtractOpen(false)} onOpenProject={onOpenProject} />}
      {chartOpen && <ChartDialog recipe={recipe} onClose={() => setChartOpen(false)} onOpenProject={onOpenProject} />}
      {historyOpen && !exporting && (
        <HistoryDialog recipe={recipe} onClose={() => setHistoryOpen(false)}
          onExport={revision => setExporting({ recipe: recipeId, revision: revision.id, hasText: !!revision.has_text || recipe.file_type === 'pdf' && hasText })} />
      )}

      {editing && (
        <EditModal t={t} recipe={recipe}
          onClose={() => setEditing(false)}
          onSaved={(updated) => { setRecipe(updated); setEditing(false); }} />
      )}

      {reordering && (
        <ReorderModal
          t={t}
          recipeId={recipeId}
          images={recipe.images}
          onClose={() => setReordering(false)}
          onSaved={(newOrder, result) => {
            setRecipe(r => ({ ...r, images: newOrder }));
            applyPdfInvalidation(result);
            setImageIndex(0);
            setReordering(false);
          }}
        />
      )}

      {/* ── Perspective crop modal ── */}
      {cropOpen && recipe?.file_type === 'images' && recipe.images.length > 0 && (
        <CropModal
          t={t}
          recipeId={recipeId}
          filename={recipe.images[imageIndex]}
          imageVersion={imageVersions[recipe.images[imageIndex]]}
          onClose={() => setCropOpen(false)}
          onCrop={handleCrop}
        />
      )}

      {adjustOpen && recipe?.file_type === 'images' && recipe.images.length > 0 && (
        <ImageAdjustPanel
          t={t}
          imageSrc={imageUrl(recipeId, recipe.images[imageIndex], imageVersions[recipe.images[imageIndex]] || recipe.thumbnail_version)}
          onClose={() => setAdjustOpen(false)}
          onApply={handleAdjust}
          onRestore={handleRestoreOriginal}
        />
      )}

      {repairOpen && recipe?.file_type === 'images' && (recipe.images || []).length > 0 && (
        <RepairPdfModal
          t={t}
          recipeId={recipeId}
          recipe={recipe}
          onClose={handleRepairClose}
          onConverted={(result) => { applyConversionResult(result); setRepairOpen(false); }}
        />
      )}

      {!toolOpen && mobilePanel !== 'info' && (
        <ProjectStatus
          recipe={recipe}
          onUpdated={setRecipe}
          onOpenProject={onOpenProject}
          enableExternalControls
          controlsOnly
        />
      )}

      {/* ── Mobile Info panel ── */}
      <div
        ref={infoPanel} role="dialog" aria-label={t('mobileTabInfo')} tabIndex={-1} inert={mobilePanel === 'info' ? undefined : ''}
        className={`mobile-panel mobile-panel--info ${mobilePanel === 'info' ? 'mobile-panel--open' : ''}`}
        style={{ '--panel-drag-y': `${panelDragY}px` }}
      >
        <button
          className="mobile-panel-handle"
          onClick={() => setMobilePanel(null)}
          onPointerDown={beginPanelDrag}
          onPointerMove={movePanelDrag}
          onPointerUp={endPanelDrag}
          onPointerCancel={endPanelDrag}
          aria-label={t('close')}
        >
          <span className="mobile-panel-pill" />
        </button>
        <div className="mobile-panel-body">
          {recipe && (
            <SidebarInfoContent
              recipe={recipe}
              recipeId={recipeId}
              thumbCacheBust={thumbCacheBust}
              thumbSet={thumbSet}
              onUpdated={setRecipe}
              onOpenProject={onOpenProject}
              showCover={false}
              onWrite={startWriting}
              // Exactly one answer to Start project: this one while it is open, or while the tools hide the bar's own
              // project controls; otherwise those controls answer, and this closed, inert panel stays out (ST-157).
              enableExternalProjectControls={mobilePanel === 'info' || toolOpen}
            />
          )}
        </div>
      </div>

      {/* ── Mobile Actions panel ── */}
      <div
        ref={actionsPanel} role="dialog" aria-label={t('recipeActions')} tabIndex={-1} inert={mobilePanel === 'actions' ? undefined : ''}
        className={`mobile-panel mobile-panel--actions ${mobilePanel === 'actions' ? 'mobile-panel--open' : ''}`}
        style={{ '--panel-drag-y': `${panelDragY}px` }}
      >
        <button
          className="mobile-panel-handle"
          onClick={() => setMobilePanel(null)}
          onPointerDown={beginPanelDrag}
          onPointerMove={movePanelDrag}
          onPointerUp={endPanelDrag}
          onPointerCancel={endPanelDrag}
          aria-label={t('close')}
        >
          <span className="mobile-panel-pill" />
        </button>
        <div className="mobile-panel-body">
          <div className="mobile-actions-section">
            <span className="mobile-actions-heading">{t('recipeActions') || 'Actions'}</span>
            <div className="mobile-action-list">
              <button
                className="mobile-action-row"
                onClick={() => { setMobilePanel('info'); }}
              >
                <Info size={19} />
                <span>{t('mobileTabInfo') || 'Info'}</span>
              </button>
              {!readMode && (
                <button className="mobile-action-row" data-read-mode-row onClick={() => { setMobilePanel(null); setMode('read'); }}>
                  <BookOpen size={19} />
                  <span>{t('patternReadMode')}</span>
                </button>
              )}
              {!readMode && aiEnabled && <button
                className="mobile-action-row"
                onClick={() => { updateViewMode('review'); setMobilePanel(null); }}
              >
                <CheckCircle2 size={19} />
                <span>{t('reviewOcrText') || t('reviewText') || 'Review AI scan'}</span>
              </button>}
              <button className="mobile-action-row" aria-pressed={!!recipe.favorite} onClick={toggleFavorite}>
                <Heart size={19} fill={recipe.favorite ? 'currentColor' : 'none'} />
                <span>{t('favorite')}</span>
              </button>
              <button className="mobile-action-row" onClick={() => { setHistoryOpen(true); setMobilePanel(null); }}>
                <History size={19} />
                <span>{t('historyTitle')}</span>
              </button>
              {!readMode && <button className="mobile-action-row" data-native-convert onClick={() => { void convertNative(); setMobilePanel(null); }}>
                <BookOpenCheck size={19} />
                <span>{t('patternOrganiseSteps')}</span>
              </button>}
              <button className="mobile-action-row" onClick={() => { setExtractOpen(true); setMobilePanel(null); }}>
                <ScanText size={19} />
                <span>{t('extractAction')}</span>
              </button>
              <button className="mobile-action-row" onClick={() => { setChartOpen(true); setMobilePanel(null); }}>
                <LayoutGrid size={19} />
                <span>{t('chartAction')}</span>
              </button>
              <button className="mobile-action-row" onClick={() => { setExporting({ recipe: recipeId }); setMobilePanel(null); }}>
                <Download size={19} />
                <span>{t('exportAction')}</span>
              </button>
              <button className="mobile-action-row" onClick={() => { setSharing(true); setMobilePanel(null); }}>
                <Share2 size={19} />
                <span>{t('shareAction')}</span>
              </button>
              {remixable && (
                <button className="mobile-action-row" onClick={() => { setRemixing(true); setMobilePanel(null); }}>
                  <GitFork size={19} />
                  <span>{t('remixAction')}</span>
                </button>
              )}
              <button className="mobile-action-row" onClick={() => { setOffering(true); setMobilePanel(null); }}>
                <Send size={19} />
                <span>{t('publishAction')}</span>
              </button>
              {!readMode && recipe.file_type === 'images' && recipe.has_pdf && recipe.images?.length > 0 && (
                <button className="mobile-action-row" onClick={() => { setRepairOpen(true); setMobilePanel(null); }}>
                  <Wrench size={19} /><span>{t('repairPdf')}</span>
                </button>
              )}
              <button className="mobile-action-row" onClick={() => { setEditing(true); setMobilePanel(null); }}>
                <Pencil size={19} />
                <span>{t('editRecipe')}</span>
              </button>
              <button className="mobile-action-row mobile-action-row--danger" onClick={() => { setMobilePanel(null); handleDelete(); }}>
                <Trash2 size={19} />
                <span>{t('deleteRecipe')}</span>
              </button>
            </div>
          </div>

          {!readMode && recipe.file_type === 'images' && (
            <div className="mobile-actions-section">
              <span className="mobile-actions-heading">{t('mobileTabImages') || 'Images'}</span>
              <div className="mobile-action-list">
                <button
                  className="mobile-action-row"
                  onClick={() => {
                    setMobilePanel(null);
                    setMobileImageEditing(true);
                  }}
                >
                  <LucideImage size={19} />
                  <span>{t('editImagesTitle') || 'Edit images'}</span>
                </button>
                {(!recipe.has_pdf || recipe.pdf_generated) && (
                  <button
                    className="mobile-action-row"
                    onClick={handleConvertImagesToPdf}
                    disabled={convertingImages || recipe.images.length === 0}
                  >
                    <FileText size={19} />
                    <span>{convertingImages ? t('creatingPdf') : (recipe.pdf_generated ? t('rebuildPdf') : t('convertImagesToPdf'))}</span>
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {!readMode && recipe.file_type === 'images' && sourceMode === 'images' && (
        <>
          {recipe.images.length > 1 && mobileImagesVisible && !mobileImageEditing && !fullscreen && (
            <div
              className="mobile-quick-strip mobile-quick-strip--bottom"
              role="group" aria-label={t('mobileTabImages')}
            >
              {recipe.images.map((img, i) => (
                <button
                  key={img}
                  className={`mobile-quick-thumb ${i === imageIndex ? 'active' : ''}`}
                  onClick={(event) => handleMobileThumbClick(i, event)}
                  aria-label={fill(t('projectPage'), { n: i + 1 })} aria-pressed={i === imageIndex}
                >
                  <img src={imageUrl(recipeId, img, imageVersions[img] || recipe.thumbnail_version)} alt="" loading="lazy" />
                </button>
              ))}
            </div>
          )}

          <div inert={mobileImageEditing ? undefined : ''} className={`mobile-edit-tray ${mobileImageEditing ? 'mobile-edit-tray--open' : ''}`}>
            <div className="mobile-edit-tray-top">
              <span className="mobile-edit-tray-title">{t('editImagesTitle') || 'Edit images'}</span>
              <button className="mobile-edit-tray-done" onClick={() => setMobileImageEditing(false)}>
                {t('done') || 'Done'}
              </button>
            </div>
            {recipe.images.length > 1 && (
              <div className="mobile-edit-strip">
                {recipe.images.map((img, i) => (
                  <button
                    key={img}
                    className={`mobile-edit-thumb ${i === imageIndex ? 'active' : ''}`}
                    onClick={() => setImageIndex(i)}
                    aria-label={fill(t('projectPage'), { n: i + 1 })} aria-pressed={i === imageIndex}
                  >
                    <img src={imageUrl(recipeId, img, imageVersions[img] || recipe.thumbnail_version)} alt="" loading="lazy" />
                  </button>
                ))}
              </div>
            )}
            <div className="mobile-edit-actions">
              <button onClick={() => setZoom(z => Math.max(0.5, z - 0.25))} aria-label={t('projectZoomOut')} title={t('projectZoomOut')}>
                <ZoomOut size={18} />
              </button>
              <button onClick={() => setZoom(1)} aria-label={t('resetZoom') || 'Reset'} title={t('resetZoom') || 'Reset'}>
                <span>1x</span>
              </button>
              <button onClick={() => setZoom(z => Math.min(4, z + 0.25))} aria-label={t('projectZoomIn')} title={t('projectZoomIn')}>
                <ZoomIn size={18} />
              </button>
              <button onClick={() => updateFullscreen(value => !value)} aria-label={fullscreen ? t('exitFullscreen') : t('openFull')} title={fullscreen ? t('exitFullscreen') : t('openFull')}>
                <Maximize2 size={18} />
              </button>
              <button onClick={() => handleRotate('ccw')} disabled={recipe.images.length === 0} aria-label={t('rotateCCW')} title={t('rotateCCW')}>
                <RotateCcw size={18} />
              </button>
              <button onClick={() => handleRotate('cw')} disabled={recipe.images.length === 0} aria-label={t('rotateCW')} title={t('rotateCW')}>
                <RotateCw size={18} />
              </button>
              <button onClick={() => { setCropOpen(true); setMobileImageEditing(false); }} disabled={recipe.images.length === 0} aria-label={t('cropImage')} title={t('cropImage')}>
                <Scissors size={18} />
              </button>
              <button onClick={() => { setAdjustOpen(true); setMobileImageEditing(false); }} disabled={recipe.images.length === 0} aria-label={t('adjustImage')} title={t('adjustImage')}>
                <SlidersHorizontal size={18} />
              </button>
              <button onClick={() => handleSetThumbnail('image', recipe.images[imageIndex])} disabled={recipe.images.length === 0} aria-label={t('setCover')} title={t('setCover')}>
                <LucideImage size={18} />
              </button>
              {recipe.images.length > 1 && (
                <button onClick={() => { setReordering(true); setMobileImageEditing(false); }} aria-label={t('reorderImages')} title={t('reorderImages')}>
                  <GripVertical size={18} />
                </button>
              )}
              <button onClick={() => addImagesInputRef.current?.click()} disabled={addingImages} aria-label={addingImages ? t('addingImages') : t('addImages')} title={addingImages ? t('addingImages') : t('addImages')}>
                <ImagePlus size={18} />
              </button>
              <button className="mobile-edit-action--danger" onClick={() => { setMobileImageEditing(false); handleDeleteImage(); }} disabled={recipe.images.length === 0} aria-label={t('deleteImage')} title={t('deleteImage')}>
                <Trash2 size={18} />
              </button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

function cleanReviewDraftText(text) {
  return String(text || '')
    .replace(/^```(?:markdown|md|text)?\s*/i, '')
    .replace(/\s*```$/i, '')
    .trim();
}

function ReviewSessionPanel({ t, recipe, recipeId, language, session, setSession, loading, setLoading, onTextJobQueued, onCompleted }) {
  const { visit } = useApp();
  const { ask } = useQuestions();
  const [pageIndex, setPageIndex] = useState(0);
  const [draft, setDraft] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [assetMode, setAssetMode] = useState(null);
  const [mobileSplit, setMobileSplit] = useState(50);
  const [mobileImageZoom, setMobileImageZoom] = useState(1);
  const reviewBodyRef = useRef(null);

  const pages = session?.pages || [];
  const page = pages[Math.min(pageIndex, Math.max(0, pages.length - 1))];
  const sourceText = page?.source_text || page?.ocr_text || '';

  useEffect(() => {
    if (!page) { setDraft(''); return; }
    setDraft(cleanReviewDraftText(page.reviewed_text || page.source_text || page.ocr_text || ''));
  }, [page?.id]);

  const pageSrc = page ? reviewPageImageSrc(recipe, recipeId, page.page_key) : '';
  const resetToRaw = () => setDraft(cleanReviewDraftText(sourceText));

  const goPreviousPage = () => setPageIndex(i => Math.max(0, i - 1));
  const goNextPage = () => setPageIndex(i => Math.min(pages.length - 1, i + 1));

  const updateMobileSplit = (clientY) => {
    const body = reviewBodyRef.current;
    if (!body) return;
    const rect = body.getBoundingClientRect();
    const raw = ((clientY - rect.top) / rect.height) * 100;
    setMobileSplit(Math.min(100, Math.max(0, raw)));
  };

  const startMobileSplitDrag = (event) => {
    updateMobileSplit(event.clientY);
    event.currentTarget.setPointerCapture?.(event.pointerId);
  };

  const moveMobileSplitDrag = (event) => {
    if (!event.currentTarget.hasPointerCapture?.(event.pointerId)) return;
    updateMobileSplit(event.clientY);
  };

  const queueScan = async () => {
    setLoading(true); setError('');
    try {
      await createTextVersionJob(recipeId, language);
      onTextJobQueued?.();
      setSession({ exists: false, queued: true });
    } catch (e) {
      setError(t('textVersionGenerateError'));
    } finally {
      setLoading(false);
    }
  };

  const savePage = async (status = 'draft', moveNext = false) => {
    if (!session?.id || !page?.id) return null;
    setSaving(true); setError('');
    try {
      const updated = await saveReviewPage(session.id, page.id, draft, status);
      setSession(updated);
      if (moveNext && pageIndex < pages.length - 1) setPageIndex(i => i + 1);
      return updated;
    } catch (e) {
      setError(t('reviewSaveFailed'));
      return null;
    } finally {
      setSaving(false);
    }
  };

  const pause = async () => {
    if (!session?.id) return;
    await savePage('draft');
    if (!isCurrent(visit)) return;
    await pauseReviewSession(session.id).catch(() => {});
    onTextJobQueued?.();
  };

  const cancel = async () => {
    if (!session?.id || !await ask({ text: t('cancelReviewConfirm'), danger: true })) return;
    setSaving(true);
    try {
      await cancelReviewSession(session.id);
      setSession({ exists: false });
      onTextJobQueued?.();
    } catch (e) {
      setError(t('projectActionFailed'));
    } finally {
      setSaving(false);
    }
  };

  const complete = async () => {
    if (!session?.id) return;
    await savePage('accepted');
    if (!isCurrent(visit)) return;
    setSaving(true); setError('');
    try {
      await completeReviewSession(session.id);
      const text = await fetchTextVersion(recipeId).catch(() => null);
      onCompleted?.(text);
    } catch (e) {
      setError(t('projectActionFailed'));
    } finally {
      setSaving(false);
    }
  };

  const approveCurrentPage = async () => {
    if (!session?.id || !page?.id || saving) return;
    if (pageIndex >= pages.length - 1) {
      await complete();
      return;
    }
    await savePage('accepted', true);
  };

  const saveAsset = async (payload) => {
    if (!session?.id || !page?.id) return;
    setSaving(true); setError('');
    try {
      const updated = assetMode === 'legend'
        ? await createReviewLegend(session.id, page.id, payload)
        : await createReviewDiagram(session.id, page.id, payload);
      setSession(updated);
      setAssetMode(null);
    } catch (e) {
      setError(t('projectActionFailed'));
    } finally {
      setSaving(false);
    }
  };

  useEffect(() => {
    const reviewMode = !!session?.exists;
    window.dispatchEvent(new CustomEvent('knitting-recipe-mobile-state', {
      detail: { reviewMode, reviewSaving: saving },
    }));
  }, [session?.exists, saving]);

  useEffect(() => {
    return () => {
      window.dispatchEvent(new CustomEvent('knitting-recipe-mobile-state', {
        detail: { reviewMode: false, reviewSaving: false },
      }));
    };
  }, []);

  useEffect(() => {
    const approve = () => approveCurrentPage();
    const pauseReview = () => pause();
    const cancelReview = () => cancel();
    window.addEventListener('knitting-review-mobile-approve', approve);
    window.addEventListener('knitting-review-mobile-pause', pauseReview);
    window.addEventListener('knitting-review-mobile-cancel', cancelReview);
    return () => {
      window.removeEventListener('knitting-review-mobile-approve', approve);
      window.removeEventListener('knitting-review-mobile-pause', pauseReview);
      window.removeEventListener('knitting-review-mobile-cancel', cancelReview);
    };
  }, [session?.id, page?.id, draft, pageIndex, pages.length, saving]);

  if (loading) {
    return <div className="review-panel review-panel--empty"><div className="spinner" /><p>{t('loading')}</p></div>;
  }

  if (!session?.exists) {
    return (
      <div className="review-panel review-panel--empty">
        <Clock3 size={34} />
        <h2>{session?.queued ? t('reviewQueued') : t('reviewReadyEmpty')}</h2>
        <p>{session?.queued ? t('reviewQueuedHint') : t('reviewStartHint')}</p>
        {error && <p className="status-error">{error}</p>}
        {!session?.queued && (
          <button className="btn-primary btn-icon-label" onClick={queueScan} disabled={saving}>
            <Sparkles size={15} />{t('queueTextVersion') || 'Scan pages'}
          </button>
        )}
      </div>
    );
  }

  return (
    <div className="review-panel">
      <div className="review-topbar">
        <div>
          <h2>{t('reviewText')}</h2>
          <p>{pages.length ? `${pageIndex + 1} / ${pages.length} · ${session.accepted_count || 0} ${t('reviewPagesAccepted')}` : ''}</p>
        </div>
        <div className="review-actions">
          <button className="btn-secondary" onClick={cancel} disabled={saving}>{t('cancel') || 'Cancel'}</button>
          <button className="btn-secondary" onClick={pause} disabled={saving}>{t('doLater')}</button>
          <button className="btn-secondary btn-icon-label" onClick={() => setAssetMode('legend')} disabled={!page || saving}>
            <Scissors size={15} />{t('cropLegend')}
          </button>
          <button className="btn-primary btn-icon-label review-insert-diagram" onClick={() => setAssetMode('diagram')} disabled={!page || saving}>
            <Grid3X3 size={16} />{t('insertDiagram')}
          </button>
        </div>
      </div>
      {error && <p className="status-error">{error}</p>}
      {page && (
        <button
          className="review-mobile-diagram-btn"
          onClick={() => setAssetMode('diagram')}
          disabled={!page || saving}
          aria-label={t('insertDiagram')}
        >
          <Grid3X3 size={16} />
          <span>{t('insertDiagram')}</span>
        </button>
      )}
      {page && (
        <div
          className="review-body"
          ref={reviewBodyRef}
          style={{ '--review-mobile-image-size': `${mobileSplit}%` }}
        >
          <div className="review-page-side">
            <div className="review-page-image-label">
              <span>{pages.length ? `${t('pdfPage') || 'Page'} ${pageIndex + 1} / ${pages.length}` : t('pdfPage') || 'Page'}</span>
              <strong>{page.page_key}</strong>
            </div>
            <div className="review-mobile-zoom-controls" role="group" aria-label={t('imageControls')}>
              <button
                type="button"
                onClick={() => setMobileImageZoom(z => Math.max(0.5, Math.round((z - 0.15) * 100) / 100))}
                disabled={mobileImageZoom <= 0.5}
                aria-label={t('projectZoomOut')}
              >
                <ZoomOut size={16} />
              </button>
              <span>{Math.round(mobileImageZoom * 100)}%</span>
              <button
                type="button"
                onClick={() => setMobileImageZoom(z => Math.min(3, Math.round((z + 0.15) * 100) / 100))}
                disabled={mobileImageZoom >= 3}
                aria-label={t('projectZoomIn')}
              >
                <ZoomIn size={16} />
              </button>
            </div>
            <img
              src={pageSrc}
              alt=""
              style={{ '--review-mobile-image-zoom': mobileImageZoom }}
            />
          </div>
          <div
            className="review-mobile-splitter"
            role="separator"
            aria-orientation="horizontal"
            aria-label={t('resizePanes')}
            onPointerDown={startMobileSplitDrag}
            onPointerMove={moveMobileSplitDrag}
          >
            <span />
          </div>
          <div className="review-text-side" data-recipe-editor-scope>
            <div className="review-page-nav">
              <button className="btn-secondary" data-recipe-leave onClick={goPreviousPage} disabled={pageIndex === 0 || saving}>
                <ChevronLeft size={15} />{t('previousPage')}
              </button>
              <span>{page.page_key}</span>
              <button className="btn-secondary" data-recipe-leave onClick={goNextPage} disabled={pageIndex >= pages.length - 1 || saving}>
                {t('nextPage')}<ChevronRight size={15} />
              </button>
            </div>
            <div className="review-source-pair">
              <details className="review-raw-ocr">
                <summary>
                  <span>{t('rawOcr') || 'AI scan'}</span>
                  <small>{page.page_key}</small>
                </summary>
                <pre>{cleanReviewDraftText(sourceText) || t('noTextDetected') || 'No text detected'}</pre>
              </details>
              <div className="review-suggestion-head">
                <div>
                  <span>{t('aiSuggestion') || 'AI suggestion'}</span>
                  <small>{pages.length ? `${t('pdfPage') || 'Page'} ${pageIndex + 1} / ${pages.length} · ${page.page_key}` : page.page_key}</small>
                </div>
                <button className="btn-secondary" onClick={resetToRaw} disabled={saving || !sourceText}>
                  <RotateCcw size={14} />{t('resetToRawOcr') || 'Reset to AI scan'}
                </button>
              </div>
            </div>
            <div data-recipe-editor-scope>
              <RecipeTextEditor className="review-textarea" value={draft} onChange={setDraft}
                navigationKey={page?.id} dirty={draft !== cleanReviewDraftText(page?.reviewed_text || page?.source_text || page?.ocr_text || '')} />
            </div>
            {(page.diagrams?.length > 0 || page.legends?.length > 0) && (
              <div className="review-assets">
                {page.diagrams?.map(item => <img key={item.id} src={reviewAssetUrl(recipeId, item.image_path)} alt={item.title} />)}
                {page.legends?.map(item => <img key={item.id} src={reviewAssetUrl(recipeId, item.image_path)} alt={item.title} />)}
              </div>
            )}
            <div className="review-bottom-actions">
              <button className="btn-secondary" onClick={() => savePage('draft')} disabled={saving}><Save size={15} />{t('saveChanges')}</button>
              <button className="btn-primary" onClick={() => savePage('accepted', true)} disabled={saving}>
                <CheckCircle2 size={15} />{pageIndex >= pages.length - 1 ? t('acceptPage') : t('acceptNext')}
              </button>
              <button className="btn-primary" onClick={complete} disabled={saving || !pages.length}>
                {t('completeReview')}
              </button>
            </div>
          </div>
        </div>
      )}
      {page && (
        <div className="review-mobile-page-nav" role="group" aria-label={t('pageNavigation')}>
          <button data-recipe-leave onClick={goPreviousPage} disabled={pageIndex === 0 || saving} aria-label={t('previousPage')}>
            <ChevronLeft size={18} />
          </button>
          <span>
            {pages.length ? `${t('pdfPage') || 'Page'} ${pageIndex + 1} / ${pages.length}` : t('pdfPage') || 'Page'}
            {page.page_key ? ` · ${page.page_key}` : ''}
          </span>
          <button data-recipe-leave onClick={goNextPage} disabled={pageIndex >= pages.length - 1 || saving} aria-label={t('nextPage')}>
            <ChevronRight size={18} />
          </button>
        </div>
      )}
      {assetMode && page && (
        <ReviewAssetModal
          t={t}
          mode={assetMode}
          imageSrc={pageSrc}
          onClose={() => setAssetMode(null)}
          onSave={saveAsset}
        />
      )}
    </div>
  );
}

function reviewPageImageSrc(recipe, recipeId, pageKey) {
  if (!recipe || !pageKey) return '';
  return recipe.file_type === 'pdf' ? pdfPageUrl(recipeId, pageKey) : imageUrl(recipeId, pageKey, recipe.thumbnail_version);
}

function ReviewAssetModal({ t, mode, imageSrc, onClose, onSave }) {
  const imgRef = useRef(null);
  const interactionRef = useRef(null);
  const [controlsOpen, setControlsOpen] = useState(() =>
    typeof window !== 'undefined' ? window.innerWidth > 640 : true
  );
  const [natural, setNatural] = useState({ w: 1, h: 1 });
  const [points, setPoints] = useState({
    tl: { x: 20, y: 20 },
    tr: { x: 75, y: 20 },
    br: { x: 75, y: 58 },
    bl: { x: 20, y: 58 },
  });
  const [title, setTitle] = useState(mode === 'legend' ? t('legendDefaultTitle') : t('diagramDefaultTitle'));
  const [cols, setCols] = useState(10);
  const [rows, setRows] = useState(10);
  const [opacity, setOpacity] = useState(0.85);
  const [backgroundBlur, setBackgroundBlur] = useState(0);
  const [gridLineWidth, setGridLineWidth] = useState(1);

  const clampPoint = (point) => ({
    x: Math.max(0, Math.min(100, Number(point.x))),
    y: Math.max(0, Math.min(100, Number(point.y))),
  });

  const dirty = useDirty([title, points, cols, rows, gridLineWidth]);
  const pointOrder = ['tl', 'tr', 'br', 'bl'];
  const bounds = pointOrder.reduce((acc, key) => ({
    minX: Math.min(acc.minX, points[key].x),
    maxX: Math.max(acc.maxX, points[key].x),
    minY: Math.min(acc.minY, points[key].y),
    maxY: Math.max(acc.maxY, points[key].y),
  }), { minX: 100, maxX: 0, minY: 100, maxY: 0 });

  const movePoints = (startPoints, dx, dy) => {
    const minX = Math.min(...pointOrder.map(key => startPoints[key].x));
    const maxX = Math.max(...pointOrder.map(key => startPoints[key].x));
    const minY = Math.min(...pointOrder.map(key => startPoints[key].y));
    const maxY = Math.max(...pointOrder.map(key => startPoints[key].y));
    const safeDx = Math.max(-minX, Math.min(100 - maxX, dx));
    const safeDy = Math.max(-minY, Math.min(100 - maxY, dy));
    setPoints(Object.fromEntries(pointOrder.map(key => [
      key,
      { x: startPoints[key].x + safeDx, y: startPoints[key].y + safeDy },
    ])));
  };

  const updatePoint = (key, point) => {
    setPoints(prev => ({ ...prev, [key]: clampPoint(point) }));
  };

  const pointToPercent = (event) => {
    const rect = imgRef.current?.getBoundingClientRect();
    if (!rect?.width || !rect?.height) return { x: 0, y: 0 };
    return {
      x: ((event.clientX - rect.left) / rect.width) * 100,
      y: ((event.clientY - rect.top) / rect.height) * 100,
    };
  };

  const startInteraction = (event, type, handle = '') => {
    event.preventDefault();
    event.stopPropagation();
    const startPoint = pointToPercent(event);
    const startPoints = JSON.parse(JSON.stringify(points));
    interactionRef.current = { type, handle, startPoint, startPoints };
    event.currentTarget.setPointerCapture?.(event.pointerId);
  };

  const moveInteraction = (event) => {
    const active = interactionRef.current;
    if (!active) return;
    event.preventDefault();
    const point = pointToPercent(event);
    const dx = point.x - active.startPoint.x;
    const dy = point.y - active.startPoint.y;
    if (active.type === 'move') {
      movePoints(active.startPoints, dx, dy);
    } else if (active.type === 'corner') {
      updatePoint(active.handle, {
        x: active.startPoints[active.handle].x + dx,
        y: active.startPoints[active.handle].y + dy,
      });
    }
  };

  const endInteraction = (event) => {
    interactionRef.current = null;
    event.currentTarget.releasePointerCapture?.(event.pointerId);
  };

  const resetSelection = () => {
    setPoints({
      tl: { x: 20, y: 20 },
      tr: { x: 75, y: 20 },
      br: { x: 75, y: 58 },
      bl: { x: 20, y: 58 },
    });
    setOpacity(0.85);
    setBackgroundBlur(0);
    setGridLineWidth(1);
  };

  const adjustCols = (delta) => setCols(value => Math.max(1, Math.min(200, value + delta)));
  const adjustRows = (delta) => setRows(value => Math.max(1, Math.min(200, value + delta)));

  const interpolate = (a, b, t) => ({
    x: a.x + (b.x - a.x) * t,
    y: a.y + (b.y - a.y) * t,
  });

  const pointToPixel = (point) => ({
    x: Math.round(natural.w * point.x / 100),
    y: Math.round(natural.h * point.y / 100),
  });

  const crop = {
    x: Math.round(natural.w * bounds.minX / 100),
    y: Math.round(natural.h * bounds.minY / 100),
    width: Math.round(natural.w * (bounds.maxX - bounds.minX) / 100),
    height: Math.round(natural.h * (bounds.maxY - bounds.minY) / 100),
    points: pointOrder.map(key => pointToPixel(points[key])),
  };

  const save = () => {
    onSave({
      title,
      crop,
      grid_columns: mode === 'diagram' ? cols : 0,
      grid_rows: mode === 'diagram' ? rows : 0,
      rotation: 0,
      grid_line_width: mode === 'diagram' ? gridLineWidth : 1,
    });
  };

  return (
    <Dialog label={mode === 'legend' ? t('cropLegend') : t('insertDiagram')} overlay="review-asset-overlay" className="review-asset-modal" onClose={onClose} dirty={dirty}>
      {close => <>
        <div className="review-asset-head">
          <div>
            <h3>{mode === 'legend' ? t('cropLegend') : t('insertDiagram')}</h3>
            <p>{mode === 'legend' ? t('cropLegendHint') : t('insertDiagramHint')}</p>
          </div>
          <div className="review-asset-head-actions">
            <button
              type="button"
              className={`review-asset-settings-toggle ${controlsOpen ? 'active' : ''}`}
              onClick={() => setControlsOpen(open => !open)}
              aria-label={t('settings')}
              title={t('settings')}
            >
              <SlidersHorizontal size={18} />
            </button>
            <button className="modal-close" onClick={close} aria-label={t('close')}><X size={20} /></button>
          </div>
        </div>
        <div className={`review-asset-body ${controlsOpen ? 'controls-open' : 'controls-closed'}`}>
          <div className="review-asset-preview">
            <div className="review-asset-canvas">
              <img
                ref={imgRef}
                src={imageSrc}
                alt=""
                onLoad={e => setNatural({ w: e.currentTarget.naturalWidth || 1, h: e.currentTarget.naturalHeight || 1 })}
                style={{ filter: mode === 'diagram' && backgroundBlur > 0 ? `blur(${backgroundBlur}px)` : undefined }}
              />
              <div
                className="review-crop-freeform"
                onPointerDown={e => startInteraction(e, 'move')}
                onPointerMove={moveInteraction}
                onPointerUp={endInteraction}
                onPointerCancel={endInteraction}
                style={{
                  opacity,
                }}
              >
                <svg className="review-crop-svg" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
                  <polygon
                    className={mode === 'diagram' ? 'review-crop-polygon review-crop-polygon--grid' : 'review-crop-polygon'}
                    points={pointOrder.map(key => `${points[key].x},${points[key].y}`).join(' ')}
                  />
                  {mode === 'diagram' && Array.from({ length: Math.max(0, cols - 1) }).map((_, index) => {
                    const tValue = (index + 1) / cols;
                    const top = interpolate(points.tl, points.tr, tValue);
                    const bottom = interpolate(points.bl, points.br, tValue);
                    return <line key={`col-${index}`} x1={top.x} y1={top.y} x2={bottom.x} y2={bottom.y} />;
                  })}
                  {mode === 'diagram' && Array.from({ length: Math.max(0, rows - 1) }).map((_, index) => {
                    const tValue = (index + 1) / rows;
                    const left = interpolate(points.tl, points.bl, tValue);
                    const right = interpolate(points.tr, points.br, tValue);
                    return <line key={`row-${index}`} x1={left.x} y1={left.y} x2={right.x} y2={right.y} />;
                  })}
                </svg>
                {pointOrder.map(handle => (
                  <button
                    type="button"
                    key={handle}
                    className="review-crop-point"
                    aria-label={`${t('cropResize')} ${handle}`}
                    onPointerDown={e => startInteraction(e, 'corner', handle)}
                    onPointerMove={moveInteraction}
                    onPointerUp={endInteraction}
                    onPointerCancel={endInteraction}
                    style={{
                      left: `${points[handle].x}%`,
                      top: `${points[handle].y}%`,
                    }}
                  />
                ))}
              </div>
              {mode === 'diagram' && (
                <div className="review-grid-quickbar" aria-label={t('diagramGridControls') || 'Grid controls'}>
                  <button type="button" onClick={() => adjustRows(-1)} disabled={rows <= 1} title={t('diagramRows')}><Minus size={13} /><span>{t('diagramRows')}</span></button>
                  <button type="button" onClick={() => adjustRows(1)} title={t('diagramRows')}><Plus size={13} /><span>{t('diagramRows')}</span></button>
                  <button type="button" onClick={() => adjustCols(-1)} disabled={cols <= 1} title={t('diagramColumns')}><Minus size={13} /><span>{t('diagramColumns')}</span></button>
                  <button type="button" onClick={() => adjustCols(1)} title={t('diagramColumns')}><Plus size={13} /><span>{t('diagramColumns')}</span></button>
                </div>
              )}
            </div>
          </div>
          <div className="review-asset-controls">
            <label className="review-control-field">{t('diagramTitle')}<input value={title} onChange={e => setTitle(e.target.value)} /></label>
            {mode === 'diagram' && (
              <>
                <div className="review-control-grid">
                  <label>{t('diagramColumns')}<input type="number" min="1" max="200" value={cols} onChange={e => setCols(Number(e.target.value) || 1)} /></label>
                  <label>{t('diagramRows')}<input type="number" min="1" max="200" value={rows} onChange={e => setRows(Number(e.target.value) || 1)} /></label>
                </div>
                <label>{t('diagramOverlay')}<input type="range" min="0.2" max="1" step="0.05" value={opacity} onChange={e => setOpacity(Number(e.target.value))} /></label>
                <label>{t('diagramBackgroundBlur')}<input type="range" min="0" max="8" step="0.5" value={backgroundBlur} onChange={e => setBackgroundBlur(Number(e.target.value))} /></label>
                <label>{t('diagramLineWidth')}<input type="range" min="1" max="8" step="1" value={gridLineWidth} onChange={e => setGridLineWidth(Number(e.target.value))} /></label>
              </>
            )}
            <p className="review-control-note">{t('cropResize')}: {t('diagramDragCorners') || 'Drag the four corners to fit the skewed diagram.'}</p>
            <button className="btn-secondary" type="button" onClick={resetSelection}>{t('resetSelection')}</button>
          </div>
        </div>
        <div className="review-asset-footer">
          <button className="btn-secondary" onClick={close}>{t('cancel')}</button>
          <button className="btn-primary" onClick={save}>{t('saveChanges')}</button>
        </div>
      </>}
    </Dialog>
  );
}

function TextVersionPanel({ readingToolbar, t, recipeId, language, aiEnabled, textVersion, setTextVersion, loading, setLoading, onTextJobQueued, onReviewReady, panelRef, onPanelScroll, simple=false, reading=false, onOrganise,originalPages=[],originalImages=[] }) {
  const { ask } = useQuestions();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [generationJob, setGenerationJob] = useState(null);
  const [readySession, setReadySession] = useState(null);
  const [theirs, setTheirs] = useState(null);   // what somebody else saved while this text was being edited
  const [compare,setCompare]=useState(false),[small,setSmall]=useState(()=>window.innerWidth<900);
  useEffect(()=>{const media=window.matchMedia('(max-width:899px)'),change=()=>setSmall(media.matches);media.addEventListener('change',change);return()=>media.removeEventListener('change',change);},[]);

  useEffect(() => {
    setDraft(textVersion?.content_markdown || '');
    setEditing(false);
    setTheirs(null);
  }, [textVersion?.content_markdown]);

  const hasText = !!textVersion?.content_markdown;
  const mayGenerate = !simple && aiEnabled && !textVersion?.requires_owner_approval;
  const saved = !!textVersion?.exists;          // the text inside a PDF is readable without anybody having saved it
  const format = textVersion?.format_version || (aiEnabled ? 'gfm-v1' : 'plain');
  const origin = textVersion?.text_state ? t(`textState_${textVersion.text_state}`) : t('textVersionReadyHint');
  const jobStatus = generationJob?.status || '';
  const isGenerating = ['queued', 'running'].includes(jobStatus);
  const isWaitingForOwner = ['awaiting_approval', 'blocked_auth', 'blocked_usage', 'interrupted'].includes(jobStatus);
  const isReviewReady = !!readySession?.exists || jobStatus === 'ready_to_review';

  const refreshGenerationState = useCallback(async () => {
    if (simple || !aiEnabled || saved) {
      setGenerationJob(null);
      setReadySession(null);
      return;
    }
    const session = await fetchReviewSession(recipeId).catch(() => null);
    if (session?.exists) {
      setReadySession(session);
      setGenerationJob(prev => prev ? { ...prev, status: 'ready_to_review' } : { status: 'ready_to_review' });
      return;
    }
    const queue = await fetchWorkQueue().catch(() => null);
    const job = queue?.ai_jobs?.find(item => item.recipe_id === recipeId && ['queued', 'running', 'ready_to_review', 'awaiting_approval', 'blocked_auth', 'blocked_usage', 'interrupted'].includes(item.status));
    setGenerationJob(job || null);
    setReadySession(null);
  }, [simple, aiEnabled, saved, recipeId]);

  useEffect(() => {
    if (simple || !aiEnabled || saved) {
      setGenerationJob(null);
      setReadySession(null);
      return undefined;
    }
    let cancelled = false;
    const tick = async () => {
      if (cancelled) return;
      await refreshGenerationState();
    };
    tick();
    const timer = window.setInterval(tick, 3000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [simple, aiEnabled, saved, refreshGenerationState]);

  const generate = async () => {
    if (textVersion?.exists && !await ask({ text: t('regenerateTextConfirm') })) return;
    setLoading(true); setError('');
    try {
      const result = await createTextVersionJob(recipeId, language);
      setGenerationJob(result?.job || { status: 'queued' });
      onTextJobQueued?.();
      await refreshGenerationState();
    } catch (e) {
      setError(t('textVersionGenerateError'));
    } finally {
      setLoading(false);
    }
  };

  const save = async (base = textVersion?.updated_at ?? '') => {
    setSaving(true); setError('');
    try {
      setTextVersion(await saveText(recipeId, { content_markdown: draft, language, format_version: format, base_updated_at: base }));
      setEditing(false);
      setTheirs(null);
    } catch (e) {
      setError(explain(e, t));
      setTheirs(e.code === 'stale' ? e.current : null);
    } finally {
      setSaving(false);
    }
  };

  const openReview = async () => {
    const session = readySession?.exists ? readySession : await fetchReviewSession(recipeId);
    if (session?.exists) {
      onReviewReady?.(session);
    }
  };

  if (loading) {
    return <div className="text-version-panel" data-recipe-scroll ref={panelRef} onScroll={onPanelScroll}>{readingToolbar}<div className="spinner" /><p>{t('loading')}</p></div>;
  }

  return (
    <div className={`text-version-panel ${compare&&!small?'copy-with-original':''}`} data-recipe-scroll ref={panelRef} onScroll={onPanelScroll} data-recipe-editor-scope>
      <div className="copy-editor-content">
      {readingToolbar}
      {!reading && (simple || !hasText || editing) && <div className="text-version-header">
        <div>
          <h2>{t(simple?'patternEditableCopy':'textVersion')}</h2>
          <p>{simple?t('patternCopyHint'):hasText ? origin : t(mayGenerate ? 'textVersionEmptyHint' : 'textWriteHint')}</p>
        </div>
        <div className="text-version-actions">
          {simple&&(originalPages.length>0||originalImages.length>0)&&<button type="button" className="btn-secondary" data-copy-original onClick={()=>setCompare(value=>!value)}>{t('guideSeeOriginal')}</button>}
          {hasText && !editing && <button className="btn-secondary btn-icon-label" onClick={() => setEditing(true)}><Pencil size={15} />{t('edit')}</button>}
          {(editing || (!hasText && !mayGenerate)) && <button className="btn-primary btn-icon-label" onClick={() => save()} disabled={saving || !draft.trim()}><Save size={15} />{saving ? t('saving') : t('saveChanges')}</button>}
          {editing && <button className="btn-secondary" onClick={() => { setDraft(textVersion?.content_markdown || ''); setEditing(false); setError(''); setTheirs(null); }}>{t('cancel')}</button>}
          {simple&&!editing&&hasText&&onOrganise&&<button type="button" className="btn-secondary" data-native-primary onClick={onOrganise}>{t('patternOrganiseSteps')}</button>}
          {mayGenerate && <button className="btn-secondary btn-icon-label" onClick={generate} disabled={loading || saving}>
            <Sparkles size={15} />{hasText ? t('regenerateTextVersion') : (t('queueTextVersion') || t('createTextVersion'))}
          </button>}
        </div>
      </div>}
      {!simple && aiEnabled && !mayGenerate && !hasText && <p className="project-hint">{t('chatgptError_owner_required')}</p>}
      {textVersion?.is_outdated && editing && <p className="text-version-warning">{t('textVersionOutdated')}</p>}
      {error && <p className="status-error" role="alert">{error}</p>}
      {theirs && <div className="project-question">
        <details><summary>{t('textTheirs')}</summary><pre>{theirs.content_markdown}</pre></details>
        <div>
          <button type="button" className="btn-secondary" onClick={() => save(theirs.updated_at ?? '')} disabled={saving}>{t('textKeepMine')}</button>
          <button type="button" className="btn-secondary" onClick={() => setTextVersion({ ...textVersion, ...theirs })} disabled={saving}>{t('textTakeTheirs')}</button>
        </div>
      </div>}
      {!saved && (isGenerating || isReviewReady || isWaitingForOwner) ? (
        <div className="text-generation-state">
          <div className={`text-generation-state-icon ${isReviewReady ? 'text-generation-state-icon--ready' : ''}`}>
            {isReviewReady ? <CheckCircle2 size={34} /> : isWaitingForOwner ? <Clock3 size={34} /> : <div className="spinner" />}
          </div>
          <h3>{isReviewReady ? t('reviewReadyTitle') : isWaitingForOwner ? t(`aiJob_${jobStatus}`) : t('textGenerationWorkingTitle')}</h3>
          <p>{isReviewReady ? t('reviewReadyHint') : isWaitingForOwner ? t('chatgptApprovalHint') : t('textGenerationWorkingHint')}</p>
          <button
            className={`text-generation-review-btn ${isReviewReady ? 'text-generation-review-btn--ready' : ''}`}
            onClick={openReview}
            disabled={!isReviewReady}
          >
            <CheckCircle2 size={18} />
            {t('reviewText')}
          </button>
        </div>
      ) : null}
      {editing || !hasText ? (
        !editing && (isGenerating || isReviewReady || isWaitingForOwner) ? null : (
          <RecipeTextEditor className="text-version-editor" plain={format === 'plain'} value={draft} onChange={setDraft}
            initialPreview={false} navigationKey={recipeId} dirty={draft !== (textVersion?.content_markdown || '')} />
        )
      ) : (
        <RecipeReader content={textVersion.content_markdown} formatVersion={textVersion.format_version} outdated={textVersion.is_outdated}
          note={textVersion.text_state && <p className="text-origin" data-origin={textVersion.text_state}>{origin}{textVersion.unreadable > 0 && ` ${fill(t('textUnreadable'), { n: textVersion.unreadable })}`}</p>}
          documentControls={<>
            <p className="recipe-reader-hint">{t('textHistoryHint')}</p>
            {textVersion.is_outdated && <p className="text-version-warning">{t('textVersionOutdated')}</p>}
            <div className="recipe-reader-document-actions">
              {!simple&&<button className="btn-secondary btn-icon-label" onClick={() => setEditing(true)}><Pencil size={15} />{t('edit')}</button>}
              {mayGenerate && <button className="btn-secondary btn-icon-label" onClick={generate} disabled={loading || saving}>
                <Sparkles size={15} />{t('regenerateTextVersion')}
              </button>}
            </div>
            <GenerationAuditBar audit={textVersion.generation_audit} t={t} />
          </>}
          legacyView={<MarkdownView content={textVersion.content_markdown} />} />
      )}
      </div>
      {compare&&!small&&<OriginalPreview recipe={recipeId} pages={originalPages} images={originalImages} t={t} onClose={()=>setCompare(false)}/>}
      {compare&&small&&<FormDialog title={t('patternReadOriginal')} t={t} onClose={()=>setCompare(false)} className="copy-original-dialog" wide editorScope>
        <OriginalPreview recipe={recipeId} pages={originalPages} images={originalImages} t={t} onClose={()=>setCompare(false)}/>
      </FormDialog>}
    </div>
  );
}

function MarkdownView({ content }) {
  const lines = content.split(/\r?\n/);
  const elements = [];
  let code = null;
  lines.forEach((line, i) => {
    if (/^```/.test(line.trim())) {
      if (code) {
        elements.push(<pre key={`code-${i}`} className="markdown-code"><code>{code.lines.join('\n')}</code></pre>);
        code = null;
      } else {
        code = { lines: [] };
      }
      return;
    }
    if (code) {
      code.lines.push(line);
      return;
    }
    if (line.trim() === '---') { elements.push(<hr key={i} />); return; }
    if (!line.trim()) { elements.push(<br key={i} />); return; }
    if (line.startsWith('### ')) { elements.push(<h4 key={i}>{line.slice(4)}</h4>); return; }
    if (line.startsWith('## ')) { elements.push(<h3 key={i}>{line.slice(3)}</h3>); return; }
    if (line.startsWith('# ')) { elements.push(<h2 key={i}>{line.slice(2)}</h2>); return; }
    const img = line.match(/^!\[([^\]]*)\]\(([^)]+)\)$/);
    if (img) {
      const src = safeMarkdownImageSrc(img[2]);
      if (src) elements.push(<img key={i} className="markdown-image" src={src} alt={img[1]} />);
      return;
    }
    if (/^[-*]\s+/.test(line)) { elements.push(<p key={i} className="markdown-bullet">{line.replace(/^[-*]\s+/, '')}</p>); return; }
    if (/^_.*_$/.test(line.trim())) { elements.push(<p key={i} className="markdown-note">{line.trim().slice(1, -1)}</p>); return; }
    elements.push(<p key={i}>{line}</p>);
  });
  if (code) {
    elements.push(<pre key="code-final" className="markdown-code"><code>{code.lines.join('\n')}</code></pre>);
  }
  return (
    <div className="markdown-view">
      {elements}
    </div>
  );
}

function safeMarkdownImageSrc(rawSrc) {
  if (!rawSrc || /[\u0000-\u001f\u007f\s]/.test(rawSrc)) return '';
  try {
    const parsed = new URL(rawSrc, window.location.origin);
    if (parsed.origin !== window.location.origin) return '';
    if (!parsed.pathname.startsWith('/api/recipes/')) return '';
    return parsed.pathname + parsed.search + parsed.hash;
  } catch (_) {
    return '';
  }
}

function formatAuditNumber(value) {
  const n = Number(value || 0);
  return Number.isFinite(n) ? n.toLocaleString() : '0';
}

function formatAuditDuration(value) {
  const seconds = Math.max(0, Math.round(Number(value) || 0));
  if (seconds < 60) return `${seconds}s`;
  return `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
}

function GenerationAuditBar({ audit, t }) {
  if (!audit) return null;
  const providerTokens = audit.provider_total_tokens ?? 0;
  const estimated = audit.estimated_input_tokens ?? 0;
  const warnings = audit.warnings || [];
  return (
    <div className="text-generation-audit">
      <div className="tga-main">
        <span><strong>{t('generationWorkflow') || 'Workflow'}:</strong> {audit.workflow || audit.model || 'Text generation'}</span>
        <span>{t('aiPagesShort') || 'Pages'}: {formatAuditNumber(audit.pages_processed)}</span>
        <span>{t('generationTime') || 'Time'}: {formatAuditDuration(audit.duration_seconds)}</span>
        <span>{t('generationProviderTokens') || 'Provider tokens'}: {formatAuditNumber(providerTokens)}</span>
        <span>{t('generationEstimatedInput') || 'Estimated input'}: {formatAuditNumber(estimated)}</span>
        <span>{t('generationOutputWords') || 'Output words'}: {formatAuditNumber(audit.output_words)}</span>
      </div>
      {(audit.token_report_note || warnings.length > 0) && (
        <p>{audit.token_report_note || warnings[0]}</p>
      )}
    </div>
  );
}

/* ─── Sidebar info content — shared between desktop sidebar and mobile Info panel ── */
function SidebarInfoContent({ recipe, recipeId, thumbCacheBust, thumbSet, onUpdated, onOpenProject, onWrite, showCover = true, enableExternalProjectControls = false }) {
  const { t, language } = useApp();
  return (
    <>
      {showCover && recipe.file_type !== 'text' && (
        <div className="viewer-cover-wrap">
          <img
            key={thumbCacheBust || recipe.thumbnail_version || 'initial'}
            className="viewer-cover-thumb"
            src={thumbnailUrl(recipeId, thumbCacheBust || recipe.thumbnail_version)}
            alt=""
          />
          {thumbSet && <div className="viewer-cover-badge" role="status">{t('coverSet')}</div>}
        </div>
      )}

      <h2 className="viewer-title">{recipe.title}</h2>
      {recipe.description && <p className="viewer-description">{recipe.description}</p>}
      {recipe.community && <CopyOrigin origin={recipe.community} />}
      {recipe.shared_copy && <SharedOrigin origin={recipe.shared_copy} />}
      {recipe.remix && <RemixOrigin remix={recipe.remix} />}
      {recipe.details && <DetailsList value={recipe.details} />}
      {recipe.missing_fonts?.length > 0 && <p className="project-note">{fill(t('missingFonts'), { names: recipe.missing_fonts.join(', ') })}</p>}
      {(recipe.text_state === 'none' || recipe.text_state === 'failed') && (
        <div className="project-note" data-text-state={recipe.text_state}>
          <p>{t(`textState_${recipe.text_state}`)}</p>
          <button type="button" className="project-button" onClick={onWrite}><Type size={16} /> {t('textWrite')}</button>
        </div>
      )}

      <ProjectStatus recipe={recipe} onUpdated={onUpdated} onOpenProject={onOpenProject} enableExternalControls={enableExternalProjectControls} />

      {recipe.categories.length > 0 && (
        <div className="viewer-meta-group">
          <div className="viewer-meta-label"><FolderOpen size={14} /><span>{t('categories')}</span></div>
          <div className="viewer-meta-pills">
            {recipe.categories.map(cat => (
              <span key={cat} className="meta-pill category-pill">{cat}</span>
            ))}
          </div>
        </div>
      )}

      {recipe.tags.length > 0 && (
        <div className="viewer-meta-group">
          <div className="viewer-meta-label"><Tag size={14} /><span>{t('tags')}</span></div>
          <div className="viewer-meta-pills">
            {recipe.tags.map(tag => <span key={tag} className="meta-pill">{tag}</span>)}
          </div>
        </div>
      )}

      <p className="viewer-date">
        {t('added')} {new Date(recipe.created_date).toLocaleDateString(
          getLanguageLocale(language),
          { year: 'numeric', month: 'long', day: 'numeric' }
        )}
      </p>
    </>
  );
}

function EditModal({ t, recipe, onClose, onSaved }) {
  const [title, setTitle]           = useState(recipe.title);
  const [description, setDesc]      = useState(recipe.description || '');
  const [selCats, setSelCats]       = useState(recipe.categories);
  const [selTags, setSelTags]       = useState(recipe.tags);
  const [stated, setStated]         = useState(recipe.details);
  const [error, setError]           = useState('');
  const [saving, setSaving]         = useState(false);
  const dirty = useDirty([title, description, selCats, selTags, stated]);

  const handleSave = async () => {
    if (!title.trim()) return;
    setSaving(true);
    setError('');
    try {
      const fd = new FormData();
      fd.append('title', title.trim());
      fd.append('description', description.trim());
      fd.append('categories', selCats.join(','));
      fd.append('tags', selTags.join(','));
      if (stated) fd.append('details', JSON.stringify(stated));
      const updated = await savePattern(recipe.id, fd);
      onSaved(updated);
    } catch (e) {
      setError(explain(e, t));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog label={t('editRecipeTitle')} overlay="modal-overlay modal-overlay--bottom-mobile" className="edit-modal" onClose={onClose} dirty={dirty} busy={saving}>
      {close => <>
        <div className="modal-header">
          <h3>{t('editRecipeTitle')}</h3>
          <button className="modal-close" onClick={close} aria-label={t('close')}><X size={20} /></button>
        </div>
        <div className="modal-body">
          <label className="form-label" htmlFor="edit-title">{t('recipeNameLabel')} *</label>
          <input id="edit-title" className="form-input" value={title} onChange={e => setTitle(e.target.value)}
            placeholder={t('recipeNamePlaceholder')} />

          <label className="form-label" htmlFor="edit-notes">{t('notesLabel')}</label>
          <textarea id="edit-notes" className="form-input form-textarea" value={description}
            onChange={e => setDesc(e.target.value)} placeholder={t('notesPlaceholder')} rows={3} />

          <TaxonomyField
            type="category"
            label={t('categoryLabel')}
            values={selCats}
            onChange={setSelCats}
          />

          <TaxonomyField
            type="tag"
            label={t('tagsLabel')}
            values={selTags}
            onChange={setSelTags}
          />
          {stated && <details className="iw-details" open={Object.values(stated).some(Boolean)}>
            <summary>{t('detailsTitle')}</summary>
            <DetailsFields value={stated} onChange={setStated} />
          </details>}
          {error && <p className="project-error" role="alert">{error}</p>}
        </div>
        <div className="modal-footer">
          <button className="btn-secondary" onClick={close} disabled={saving}>{t('cancel')}</button>
          <button className="btn-primary" onClick={handleSave} disabled={saving || !title.trim()}>
            {saving ? t('saving') : t('saveChanges')}
          </button>
        </div>
      </>}
    </Dialog>
  );
}

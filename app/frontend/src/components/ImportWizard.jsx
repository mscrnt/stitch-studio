import React, { useState, useEffect, useRef, useCallback, Component } from 'react';
import {
  X, FileText, Image, ChevronRight, ChevronLeft, SkipForward, StopCircle,
  CheckCircle, FolderOpen, RefreshCw, AlertCircle, Upload,
  AlertTriangle, RotateCcw, RotateCw, Scissors,
  Trash2, GripVertical, ChevronUp, ChevronDown, Pencil,
} from 'lucide-react';
import { useApp } from '../utils/AppContext';
import {
  fetchPdfPages, pdfPageUrl, imageUrl,
  rotateImage, deleteRecipeImage, cropImage, saveImageOrder,
} from '../utils/api';
import AddPatterns from '../library/AddPatterns.tsx';
import DetailsFields from '../library/DetailsFields.tsx';
import PatternText from '../library/PatternText.tsx';
import { confirmImport, discardImport, explain, findDuplicates, waitingImports } from '../library/api.ts';
import { fill } from '../projects/text.ts';
import { sectionOf, sectionText } from '../library/webSections.ts';
import CropModal from './CropModal';
import { Dialog, useQuestions } from './dialog.tsx';
import { isCurrent } from '../offline/visit.ts';
import TaxonomyField from './TaxonomyManager';
import './ImportWizard.css';

// ── Error boundary ────────────────────────────────────────────────────────────
// MUST come after imports. Catches any JS crash inside the wizard and shows
// the error message instead of a white screen.
class WizardErrorBoundary extends Component {
  constructor(props) { super(props); this.state = { error: null }; }
  static getDerivedStateFromError(e) { return { error: e }; }
  render() {
    if (this.state.error) {
      return (
        <div className="iw-centered" role="alert">
          <h3>{this.props.t('projectActionFailed')}</h3>
          <pre>{this.state.error.message}</pre>
          <button className="iw-btn-primary" onClick={() => this.setState({ error: null })}>{this.props.t('importContinue')}</button>
        </div>
      );
    }
    return this.props.children;
  }
}

// ── ViewerPage — single page with spinner until loaded ────────────────────────
function ViewerPage({ src, alt }) {
  const [loaded, setLoaded] = useState(false);
  const [error, setError]   = useState(false);
  const imgRef = useRef(null);

  useEffect(() => {
    setLoaded(false);
    setError(false);
    if (imgRef.current && imgRef.current.complete && imgRef.current.naturalWidth > 0) {
      setLoaded(true);
    }
  }, [src]);

  return (
    <div className="iw-page-wrap">
      {!loaded && !error && (
        <div className="iw-page-placeholder">
          <RefreshCw size={18} className="iw-spin" />
        </div>
      )}
      {error && (
        <div className="iw-page-placeholder iw-page-error">
          <AlertCircle size={18} />
        </div>
      )}
      <img
        ref={imgRef}
        src={src}
        alt={alt}
        className={`iw-viewer-page ${loaded ? 'loaded' : 'hidden'}`}
        onLoad={() => setLoaded(true)}
        onError={() => { setError(true); setLoaded(false); }}
      />
    </div>
  );
}

/** What an import starts with: the proposals of the server, which the person may change. */
const firstDraft = item => ({
  title: item.recipe?.title || item.group_name || '', categories: [], tags: [], description: '', details: item.proposed, text: item.text?.content ?? '',
});

// ── Phase 2: Wizard ───────────────────────────────────────────────────────────
// `drafts` belongs to the window around it, so that nothing typed is lost by looking at another item or adding files.
function WizardPhase({ items, setItems, drafts, setDrafts, onClose, onRecipeAdded, onOpenRecipe, onImportedRecipe, saveOpenLabel, t }) {
  const { visit } = useApp();
  const { ask } = useQuestions();
  const [cursor, setCursor]         = useState(0);
  const singleImport=useRef(items.length===1&&Boolean(onImportedRecipe)).current;
  const [saving, setSaving]         = useState(false);
  const [skipConfirm, setSkipConfirm] = useState(false);
  const [dupWarning, setDupWarning] = useState(null);
  const [error, setError]           = useState('');
  const [writing, setWriting]       = useState(false);

  // Preview pages for the current item
  const [pages, setPages]           = useState([]);
  const [pageType, setPageType]     = useState('pdf'); // 'pdf' | 'images'
  const [pagesLoading, setPagesLoading] = useState(false);

  // Image editing state (only used when pageType === 'images')
  const [imgIndex, setImgIndex]         = useState(0);
  const [imgVersions, setImgVersions]   = useState({}); // { filename: timestamp }
  const [cropOpen, setCropOpen]         = useState(false);
  const [reorderMode, setReorderMode]   = useState(false);

  const itemId = items[cursor]?.recipe_id;
  const draft = items[cursor] ? drafts[itemId] ?? firstDraft(items[cursor]) : null;
  const change = (part) => {
    setDrafts(all => ({ ...all, [itemId]: { ...(all[itemId] ?? firstDraft(items[cursor])), ...part } }));
    setDupWarning(null);
  };

  useEffect(() => {
    const item = items[cursor];
    if (!item) return undefined;
    let current = true;
    setSkipConfirm(false); setDupWarning(null); setError(''); setWriting(false);
    setImgIndex(0); setImgVersions({}); setCropOpen(false); setReorderMode(false);

    setPages([]); setPagesLoading(true);
    const recipe   = item.recipe;

    if (recipe?.file_type === 'pdf') {
      setPageType('pdf');
      if (item.pdf_pages && item.pdf_pages.length > 0) {
        setPages(item.pdf_pages);
        setPagesLoading(false);
      } else {
        fetchPdfPages(itemId)
          .then(res => { if (current) setPages(res.pages || []); })
          .catch(() => {})
          .finally(() => { if (current) setPagesLoading(false); });
      }
    } else if (recipe?.file_type === 'images' && recipe?.images?.length) {
      setPageType('images');
      setPages(recipe.images);
      setPagesLoading(false);
    } else {
      setPageType(recipe?.file_type);
      setPagesLoading(false);
    }
    return () => { current = false; };
  }, [itemId]);

  /** The pictures of an item after a change, also for when the person comes back to it. */
  const keepPictures = (next) => {
    setPages(next);
    setItems(all => all.map(item => item.recipe_id === itemId ? { ...item, recipe: { ...item.recipe, images: next } } : item));
  };
  const failed = (reason) => setError(explain(reason, t));

  // ── Image editing handlers ────────────────────────────────────────────────
  const bustImgVersion = (filename) =>
    setImgVersions(v => ({ ...v, [filename]: Date.now() }));

  const handleImgRotate = async (direction) => {
    const filename = pages[imgIndex];
    if (!filename) return;
    try {
      await rotateImage(itemId, filename, direction);
      bustImgVersion(filename);
    } catch (reason) { failed(reason); }
  };

  const handleImgDelete = async () => {
    const filename = pages[imgIndex];
    if (!filename || !await ask({ title: t('deleteImageConfirm'), text: t('deleteImageConfirmText'), confirm: t('delete'), danger: true })) return;
    try {
      await deleteRecipeImage(itemId, filename);
      const next = pages.filter(p => p !== filename);
      keepPictures(next);
      setImgIndex(i => Math.min(i, Math.max(0, next.length - 1)));
    } catch (reason) { failed(reason); }
  };

  const handleImgCrop = async (points) => {
    const filename = pages[imgIndex];
    if (!filename) return;
    try {
      await cropImage(itemId, filename, points);
      bustImgVersion(filename);
      setCropOpen(false);
    } catch (reason) { failed(reason); setCropOpen(false); }
  };

  const moveImgInList = (fromIdx, dir) => {
    const toIdx = fromIdx + dir;
    if (toIdx < 0 || toIdx >= pages.length) return;
    const next = [...pages];
    [next[fromIdx], next[toIdx]] = [next[toIdx], next[fromIdx]];
    setPages(next);
    if (imgIndex === fromIdx) setImgIndex(toIdx);
    else if (imgIndex === toIdx) setImgIndex(fromIdx);
  };

  const saveImgReorder = async () => {
    try {
      await saveImageOrder(itemId, pages);
      keepPictures(pages);
      setReorderMode(false);
    } catch (reason) { failed(reason); }
  };

  // ── advance: remove the current item and move to the next one ────────────
  // FIX: setCursor must NEVER be called inside a setItems updater function.
  // Doing so causes React to process the two state updates in separate render
  // cycles, producing one frame where items has shrunk but cursor still points
  // at the old (now out-of-bounds) index. That undefined currentItem then
  // cascades into a ReferenceError crash during render.
  //
  // The correct pattern is:
  //   1. setItems — remove the finished item
  //   2. A separate useEffect clamps the cursor after every items change
  const advance = useCallback(() => {
    setItems(prev => prev.filter(item => item.recipe_id !== itemId));
    setDrafts(({ [itemId]: _, ...rest }) => rest);
    setSaving(false);
    setDupWarning(null);
  }, [itemId]);

  // Clamp cursor after every items change so it is always a valid index.
  // This replaces the old inline setCursor-inside-setItems pattern.
  useEffect(() => {
    if (items.length === 0) {
      setCursor(0);
    } else {
      setCursor(prev => Math.min(prev, items.length - 1));
    }
  }, [items.length]);

  const doSave = async () => {
    setSaving(true); setDupWarning(null); setError('');
    const item = items[cursor];
    try {
      const saved=await confirmImport(item.recipe_id, {
        title: draft.title.trim(), categories: draft.categories.join(','), tags: draft.tags.join(','),
        description: draft.description, details: draft.details,
        ...(item.text && draft.text !== item.text.content ? { text: draft.text } : {}),
      });
      if(!isCurrent(visit))return;
      onRecipeAdded && onRecipeAdded({ id: saved.recipe_id, title: draft.title.trim() });
      advance();
      if(singleImport)onImportedRecipe(saved.recipe_id);
    } catch (reason) { failed(reason); setSaving(false); }
  };

  const handleSave = async () => {
    if (!draft.title.trim() || saving) return;
    setSaving(true); setError('');
    try {
      const dupes = await findDuplicates(itemId, draft.title.trim());
      if (dupes.content_duplicates.length || dupes.title_duplicates.length || dupes.source_duplicates.length) {
        setDupWarning(dupes);
        setSaving(false);
        return;
      }
    } catch (reason) { failed(reason); setSaving(false); return; }
    if (isCurrent(visit)) await doSave(); else setSaving(false);
  };

  const handleSkip = async () => {
    try {
      await discardImport(itemId);
    } catch (reason) {
      if (reason.code !== 'import_not_found') { failed(reason); setSkipConfirm(false); return; }
    }
    advance(); setSkipConfirm(false);
  };

  const total = items.length;

  if (total === 0) {
    return (
      <div className="iw-centered">
        <CheckCircle size={48} color="var(--terracotta)" />
        <h3>{t('importDone')}</h3>
        <p className="iw-hint">{t('importDoneHint')}</p>
        <button className="iw-btn-primary" onClick={onClose}>{t('close')}</button>
      </div>
    );
  }

  const currentItem = items[cursor];

  // Safety guard: cursor and items can be briefly out of sync during the
  // React state update cycle. Return null for that single frame.
  if (!currentItem) return null;
  const { file_type: type } = currentItem.recipe;
  const notes = [
    currentItem.page && !currentItem.page.crochet && t('importNotCrochet'),
    currentItem.page?.pictures > 0 && fill(t('importPagePictures'), { n: currentItem.page.pictures }),
    type === 'pdf' && t(currentItem.text_state === 'extracted' ? 'importPdfText' : 'importScan'),
    type === 'images' && t('importScan'),
    currentItem.missing_fonts?.length > 0 && fill(t('missingFonts'), { names: currentItem.missing_fonts.join(', ') }),
  ].filter(Boolean);
  const webSections = currentItem.page?.sections ?? [];
  const originalText = currentItem.text?.content ?? '';
  const scope = sectionOf(draft.text, originalText, webSections);
  const chooseSection = async id => {
    const next = sectionText(originalText, webSections, id);
    if (next === null || next === draft.text) return;
    if (scope === 'edited' && !await ask({title:t('importPageReplaceTitle'),text:t('importPageReplaceText'),confirm:t('importPageReplaceConfirm')})) return;
    if (isCurrent(visit)) change({text:next});
  };

  return (
    <>
      <div className="iw-progress-track">
        <div className="iw-progress-fill" style={{width:`${(cursor/total)*100}%`}} />
      </div>
      <div className="iw-body">
        <div className="iw-content">
          {/* Sidebar queue */}
          <div className="iw-sidebar">
            <div className="iw-sidebar-header">
              <FolderOpen size={14} />
              <span>{total} {t('importPending')}</span>
            </div>
            <div className="iw-queue-list">
              {items.map((item, i) => (
                <button type="button" key={item.recipe_id} className={`iw-queue-item ${i===cursor?'active':''}`} aria-current={i === cursor} disabled={saving} onClick={() => setCursor(i)}>
                  {item.recipe?.file_type === 'images'
                    ? <Image    size={14} className="iw-queue-icon img" />
                    : <FileText size={14} className="iw-queue-icon pdf" />
                  }
                  <span className="iw-queue-name">{drafts[item.recipe_id]?.title || item.group_name || item.recipe?.title || '…'}</span>
                </button>
              ))}
            </div>
          </div>
          {/* Edit panel */}
          <div className="iw-edit-panel">

            {/* ── Page viewer ── */}
            <div className="iw-viewer">
              {type === 'text' ? (
                <div className="iw-viewer-scroll iw-text" data-origin={currentItem.text?.origin}>
                  {webSections.length > 0 && <label className="project-field iw-source-section">
                    <span id="iw-source-section-label">{t('importPageSection')}</span>
                    <select value={scope} disabled={saving} aria-labelledby="iw-source-section-label" aria-describedby="iw-source-section-help" onChange={event => void chooseSection(event.target.value)} data-import-section>
                      <option value="all">{t('importPageAllText')}</option>
                      {scope === 'edited' && <option value="edited" disabled>{t('importPageEditedText')}</option>}
                      {webSections.map(section => <option key={section.id} value={section.id}>{section.title}</option>)}
                    </select>
                    <small id="iw-source-section-help">{t('importPageSectionHelp')}</small>
                  </label>}
                  <div className="iw-text-actions">
                    <span>{t(`textState_${draft.text === currentItem.text?.content ? currentItem.text_state : 'edited'}`)}</span>
                    <button type="button" className="project-button" aria-pressed={writing} onClick={() => setWriting(on => !on)}><Pencil size={14} /> {t(writing ? 'importReadText' : 'importEditText')}</button>
                  </div>
                  {writing
                    ? <textarea aria-label={t('readingTextView')} value={draft.text} onChange={event => change({ text: event.target.value })} />
                    : <PatternText content={draft.text} format={currentItem.text?.format ?? 'plain'} prefix="import" />}
                </div>
              ) : pagesLoading ? (
                <div className="iw-viewer-loading">
                  <RefreshCw size={22} className="iw-spin" />
                  <span>{t('importLoadingItem')}</span>
                </div>
              ) : pages.length > 0 ? (
                pageType === 'images' ? (
                  /* ── Image viewer: single image + editing toolbar ── */
                  <div className="iw-image-editor">
                    {/* Toolbar */}
                    <div className="iw-img-toolbar">
                      <div className="iw-img-nav">
                        <button
                          className="iw-img-nav-btn"
                          onClick={() => setImgIndex(i => Math.max(0, i - 1))}
                          disabled={imgIndex === 0}
                          aria-label={t('previousPage')}
                        ><ChevronLeft size={15} /></button>
                        <span className="iw-img-counter">{imgIndex + 1} / {pages.length}</span>
                        <button
                          className="iw-img-nav-btn"
                          onClick={() => setImgIndex(i => Math.min(pages.length - 1, i + 1))}
                          disabled={imgIndex === pages.length - 1}
                          aria-label={t('nextPage')}
                        ><ChevronRight size={15} /></button>
                      </div>
                      <div className="iw-img-actions">
                        <button className="iw-img-action-btn" onClick={() => handleImgRotate('ccw')} title={t('rotateCCW')} aria-label={t('rotateCCW')}><RotateCcw size={14} /></button>
                        <button className="iw-img-action-btn" onClick={() => handleImgRotate('cw')} title={t('rotateCW')} aria-label={t('rotateCW')}><RotateCw size={14} /></button>
                        <button className="iw-img-action-btn" onClick={() => setCropOpen(true)} title={t('cropImage')} aria-label={t('cropImage')}><Scissors size={14} /></button>
                        <button className="iw-img-action-btn iw-img-action-btn--danger" onClick={handleImgDelete} title={t('deleteImage')} aria-label={t('deleteImage')}><Trash2 size={14} /></button>
                        {pages.length > 1 && (
                          <button
                            className={`iw-img-action-btn ${reorderMode ? 'iw-img-action-btn--active' : ''}`}
                            onClick={() => reorderMode ? saveImgReorder() : setReorderMode(true)}
                            title={t(reorderMode ? 'saveOrder' : 'reorderImages')} aria-label={t(reorderMode ? 'saveOrder' : 'reorderImages')}
                          ><GripVertical size={14} /></button>
                        )}
                      </div>
                    </div>

                    {/* Single image preview */}
                    {!reorderMode ? (
                      <div className="iw-img-preview">
                        <img
                          key={`${pages[imgIndex]}-${imgVersions[pages[imgIndex]] || 0}`}
                          src={imageUrl(currentItem.recipe_id, pages[imgIndex], imgVersions[pages[imgIndex]])}
                          alt={fill(t('projectPage'), { n: imgIndex + 1 })}
                          className="iw-img-preview-img"
                        />
                      </div>
                    ) : (
                      /* Reorder list */
                      <div className="iw-reorder-list">
                        {pages.map((img, i) => (
                          <div key={img} className={`iw-reorder-item ${i === imgIndex ? 'active' : ''}`}
                            onClick={() => setImgIndex(i)}>
                            <GripVertical size={14} className="iw-reorder-grip" />
                            <span className="iw-reorder-num">{i + 1}</span>
                            <img
                              src={imageUrl(currentItem.recipe_id, img, imgVersions[img])}
                              alt={fill(t('projectPage'), { n: i + 1 })}
                              className="iw-reorder-thumb"
                              loading="lazy"
                            />
                            <div className="iw-reorder-arrows">
                              <button onClick={() => moveImgInList(i, -1)} disabled={i === 0} aria-label={`${t('moveUp')} – ${i + 1}`}><ChevronUp size={13} /></button>
                              <button onClick={() => moveImgInList(i, 1)} disabled={i === pages.length - 1} aria-label={`${t('moveDown')} – ${i + 1}`}><ChevronDown size={13} /></button>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}

                    {/* Thumbnail strip (hidden in reorder mode) */}
                    {!reorderMode && pages.length > 1 && (
                      <div className="iw-thumb-strip">
                        {pages.map((img, i) => (
                          <button
                            key={img}
                            className={`iw-thumb-btn ${i === imgIndex ? 'active' : ''}`}
                            onClick={() => setImgIndex(i)}
                          >
                            <img
                              src={imageUrl(currentItem.recipe_id, img, imgVersions[img])}
                              alt={fill(t('projectPage'), { n: i + 1 })}
                              loading="lazy"
                            />
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                ) : (
                  /* ── PDF viewer: all pages stacked (unchanged) ── */
                  <div className="iw-viewer-scroll">
                    {pages.map((pg, i) => (
                      <ViewerPage
                        key={`${currentItem.recipe_id}-${pg}`}
                        src={pdfPageUrl(currentItem.recipe_id, pg)}
                        alt={fill(t('projectPage'), { n: i + 1 })}
                      />
                    ))}
                  </div>
                )
              ) : (
                <div className="iw-viewer-empty">
                  {type === 'pdf' ? <FileText size={40} /> : <Image size={40} />}
                  <span className="iw-viewer-empty-label">{t('importNoPreview')}</span>
                </div>
              )}
              {/* PDF badge only; image imports already show page navigation in the toolbar. */}
              {pageType === 'pdf' && (
                <div className="iw-viewer-badges">
                  <span className="iw-type-badge pdf">PDF</span>
                </div>
              )}
            </div>
            <div className="iw-form">
              {error && <p className="project-error" role="alert">{error}</p>}
              <div className="iw-field">
                <label className="iw-label" htmlFor="iw-title">{t('importNameLabel')} <span className="iw-required">*</span></label>
                <input id="iw-title" type="text" className="iw-input" maxLength={300} value={draft.title} onChange={e => change({ title: e.target.value })} />
              </div>
              {notes.map(note => <p key={note} className="project-note">{note}</p>)}
              <TaxonomyField type="category" label={t('categories')} values={draft.categories} onChange={categories => change({ categories })} />
              <TaxonomyField type="tag" label={t('tags')} values={draft.tags} onChange={tags => change({ tags })} />
              <div className="iw-field">
                <label className="iw-label" htmlFor="iw-description">{t('notesLabel')}</label>
                <textarea id="iw-description" className="iw-textarea" rows={2} value={draft.description} onChange={e => change({ description: e.target.value })} />
              </div>
              <details key={itemId} className="iw-details" open={Object.values(currentItem.proposed).some(Boolean)}>
                <summary>{t('detailsTitle')}</summary>
                <DetailsFields value={draft.details} onChange={details => change({ details })} />
              </details>
            </div>
            {skipConfirm && (
              <div className="iw-skip-confirm">
                <p>{t('importSkipConfirm')}</p>
                <div className="iw-skip-confirm-btns">
                  <button className="iw-btn-ghost" onClick={()=>setSkipConfirm(false)}>{t('cancel')}</button>
                  <button className="iw-btn-danger" onClick={handleSkip}>{t('importSkip')}</button>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
      {/* ── Crop modal for image editing ── */}
      {cropOpen && pageType === 'images' && pages[imgIndex] && (
        <CropModal
          t={t}
          recipeId={items[cursor]?.recipe_id}
          filename={pages[imgIndex]}
          imageVersion={imgVersions[pages[imgIndex]]}
          onClose={() => setCropOpen(false)}
          onCrop={handleImgCrop}
        />
      )}

      {!skipConfirm && (
        <>
          {dupWarning && (
            <div className="iw-dup-warning" role="alert">
              <AlertTriangle size={16} className="dup-icon" />
              <div className="dup-warning-content">
                <strong>{t('duplicateTitle')}</strong>
                {[['content_duplicates', 'duplicateContent'], ['source_duplicates', 'duplicateSource'], ['title_duplicates', 'duplicateName']].filter(([kind]) => dupWarning[kind].length > 0).map(([kind, label]) => (
                  <div key={kind} data-duplicate={kind}>
                    <p>{t(label)}</p>
                    <ul>{dupWarning[kind].map(known => (
                      <li key={known.id}><em>{known.title}</em> <button type="button" className="project-button" onClick={() => onOpenRecipe(known.id)}>{t('duplicateOpen')}</button></li>
                    ))}</ul>
                  </div>
                ))}
                <p>{t('duplicateHint')}</p>
                <div className="dup-actions">
                  <button type="button" className="project-button" onClick={() => setDupWarning(null)}>{t('back')}</button>
                  <button type="button" className="project-button project-button--main" onClick={doSave}>{t('duplicateKeep')}</button>
                </div>
              </div>
            </div>
          )}
          <div className="iw-footer">
            <div className="iw-footer-left">
              <button className="iw-btn-ghost" disabled={saving} onClick={()=>setSkipConfirm(true)}><SkipForward size={15}/> {t('importSkip')}</button>
              <button className="iw-btn-ghost" onClick={onClose}><StopCircle size={15}/> {t('importStopForNow')}</button>
            </div>
            <button className="iw-btn-primary" onClick={handleSave} disabled={!draft.title.trim() || saving || (Boolean(currentItem.text) && !draft.text.trim())}>
              {saving ? '…' : <>{t(singleImport?saveOpenLabel:'importSaveNext')} <ChevronRight size={15}/></>}
            </button>
          </div>
        </>
      )}
    </>
  );
}

// ── Main orchestrator ─────────────────────────────────────────────────────────
/** purpose 'project': started from New project, so saving the one pattern chooses it there instead of opening it. */
export default function ImportWizard({ onClose, onRecipeAdded, onOpenRecipe, initialWay='files', purpose='library' }) {
  const [addWay,setAddWay]=useState(initialWay);
  const { t } = useApp();
  const { ask } = useQuestions();
  const [phase, setPhase]           = useState('loading');
  const [queueItems, setQueueItems] = useState([]);
  const [drafts, setDrafts]         = useState({});
  const [error, setError]           = useState('');
  const [typed, setTyped]           = useState(false);   // in the first step, which is gone once it is left
  const dirty = typed || Object.keys(drafts).length > 0;

  /** Everything that waits, also what an earlier visit or an interrupted one left. */
  const load = useCallback((start = false) => {
    setPhase('loading');
    setError('');
    waitingImports().then(items => {
      setQueueItems(items);
      setPhase(start && (!items.length||initialWay==='create') ? 'upload' : 'wizard');
    }, reason => setError(explain(reason, t)));
  }, [t]);
  useEffect(() => { load(true); }, []);

  const look = async () => { if (!typed || await ask({ discard: true })) setPhase('wizard'); };
  const openKnown = async id => { if (!dirty || await ask({ discard: true })) onOpenRecipe(id); };

  return (
    <Dialog label={t(phase==='upload'&&addWay==='create'?'authorTitle':'importWizardTitle')} overlay="iw-overlay" className={`iw-modal ${phase==='upload'?'iw-modal--upload':''}`} onClose={onClose} dirty={dirty}>
      {close => <>
        <div className="iw-header">
          <span className="iw-header-title">{t(phase==='upload'&&addWay==='create'?'authorTitle':'importWizardTitle')}</span>
          {phase === 'wizard' && queueItems.length > 0 && (
            <span className="iw-header-badge">{queueItems.length} {t('importPending')}</span>
          )}
          {phase === 'wizard' && (
            <button className="iw-btn-ghost iw-header-add-more" onClick={()=>setPhase('upload')} title={t('importAddMore')}>
              <Upload size={14}/> {t('importAddMore')}
            </button>
          )}
          <button className="iw-close" onClick={close} aria-label={t('close')}><X size={18}/></button>
        </div>

        {phase === 'loading' && (
          <div className="iw-centered">
            {error
              ? <><p className="project-error" role="alert">{error}</p><button className="iw-btn-primary" onClick={() => load(true)}>{t('saveRetryNow')}</button></>
              : <><RefreshCw size={28} className="iw-spin"/><p>{t('loading')}</p></>}
          </div>
        )}
        {phase === 'upload' && <AddPatterns initialWay={initialWay} onWay={setAddWay} waiting={queueItems.length} onReady={() => load()} onWaiting={look} onTyped={setTyped} onCreated={id=>{onRecipeAdded?.();onOpenRecipe(id);}} />}
        {phase === 'wizard' && (
          <WizardErrorBoundary t={t}>
            <WizardPhase items={queueItems} setItems={setQueueItems} drafts={drafts} setDrafts={setDrafts}
              onClose={close} onRecipeAdded={onRecipeAdded} onOpenRecipe={openKnown} onImportedRecipe={onOpenRecipe}
              saveOpenLabel={purpose==='project'?'importSaveUse':'importSaveOpen'} t={t} />
          </WizardErrorBoundary>
        )}
      </>}
    </Dialog>
  );
}

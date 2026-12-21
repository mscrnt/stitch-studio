import {browserStorage} from './preview.mjs';
import {previewToken,previewUrl} from './preview.mjs';
import { isCurrent, shownVisit, visitHeaders } from '../offline/visit.ts';

const API_BASE = '/api';
function getToken() { return previewToken() || browserStorage().getItem('knitting_token') || ''; }
function getCookie(name) {
  return document.cookie
    .split('; ')
    .find(row => row.startsWith(`${name}=`))
    ?.split('=')[1] || '';
}
export function authHeaders() {
  const headers = {};
  const legacyToken = getToken();
  if (legacyToken) headers['X-Session-Token'] = legacyToken;
  const csrf = getCookie('knitting_csrf');
  if (csrf) headers['X-CSRF-Token'] = decodeURIComponent(csrf);
  return headers;
}

let refused = () => {};
/** The server no longer accepts this window's sign-in, or has another person or library. `listener` finds out who is here now. */
export const onRefusal = listener => { refused = listener; };

const over = () => Object.assign(new Error('The sign-in or the library changed'), { code: 'visit_over' });

/**
 * `visit`: whom this request is for, normally whoever the page is from. What is sent later, by a timer or by a page
 * that closes, has to bring the visit that it began in. null is for what is the same for everybody. An answer does not
 * reach a page whose visit is over either, so that nothing goes on from there. Its content can arrive long after its
 * first lines, so it is looked at again then. Only `json` and `blob` can be read, and only through this.
 */
async function fetch(url, { visit = shownVisit(), ...options } = {}) {
  const check = () => { if (visit && !isCurrent(visit)) throw over(); };
  check();
  const headers = { ...authHeaders(), ...(visit && visitHeaders(visit)), ...options.headers };
  const response = await window.fetch(url, { ...options, headers, credentials: 'include' });
  if ([401, 403, 409].includes(response.status)) {
    const code = (await response.clone().json().catch(() => null))?.detail?.code;
    if (response.status === 401 || code === 'password_change_required' || code === 'library_restored') refused();
  }
  check();
  const read = kind => async () => {
    try { return await response[kind](); } finally { check(); }
  };
  return { ok: response.ok, status: response.status, json: read('json'), blob: read('blob') };
}

/** What the server says about a change, also when it refuses. Without any of it, an answer is still an answer. */
const said = res => res.json().catch(error => { if (error.code === 'visit_over') throw error; return {}; });

export async function fetchSetupStatus() {
  const res = await fetch(`${API_BASE}/setup/status`);
  if (!res.ok) return { setup_required: false };
  return res.json();
}

export async function fetchRecipes({ search='', category='', tags=[], status='', sort='default', favorites=false, folder='', page=1, per_page=60 }={}) {
  const params = new URLSearchParams();
  if (search) params.set('search', search);
  if (category) params.set('category', category);
  if (folder) params.set('folder', folder);
  if (tags.length) params.set('tags', tags.join(','));
  if (status) params.set('status', status);
  if (favorites) params.set('favorites', 'true');
  if (sort && sort !== 'default') params.set('sort', sort);
  params.set('page', page);
  params.set('per_page', per_page);
  const res = await fetch(`${API_BASE}/recipes?${params}`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load your patterns. Please try again.");
  // Returns { recipes, total, page, per_page, pages }
  return res.json();
}

// ── Instance branding ────────────────────────────────────────────────────────
export async function fetchBranding() {
  // The app waits for this before it shows anything, so an unreachable server must not hold it up.
  const res = await fetch(`${API_BASE}/branding`, { visit: null, signal: AbortSignal.timeout(8000) });
  if (!res.ok) throw new Error("We couldn't load the studio appearance. Please try again.");
  return res.json();
}

export async function saveBrandingTitle(title) {
  const res = await fetch(`${API_BASE}/admin/branding`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    credentials: 'include',
    body: JSON.stringify({ title }),
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't save the studio name. Please try again.");
  return data;
}

export async function uploadBrandingIcon(blob) {
  const form = new FormData();
  form.append('icon', blob, 'app-icon.png');
  const res = await fetch(`${API_BASE}/admin/branding/icon`, {
    method: 'POST',
    headers: authHeaders(),
    credentials: 'include',
    body: form,
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't save the studio icon. Please try again.");
  return data;
}

export async function deleteBrandingIcon() {
  const res = await fetch(`${API_BASE}/admin/branding/icon`, {
    method: 'DELETE',
    headers: authHeaders(),
    credentials: 'include',
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't reset the studio icon. Please try again.");
  return data;
}

export async function resetBranding() {
  const res = await fetch(`${API_BASE}/admin/branding/reset`, {
    method: 'POST',
    headers: authHeaders(),
    credentials: 'include',
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't reset the studio appearance. Please try again.");
  return data;
}
export async function fetchRecipe(id) {
  const res = await fetch(`${API_BASE}/recipes/${id}`, { headers: authHeaders() });
  if (!res.ok) throw new Error("This pattern is no longer available.");
  return res.json();
}
export async function checkDuplicate(files, title) {
  const fd = new FormData();
  fd.append('title', title);
  files.forEach(f => fd.append('files', f));
  const res = await fetch(`${API_BASE}/recipes/check-duplicate`, { method:'POST', headers: authHeaders(), body: fd });
  if (!res.ok) return { content_duplicates: [], title_duplicates: [] };
  return res.json();
}
export async function createRecipe(formData) {
  const res = await fetch(`${API_BASE}/recipes`, { method:'POST', headers: authHeaders(), body: formData });
  if (!res.ok) { const err = await said(res); throw new Error(err.detail || "We couldn't upload these files. Please try again."); }
  return res.json();
}
export async function fetchCategories() {
  const res = await fetch(`${API_BASE}/categories`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load categories. Please try again.");
  return res.json();
}
export async function fetchAllCategories() {
  const res = await fetch(`${API_BASE}/categories?all=true`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load categories. Please try again.");
  return res.json();
}
export async function fetchCategoryDetails() {
  const res = await fetch(`${API_BASE}/categories?all=true&details=true`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load categories. Please try again.");
  return res.json();
}
export async function fetchTags() {
  const res = await fetch(`${API_BASE}/tags`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load tags. Please try again.");
  return res.json();
}
export async function fetchAllTags() {
  const res = await fetch(`${API_BASE}/tags?all=true`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load tags. Please try again.");
  return res.json();
}
export async function fetchTagDetails() {
  const res = await fetch(`${API_BASE}/tags?all=true&details=true`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load tags. Please try again.");
  return res.json();
}
export async function addCategory(name) {
  const res = await fetch(`${API_BASE}/categories`, { method:'POST', headers:{'Content-Type':'application/json',...authHeaders()}, body: JSON.stringify({ name }) });
  if (!res.ok) throw new Error("We couldn't add category. Please try again.");
  return res.json();
}

export async function deleteCategory(name) {
  const res = await fetch(`${API_BASE}/categories/${encodeURIComponent(name)}`, { method:'DELETE', headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't delete category. Please try again.");
  return res.json();
}
export async function addTag(name) {
  const res = await fetch(`${API_BASE}/tags`, { method:'POST', headers:{'Content-Type':'application/json',...authHeaders()}, body: JSON.stringify({ name }) });
  if (!res.ok) throw new Error("We couldn't add tag. Please try again.");
  return res.json();
}

export async function deleteTag(name) {
  const res = await fetch(`${API_BASE}/tags/${encodeURIComponent(name)}`, { method:'DELETE', headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't delete tag. Please try again.");
  return res.json();
}
export async function fetchNavigationProgress() {
  const res = await fetch(`${API_BASE}/auth/navigation-progress`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load your reading place. Please try again.");
  return res.json();
}

export async function saveNavigationProgress(progress, visit) {
  const res = await fetch(`${API_BASE}/auth/navigation-progress`, {
    method: 'PUT',
    visit,
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(progress),
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't save your reading place. Please try again.");
  return data;
}
// Browser media requests authenticate with the HttpOnly session cookie.
export function thumbnailUrl(recipeId, cacheBust) {
  const base = `${API_BASE}/recipes/${recipeId}/thumbnail`;
  const params = new URLSearchParams();
  if (cacheBust) params.set('v', cacheBust);
  const qs = params.toString();
  return previewUrl(qs ? `${base}?${qs}` : base);
}
export function pdfUrl(recipeId) {
  return previewUrl(`${API_BASE}/recipes/${recipeId}/pdf`);
}
export function imageUrl(recipeId, filename, cacheBust) {
  const base = `${API_BASE}/recipes/${recipeId}/images/${filename}`;
  const params = new URLSearchParams();
  if (cacheBust) params.set('v', cacheBust);
  const qs = params.toString();
  return previewUrl(qs ? `${base}?${qs}` : base);
}

export async function rotateImage(recipeId, filename, direction) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/rotate-image`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ filename, direction }),
  });
  if (!res.ok) throw new Error("We couldn't rotate image. Please try again.");
  return res.json();
}

export async function cropImage(recipeId, filename, points) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/images/${encodeURIComponent(filename)}/crop`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ points }),
  });
  if (!res.ok) throw new Error("We couldn't crop image. Please try again.");
  return res.json();
}

export async function adjustImage(recipeId, filename, adjustments) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/images/${encodeURIComponent(filename)}/adjust`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(adjustments),
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't adjust image. Please try again.");
  return data;
}

export async function restoreOriginalImage(recipeId, filename) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/images/${encodeURIComponent(filename)}/restore-original`, {
    method: 'POST',
    headers: authHeaders(),
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't restore image. Please try again.");
  return data;
}

export async function deleteRecipeImage(recipeId, filename) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/images/${encodeURIComponent(filename)}`, {
    method: 'DELETE',
    headers: authHeaders(),
  });
  if (!res.ok) throw new Error("We couldn't delete image. Please try again.");
  return res.json();
}

export async function fetchTextVersion(recipeId) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/text-version`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load text version. Please try again.");
  return res.json();
}

export async function saveSettings(settings, visit) {
  const res = await fetch(`${API_BASE}/auth/settings`, {
    method: 'PUT',
    visit,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(settings),
  });
  if (!res.ok) throw new Error("We couldn't save settings. Please try again.");
}

export async function fetchViewerProgress(recipeId) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/viewer-progress`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load your reading place. Please try again.");
  return res.json();
}

export async function saveViewerProgress(recipeId, progress, { keepalive = false, visit } = {}) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/viewer-progress`, {
    method: 'PUT',
    visit,
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(progress),
    keepalive,
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't save your reading place. Please try again.");
  return data;
}

export async function fetchKnittingTools(recipeId) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/knitting-tools`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load your crafting tools. Please try again.");
  return res.json();
}

export async function saveKnittingTools(recipeId, data, { keepalive = false, visit } = {}) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/knitting-tools`, {
    method: 'PUT',
    visit,
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ data }),
    keepalive,
  });
  const response = await said(res);
  if (!res.ok) throw new Error(response.detail || "We couldn't save your crafting tools. Please try again.");
  return response;
}

export async function fetchUserKnittingTools() {
  const res = await fetch(`${API_BASE}/auth/knitting-tools`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load your crafting tools. Please try again.");
  return res.json();
}

export async function saveUserKnittingTools(data, { keepalive = false, visit } = {}) {
  const res = await fetch(`${API_BASE}/auth/knitting-tools`, {
    method: 'PUT',
    visit,
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ data }),
    keepalive,
  });
  const response = await said(res);
  if (!res.ok) throw new Error(response.detail || "We couldn't save your crafting tools. Please try again.");
  return response;
}


export async function fetchFormattedPrompt(language) {
  const res = await fetch(`${API_BASE}/admin/ai/chatgpt/prompt?language=${encodeURIComponent(language)}`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't open the prompt preview. Please try again.");
  return (await res.json()).prompt;
}

export async function fetchAIJobDiagnostics(jobId) {
  const res = await fetch(`${API_BASE}/admin/ai/chatgpt/jobs/${encodeURIComponent(jobId)}/diagnostics`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load the diagnostic details. Please try again.");
  return res.json();
}

export async function generateTextVersion(recipeId, language) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/text-version/generate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ language }),
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't generate text version. Please try again.");
  return data;
}

export async function createTextVersionJob(recipeId, language) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/text-version/jobs`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ language }),
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't queue text generation. Please try again.");
  return data;
}

async function chatgptRequest(path = '', options = {}) {
  const res = await fetch(`${API_BASE}/admin/ai/chatgpt${path}`, {
    ...options, headers: { ...authHeaders(), ...(options.headers || {}) },
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || 'connection_failed');
  return data;
}

export const fetchChatGPTConnection = () => chatgptRequest();
export const beginChatGPTSetup = () => chatgptRequest('/setup', { method: 'POST' });
export const refreshChatGPTModels = () => chatgptRequest('/models', { method: 'POST' });
export const disconnectChatGPT = () => chatgptRequest('', { method: 'DELETE' });
export function importChatGPTConnection(file) {
  const body = new FormData();
  body.append('file', file);
  return chatgptRequest('/import', { method: 'POST', body });
}
export async function downloadChatGPTHelper() {
  const res = await fetch(`${API_BASE}/admin/ai/chatgpt/helper`, { headers: authHeaders() });
  if (!res.ok) throw new Error('helper_unavailable');
  return res.blob();
}
export async function approveSubscriptionJob(job) {
  const res = await fetch(`${API_BASE}/work-queue/ai/${job.id}/approve`, {
    method: 'POST', headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ approval_token: job.approval_token }),
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || 'provider_error');
  return data;
}

export async function fetchReviewSession(recipeId) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/review-session`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load your review. Please try again.");
  return res.json();
}

export async function saveReviewPage(sessionId, pageId, reviewedText, status = 'draft') {
  const res = await fetch(`${API_BASE}/review-sessions/${sessionId}/pages/${pageId}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ reviewed_text: reviewedText, status }),
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't save this review page. Please try again.");
  return data;
}

export async function pauseReviewSession(sessionId) {
  const res = await fetch(`${API_BASE}/review-sessions/${sessionId}/pause`, { method: 'POST', headers: authHeaders() });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't pause review. Please try again.");
  return data;
}

export async function cancelReviewSession(sessionId) {
  const res = await fetch(`${API_BASE}/review-sessions/${sessionId}/cancel`, { method: 'POST', headers: authHeaders() });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't cancel review. Please try again.");
  return data;
}

export async function completeReviewSession(sessionId) {
  const res = await fetch(`${API_BASE}/review-sessions/${sessionId}/complete`, { method: 'POST', headers: authHeaders() });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't complete review. Please try again.");
  return data;
}

export async function createReviewDiagram(sessionId, pageId, payload) {
  const res = await fetch(`${API_BASE}/review-sessions/${sessionId}/pages/${pageId}/diagrams`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(payload),
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't create diagram. Please try again.");
  return data;
}

export async function createReviewLegend(sessionId, pageId, payload) {
  const res = await fetch(`${API_BASE}/review-sessions/${sessionId}/pages/${pageId}/legends`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(payload),
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't create legend. Please try again.");
  return data;
}

export function reviewAssetUrl(recipeId, assetPath) {
  return previewUrl(`${API_BASE}/recipes/${recipeId}/review-assets/${assetPath}`);
}

export async function fetchWorkQueue() {
  const res = await fetch(`${API_BASE}/work-queue`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load the work queue. Please try again.");
  return res.json();
}

export async function cancelAIJob(jobId) {
  const res = await fetch(`${API_BASE}/work-queue/ai/${jobId}/cancel`, {
    method: 'POST',
    headers: authHeaders(),
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't cancel this AI request. Please try again.");
  return data;
}

export async function dismissAIJob(jobId) {
  const res = await fetch(`${API_BASE}/work-queue/ai/${jobId}/dismiss`, {
    method: 'POST',
    headers: authHeaders(),
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't dismiss this AI request. Please try again.");
  return data;
}

// Annotations
export async function fetchAnnotations(recipeId, pageKey) {
  const res = await fetch(
    `${API_BASE}/recipes/${recipeId}/annotations/${encodeURIComponent(pageKey)}`,
    { headers: authHeaders() }
  );
  if (!res.ok) throw new Error("We couldn't load annotations. Please try again.");   // an empty page could be saved over the drawing
  const data = await res.json();
  return data.strokes || [];
}

export async function saveAnnotations(recipeId, pageKey, strokes, visit) {
  const res = await fetch(
    `${API_BASE}/recipes/${recipeId}/annotations/${encodeURIComponent(pageKey)}`,
    {
      method: 'PUT',
      visit,
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({ strokes }),
    }
  );
  if (!res.ok) throw new Error("We couldn't save annotations. Please try again.");
  return res.json();
}

export async function clearAnnotations(recipeId, pageKey) {
  const res = await fetch(
    `${API_BASE}/recipes/${recipeId}/annotations/${encodeURIComponent(pageKey)}`,
    { method: 'DELETE', headers: authHeaders() }
  );
  if (!res.ok) throw new Error("We couldn't clear annotations. Please try again.");
  return res.json();
}

// Set custom thumbnail
export async function setThumbnail(recipeId, source, filename) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/set-thumbnail`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ source, filename }),
  });
  if (!res.ok) throw new Error("We couldn't set thumbnail. Please try again.");
  return res.json();
}

// PDF page images
export async function fetchPdfPages(recipeId) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/pdf-pages`, { headers: authHeaders() });
  if (!res.ok) return { pages: [] };
  return res.json();
}
export async function convertPdf(recipeId) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/convert-pdf`, {
    method: 'POST', headers: authHeaders()
  });
  if (!res.ok) throw new Error("We couldn't convert this pattern. Please try again.");
  return res.json();
}
export async function convertImagesToPdf(recipeId) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/convert-images-to-pdf`, {
    method: 'POST', headers: authHeaders()
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't make this PDF. Please try again.");
  return data;
}
export function pdfPageUrl(recipeId, filename) {
  return previewUrl(`${API_BASE}/recipes/${recipeId}/pdf-pages/${filename}`);
}
export async function finalizeRecipeUpload(recipeId) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/finalize-upload`, {
    method: 'POST', headers: authHeaders()
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't finalize upload. Please try again.");
  return data;
}

// Project sessions
export async function finishProject(recipeId, sessionId = null) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/finish`, {
    method: 'POST',
    headers: { ...authHeaders(), 'Content-Type': 'application/json' },
    body: JSON.stringify(sessionId ? { session_id: sessionId } : {}),
  });
  if (!res.ok) throw new Error("We couldn't finish project. Please try again.");
  return res.json();
}

export async function clearSessions(recipeId) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/sessions`, {
    method: 'DELETE', headers: authHeaders()
  });
  if (!res.ok) throw new Error("We couldn't clear sessions. Please try again.");
  return res.json();
}

export async function updateProjectSession(recipeId, sessionId, payload) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/sessions/${sessionId}`, {
    method: 'PUT',
    headers: { ...authHeaders(), 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't update this project. Please try again.");
  return data;
}

export async function reopenProjectSession(recipeId, sessionId) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/sessions/${sessionId}/reopen`, {
    method: 'POST',
    headers: authHeaders(),
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't reopen this project. Please try again.");
  return data;
}

export async function deleteProjectSession(recipeId, sessionId) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/sessions/${sessionId}`, {
    method: 'DELETE',
    headers: authHeaders(),
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't delete this project. Please try again.");
  return data;
}

// ── Yarn API ──────────────────────────────────────────────────────────────────
export async function fetchYarns({ search = '', field = '', filterColour = '', filterWoolType = '', filterSeller = '' } = {}) {
  const params = new URLSearchParams();
  if (search)         params.set('search', search);
  if (field)          params.set('field', field);
  if (filterColour)   params.set('filter_colour', filterColour);
  if (filterWoolType) params.set('filter_wool_type', filterWoolType);
  if (filterSeller)   params.set('filter_seller', filterSeller);
  const res = await fetch(`${API_BASE}/yarns?${params}`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load your yarns. Please try again.");
  return res.json();
}

export async function fetchYarnAutocomplete(field) {
  const res = await fetch(`${API_BASE}/yarns/autocomplete?field=${field}`, { headers: authHeaders() });
  if (!res.ok) return [];
  const data = await res.json();
  return data.values || [];
}

export async function fetchYarn(id) {
  const res = await fetch(`${API_BASE}/yarns/${id}`, { headers: authHeaders() });
  if (!res.ok) throw new Error("This yarn is no longer available.");
  return res.json();
}

export async function createYarn(formData) {
  const res = await fetch(`${API_BASE}/yarns`, {
    method: 'POST',
    headers: { 'X-Session-Token': getToken() || '' },
    body: formData,
  });
  if (!res.ok) throw new Error("We couldn't create this yarn. Please try again.");
  return res.json();
}

export async function updateYarn(id, formData) {
  const res = await fetch(`${API_BASE}/yarns/${id}`, {
    method: 'PUT',
    headers: { 'X-Session-Token': getToken() || '' },
    body: formData,
  });
  if (!res.ok) throw new Error("We couldn't update this yarn. Please try again.");
  return res.json();
}

async function deletionError(res, message) {
  const answer = await said(res);
  return Object.assign(new Error(message), { code: answer.detail?.code });
}

export async function deleteYarn(id) {
  const res = await fetch(`${API_BASE}/yarns/${id}`, {
    method: 'DELETE', headers: authHeaders()
  });
  if (!res.ok) throw await deletionError(res, "We couldn't delete this yarn. Please try again.");
  return res.json();
}

export function yarnImageUrl(yarnId) {
  return previewUrl(`${API_BASE}/yarns/${yarnId}/image`);
}

export function yarnColourImageUrl(yarnId, colourId) {
  return previewUrl(`${API_BASE}/yarns/${yarnId}/colours/${colourId}/image`);
}

export async function addYarnColour(yarnId, formData) {
  const res = await fetch(`${API_BASE}/yarns/${yarnId}/colours`, {
    method: 'POST',
    headers: authHeaders(),
    body: formData,
  });
  if (!res.ok) throw new Error("We couldn't add colour. Please try again.");
  return res.json();
}

export async function deleteYarnColour(yarnId, colourId) {
  const res = await fetch(`${API_BASE}/yarns/${yarnId}/colours/${colourId}`, {
    method: 'DELETE',
    headers: authHeaders(),
  });
  if (!res.ok) throw await deletionError(res, "We couldn't delete colour. Please try again.");
  return res.json();
}

export async function scrapeYarnUrl(url) {
  const res = await fetch(`${API_BASE}/yarns/scrape`, {
    method: 'POST',
    headers: { ...authHeaders(), 'Content-Type': 'application/json' },
    body: JSON.stringify({ url }),
  });
  if (!res.ok) {
    const err = await said(res);
    throw new Error(err.detail || "We couldn't fetch this address. Please try again.");
  }
  return res.json();
}

// ── Inventory ─────────────────────────────────────────────────────────────────

export async function createInventoryItem(data) {
  const res = await fetch(`${API_BASE}/inventory`, {
    method: 'POST',
    headers: { ...authHeaders(), 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error("We couldn't create item. Please try again.");
  return res.json();
}

// ── Bulk Import ───────────────────────────────────────────────────────────────

// ── Bulk Import API ───────────────────────────────────────────────────────────

/** Return all currently staged (pending) items so the wizard can resume. */
export async function getImportQueue() {
  const res = await fetch(`${API_BASE}/import/queue`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't fetch your waiting imports. Please try again.");
  return res.json(); // { items: [...], count: N }
}

/** Save a custom image order for an image-type recipe. */
export async function saveImageOrder(recipeId, order) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/image-order`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ order }),
  });
  if (!res.ok) throw new Error("We couldn't save image order. Please try again.");
  return res.json();
}

export async function saveFeedback(recipeId, payload) {
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/feedback`, {
    method: 'POST',
    headers: { ...authHeaders(), 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error("We couldn't save feedback. Please try again.");
  return res.json();
}

// ── GitHub release notes ─────────────────────────────────────────────────────
export async function listReleases() {
  const res = await fetch(`${API_BASE}/releases`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load the release notes. Please try again.");
  return res.json();
}
export async function fetchLatestRelease() {
  const res = await fetch(`${API_BASE}/releases/latest`, { headers: authHeaders() });
  if (!res.ok) return { release: null };
  return res.json();
}
export async function fetchPendingReleases() {
  const res = await fetch(`${API_BASE}/releases/pending`, { headers: authHeaders() });
  if (!res.ok) return [];
  return res.json();
}
export async function dismissRelease(id) {
  const res = await fetch(`${API_BASE}/releases/${id}/dismiss`, {
    method: 'POST', headers: authHeaders()
  });
  if (!res.ok) throw new Error("We couldn't dismiss these release notes. Please try again.");
  return res.json();
}
export async function syncReleases() {
  const res = await fetch(`${API_BASE}/admin/releases/sync`, {
    method: 'POST', headers: authHeaders()
  });
  if (!res.ok) throw new Error("We couldn't sync the release notes. Please try again.");
  return res.json();
}

// ── Admin: logs ───────────────────────────────────────────────────────────────
export async function fetchLogs(lines = 200, source = 'all') {
  const res = await fetch(`${API_BASE}/admin/logs?lines=${lines}&source=${source}`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't fetch logs. Please try again.");
  return res.json();
}

export async function fetchUserActions({ limit = 200, action = '', user = '' } = {}) {
  const params = new URLSearchParams({ limit: String(limit) });
  if (action) params.set('action', action);
  if (user) params.set('user', user);
  const res = await fetch(`${API_BASE}/admin/user-actions?${params.toString()}`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't fetch the activity log. Please try again.");
  return res.json();
}

// ── Admin: AI settings ───────────────────────────────────────────────────────
export async function fetchAISettings() {
  const res = await fetch(`${API_BASE}/admin/ai`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load AI settings. Please try again.");
  return res.json();
}
export async function saveAISettings(data) {
  const res = await fetch(`${API_BASE}/admin/ai`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(data),
  });
  const result = await said(res);
  if (!res.ok) throw new Error(result.detail || "We couldn't save AI settings. Please try again.");
  return result;
}
export async function fetchAIModels(data) {
  const res = await fetch(`${API_BASE}/admin/ai/models`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(data),
  });
  const result = await said(res);
  if (!res.ok) throw new Error(result.detail || "We couldn't fetch the AI models. Please try again.");
  return result;
}
export async function testAISettings(data) {
  const res = await fetch(`${API_BASE}/admin/ai/test`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(data),
  });
  const result = await said(res);
  if (!res.ok) throw new Error(result.detail || "We couldn't complete the AI connection check. Please check the settings and try again.");
  return result;
}

// ── Admin: recipe PDF settings ──────────────────────────────────────────────────
export async function fetchRecipeSettings() {
  const res = await fetch(`${API_BASE}/admin/recipes`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load the pattern settings. Please try again.");
  return res.json();
}
export async function saveRecipeSettings(data) {
  const res = await fetch(`${API_BASE}/admin/recipes`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(data),
  });
  const result = await said(res);
  if (!res.ok) throw new Error(result.detail || "We couldn't save the pattern settings. Please try again.");
  return result;
}
export async function startPdfMigration() {
  const res = await fetch(`${API_BASE}/admin/recipes/migrate-to-pdf`, {
    method: 'POST', headers: authHeaders()
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't start the conversion. Please try again.");
  return data;
}
export async function fetchPdfMigrationStatus() {
  const res = await fetch(`${API_BASE}/admin/recipes/migrate-to-pdf/status`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load the conversion progress. Please try again.");
  return res.json();
}
export async function cancelPdfMigration() {
  const res = await fetch(`${API_BASE}/admin/recipes/migrate-to-pdf/cancel`, {
    method: 'POST', headers: authHeaders()
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't cancel the conversion. Please try again.");
  return data;
}

// ── Statistics ───────────────────────────────────────────────────────
export async function fetchStats(aiRange = 'all') {
  const params = new URLSearchParams();
  if (aiRange) params.set('ai_range', aiRange);
  const query = params.toString();
  const res = await fetch(`${API_BASE}/stats${query ? `?${query}` : ''}`, { headers: authHeaders() });
  if (!res.ok) throw new Error("We couldn't load the statistics. Please try again.");
  return res.json();
}

export async function resetAIStats(range = 'all') {
  const res = await fetch(`${API_BASE}/stats/ai/reset`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ range }),
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't reset the AI statistics. Please try again.");
  return data;
}

// ── Add images to existing recipe ────────────────────────────────────
export async function addImagesToRecipe(recipeId, files) {
  const fd = new FormData();
  for (const file of files) fd.append('files', file);
  const res = await fetch(`${API_BASE}/recipes/${recipeId}/add-images`, {
    method: 'POST',
    headers: authHeaders(),
    body: fd,
  });
  const data = await said(res);
  if (!res.ok) throw new Error(data.detail || "We couldn't add images. Please try again.");
  return data;
}

import {browserStorage} from './preview.mjs';
import { forgetPlacedInTab, markPlacedInTab } from '../projects/placed.ts';
/**
 * AppContext.js
 * Global state that every component in the app can read.
 * Stores: logged-in user, theme (light/dark), language, currency (NOK/USD/GBP/HUF/EUR), background
 *
 * Usage in any component:
 *   const { user, theme, language, currency, currencySymbol, t, login, logout } = useApp();
 */

import React, { createContext, useContext, useState, useEffect, useLayoutEffect, useCallback, useRef } from 'react';
import { isSupportedLanguage, useT } from './translations';
import { fetchBranding, saveSettings } from './api';
import { endServerSession, identify, leaveDevice, remember, setCurrentUser, watchSession } from '../offline/session';
import { currentVisit, isCurrent, showVisit } from '../offline/visit.ts';
import { closeProjects, resumeWaiting } from '../projects/api';
import { stopDownloads } from '../offline/keep';

const AppContext = createContext(null);
const DEFAULT_BRANDING = {
  title: 'Stitch Studio',
  icon_url: '/brand-logo.png',
  favicon_url: '/favicon-32.png',
  apple_touch_icon_url: '/apple-touch-icon.png',
  features: { ai: false },
  has_custom_title: false,
  has_custom_icon: false,
  version: 'default',
};

// Map currency code → symbol
export const CURRENCY_SYMBOLS = { NOK: 'kr', USD: '$', GBP: '£', HUF: 'Ft', EUR: '€' };
export const CURRENCIES = [
  { code: 'NOK', label: 'kr · Norwegian Krone' },
  { code: 'USD', label: '$ · US Dollar' },
  { code: 'GBP', label: '£ · British Pound' },
  { code: 'HUF', label: 'Ft · Hungarian Forint' },
  { code: 'EUR', label: '€ · Euro' },
];

function normalizeBackground(background) {
  if (!background || background === 'default' || background === 'floral-light' || background === 'floral-dark') {
    return 'floral';
  }
  if (background === 'realistic-light' || background === 'realistic-dark') {
    return 'realistic';
  }
  return background;
}

function normalizeLanguage(language) {
  return isSupportedLanguage(language) ? language : 'en';
}

// Nobody is signed in yet, so the browser says which language is read here. Norwegian has three codes.
function browserLanguage() {
  return (navigator.languages || []).map(code => code.split('-')[0].replace(/^n[bn]$/, 'no')).find(isSupportedLanguage);
}

export function AppProvider({ children }) {
  const [user, setUser]               = useState(null);
  const [visit, setVisit]             = useState(currentVisit);
  const [theme, setTheme]             = useState('light');
  const [colourTheme, setColourTheme] = useState('studio');
  const [background, setBackground]   = useState('soft-paper');
  const [language, setLanguage]       = useState(() => normalizeLanguage(browserLanguage()));
  const [currency, setCurrency]       = useState('NOK');
  const [loading, setLoading]         = useState(true);
  const [brandingLoading, setBrandingLoading] = useState(true);
  const [branding, setBranding]       = useState(DEFAULT_BRANDING);
  const [setupRequired, setSetupRequired] = useState(false);
  // Why the sign-in page is shown, when it is not simply the first visit.
  const [signInNote, setSignInNote]   = useState({ reason: null, waiting: false });
  const [signingOut, setSigningOut]   = useState(false);

  // Before the new pages ask for anything.
  useLayoutEffect(() => showVisit(visit), [visit]);

  const t = useT(language);
  const userIdRef = useRef(null);
  userIdRef.current = user?.id ?? null;

  // Map the currency code to its symbol for convenient use in components
  const currencySymbol = CURRENCY_SYMBOLS[currency] || currency;

  // Apply light/dark mode to document root
  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
  }, [theme]);

  // Screen readers and hyphenation need the language of the page
  useEffect(() => { document.documentElement.lang = language; }, [language]);

  // Apply colour theme to document root
  useEffect(() => {
    document.documentElement.setAttribute('data-colour-theme', colourTheme);
  }, [colourTheme]);

  useEffect(() => {
    document.documentElement.setAttribute('data-background', background);
  }, [background]);

  const applyBranding = useCallback((next) => {
    setBranding({ ...DEFAULT_BRANDING, ...(next || {}) });
  }, []);

  const refreshBranding = useCallback(async () => {
    const next = await fetchBranding();
    applyBranding(next);
    return next;
  }, [applyBranding]);

  useEffect(() => {
    refreshBranding()
      .catch(() => applyBranding(DEFAULT_BRANDING))
      .finally(() => setBrandingLoading(false));
  }, [refreshBranding, applyBranding]);

  useEffect(() => {
    document.title = branding.title || DEFAULT_BRANDING.title;
    const updateLink = (id, rel, href, sizes) => {
      let link = document.getElementById(id);
      if (!link) {
        link = document.createElement('link');
        link.id = id;
        link.rel = rel;
        document.head.appendChild(link);
      }
      link.href = href;
      if (sizes) link.sizes = sizes;
    };
    updateLink('app-favicon', 'icon', branding.favicon_url, '32x32');
    updateLink('app-apple-touch-icon', 'apple-touch-icon', branding.apple_touch_icon_url, '180x180');
  }, [branding]);

  const applyUser = useCallback((userData) => {
    setCurrentUser(userData ? userData.id : null);
    setVisit(currentVisit());
    // Pages load everything again for a new record, and lose what is being typed. Confirming the same one changes nothing.
    setUser(before => (JSON.stringify(before) === JSON.stringify(userData) ? before : userData));
    setTheme(userData?.theme || 'light');
    setColourTheme(userData?.colour_theme || 'studio');
    setBackground(normalizeBackground(userData?.background || 'soft-paper'));
    setLanguage(normalizeLanguage(userData ? userData.language : browserLanguage()));
    setCurrency(userData?.currency || 'NOK');
  }, []);

  // The server's answer, or what this device remembers while there is none.
  const applyIdentity = useCallback((identity) => {
    setSetupRequired(identity.kind === 'setup');
    if (identity.kind === 'user') { applyUser(identity.user); return; }
    closeProjects();
    stopDownloads();
    applyUser(null);
    setSigningOut(false);
    setSignInNote(identity.kind === 'sign_in' ? { reason: identity.reason, waiting: identity.waiting } : { reason: null, waiting: false });
  }, [applyUser]);

  useEffect(() => {
    let current = true;
    identify().then(identity => { if (current) { applyIdentity(identity); setLoading(false); } });
    const stop = watchSession(
      identity => { if (current) applyIdentity(identity); },
      () => { const id = userIdRef.current; if (id) resumeWaiting(id); },
    );
    return () => { current = false; stop(); };
  }, [applyIdentity]);

  const login = useCallback(async (userData) => {
    browserStorage().removeItem('knitting_token');
    const sameUser = userIdRef.current === userData.id;
    forgetPlacedInTab();   // ST-164: signing in opens the start page, not the last tab's place
    // ST-173: signed in again on top of open work, this tab stays where it is, so a reload keeps that place.
    if (sameUser) markPlacedInTab(userData.id);
    await remember(userData);
    setSetupRequired(false);
    applyUser(userData);
    if (sameUser) resumeWaiting(userData.id);   // signed in again on top of open work
  }, [applyUser]);

  // Signing out removes private copies from this device, so unsent work needs a decision first.
  const logout = useCallback(() => setSigningOut(true), []);
  const cancelLogout = useCallback(() => setSigningOut(false), []);
  // `discard`: the person was asked about unsent work and gave it up. False when there is some that they have not seen.
  const finishLogout = useCallback(async (discard) => {
    const id = userIdRef.current;
    const left = id ? await leaveDevice(id, discard) : 'left';
    if (left === 'waiting') return false;
    closeProjects();
    stopDownloads();
    setCurrentUser(null);
    applyIdentity({ kind: 'sign_in', reason: await endServerSession(), waiting: false });
    return true;
  }, [applyIdentity]);

  const updateSettings = useCallback(async (newTheme, newLanguage, newCurrency, newColourTheme, newBackground) => {
    // Use current values as fallback if not provided
    const ct = newColourTheme || colourTheme;
    const bg = normalizeBackground(newBackground || background);
    try {
      const nextLanguage = normalizeLanguage(newLanguage);
      await saveSettings({ theme: newTheme, language: nextLanguage, currency: newCurrency, colour_theme: ct, background: bg }, visit);
      if (!isCurrent(visit)) return;
      setTheme(newTheme);
      setLanguage(nextLanguage);
      setCurrency(newCurrency);
      setColourTheme(ct);
      setBackground(bg);
      setUser(u => ({ ...u, theme: newTheme, language: nextLanguage, currency: newCurrency, colour_theme: ct, background: bg }));
    } catch (e) {
      console.error('Failed to save settings', e);
    }
  }, [background, colourTheme, visit]);

  return (
    <AppContext.Provider value={{
      user, visit, theme, colourTheme, background, language, currency, currencySymbol, t,
      branding, refreshBranding, applyBranding,
      loading: loading || brandingLoading, setupRequired, signInNote, signingOut, login, logout, cancelLogout, finishLogout, updateSettings
    }}>
      {children}
    </AppContext.Provider>
  );
}

export function useApp() {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('useApp must be used inside AppProvider');
  return ctx;
}

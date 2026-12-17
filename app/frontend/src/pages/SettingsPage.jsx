/**
 * SettingsPage.js
 * User settings (appearance, account, about) + admin panel (users, backups, logs, mail).
 * Admin sections are only rendered when user.is_admin === true.
 */

import React, { useState, useEffect, useRef, useCallback } from 'react';
import {
  Sun, Moon, Lock, Users, X, ChevronLeft, ChevronRight, LogOut, Terminal, Mail,
  RefreshCw, Send, CheckCircle, XCircle, Smartphone, Pencil, Palette, Bot, ExternalLink,
  Github, ImagePlus, RotateCcw, FileText, HardDriveDownload, Info, DoorOpen,
} from 'lucide-react';
import { CURRENCIES, useApp } from '../utils/AppContext';
import { getLanguageLocale, LANGUAGE_OPTIONS } from '../utils/translations';
import {
  fetchLogs, fetchMailSettings, saveMailSettings, testMail, testMailTemplate,
  listReleases, syncReleases,
  fetchAISettings, saveAISettings, fetchAIModels, testAISettings,
  saveBrandingTitle, uploadBrandingIcon, deleteBrandingIcon, resetBranding,
  fetchRecipeSettings, saveRecipeSettings,
  startPdfMigration, fetchPdfMigrationStatus, cancelPdfMigration,
  fetchFormattedPrompt,
} from '../utils/api';
import TranscriptionControls, { supportsNoReasoning } from '../components/TranscriptionControls';
import { Dialog, useDirty } from '../components/dialog.tsx';
import './SettingsPage.css';
import ChatGPTConnectionPanel from '../components/ChatGPTConnectionPanel';
import { changePassword, confirmTwoFactor, problemText, startTwoFactor, stopTwoFactor } from '../household/api';
import BackupSection from '../household/BackupSection';
import NewPassword, { useNewPassword } from '../household/NewPassword';
import UsersSection from '../household/UsersSection';
import AccessSection from '../access/AccessSection';
import AboutSection from '../about/AboutSection';

export default function SettingsPage({ onBack }) {
  const { user, t, branding } = useApp();
  const [activeSection, setActiveSection] = useState('appearance');
  const [mobileSectionOpen, setMobileSectionOpen] = useState(false);
  const [applicants, setApplicants] = useState(user?.applicants_waiting || 0);

  const navItems = [
    { id: 'appearance', icon: <Sun size={18} />,        label: t('appearance'), sub: t('settingsAppearanceSub') },
    { id: 'account',    icon: <Lock size={18} />,       label: t('account'), sub: t('settingsAccountSub') },
    { id: 'about',      icon: <Info size={18} />,       label: t('settingsAbout'), sub: t('settingsAboutSub') },
    ...(user?.is_admin ? [
      { id: 'users',         icon: <Users size={18} />,       label: t('userManagement'), sub: t('settingsUsersSub'), adminDivider: true, count: applicants },
      { id: 'access',        icon: <DoorOpen size={18} />,    label: t('accessTitle'), sub: t('accessSub') },
      { id: 'backups',       icon: <HardDriveDownload size={18} />, label: t('backups'), sub: t('settingsBackupsSub') },
      { id: 'logs',          icon: <Terminal size={18} />,    label: t('adminLogs'), sub: t('settingsLogsSub') },
      { id: 'mail',          icon: <Mail size={18} />,        label: t('adminMail'), sub: t('settingsMailSub') },
      ...(branding.features?.ai ? [{ id: 'ai', icon: <Bot size={18} />, label: t('adminAI'), sub: t('settingsAISub') }] : []),
      { id: 'recipes',       icon: <FileText size={18} />,    label: t('adminRecipes'), sub: t('settingsRecipesSub') },
    ] : []),
  ];
  const activeItem = navItems.find(item => item.id === activeSection);
  const openSection = (id) => {
    setActiveSection(id);
    setMobileSectionOpen(true);
  };
  const handleTopBack = () => {
    if (mobileSectionOpen) {
      setMobileSectionOpen(false);
      return;
    }
    onBack();
  };

  return (
    <div className={`settings-page ${mobileSectionOpen ? 'settings-page--section-open' : ''}`}>
      <div className="settings-topbar">
        <button className="settings-back" onClick={handleTopBack}>
          <ChevronLeft size={20} />
          <span>{mobileSectionOpen ? t('settings') : t('backToLibrary')}</span>
        </button>
        <h1 className="settings-title">{mobileSectionOpen ? activeItem?.label : t('settings')}</h1>
        <div style={{ width: 80 }} />
      </div>

      <div className="settings-body">
        <div className="settings-mobile-index">
          {navItems.map((item) => (
            <React.Fragment key={item.id}>
              {item.adminDivider && (
                <div className="settings-mobile-divider">{t('adminPanel')}</div>
              )}
              <button className="settings-mobile-row" onClick={() => openSection(item.id)}>
                <span className="settings-mobile-row-icon">{item.icon}</span>
                <span className="settings-mobile-row-copy">
                  <span>{item.label}</span>
                  <small>{item.sub}</small>
                </span>
                {item.count > 0 && <b className="settings-count" title={t('requests')}>{item.count}</b>}
                <ChevronRight size={18} />
              </button>
            </React.Fragment>
          ))}
        </div>

        <nav className="settings-nav" aria-label={t('settings')}>
          {navItems.map((item, i) => (
            <React.Fragment key={item.id}>
              {item.adminDivider && (
                <div className="settings-nav-divider">
                  <span>{t('adminPanel')}</span>
                </div>
              )}
              <button
                className={`settings-nav-btn ${activeSection === item.id ? 'active' : ''}`}
                onClick={() => setActiveSection(item.id)}
                aria-current={activeSection === item.id ? 'true' : undefined}
              >
                {item.icon}
                <span>{item.label}</span>
                {item.count > 0 && <b className="settings-count" title={t('requests')}>{item.count}</b>}
              </button>
            </React.Fragment>
          ))}
        </nav>

        <div className="settings-content">
          {activeSection === 'appearance' && <AppearanceSection />}
          {activeSection === 'account'    && <AccountSection />}
          {activeSection === 'about'      && <AboutSection />}
          {user?.is_admin && activeSection === 'users'         && <UsersSection onWaiting={setApplicants} />}
          {user?.is_admin && activeSection === 'access'        && <AccessSection />}
          {user?.is_admin && activeSection === 'backups'       && <BackupSection />}
          {user?.is_admin && activeSection === 'logs'          && <LogsSection />}
          {user?.is_admin && activeSection === 'mail'          && <MailSection />}
          {user?.is_admin && activeSection === 'ai'            && <AISection />}
          {user?.is_admin && activeSection === 'recipes'       && <RecipesSection />}
          {user?.is_admin && activeSection === 'announcements' && <AnnouncementsSection />}
        </div>
      </div>
    </div>
  );
}

/* ─── Appearance Section ──────────────────────────────────────────────────── */

const COLOUR_THEMES = [
  { id: 'studio',     labelKey: 'themeStudio',     bg: '#f8f4ea', card: '#fffdf8', accent: '#55785a', bgDark: '#1a1b17', cardDark: '#22241f', accentDark: '#a3c2a0', flowerColour: '#b5687a', flowerColourDark: '#dc9dac' },
  { id: 'terracotta', labelKey: 'themeTerracotta', bg: '#f5f0e8', card: '#ffffff', accent: '#c4714a', bgDark: '#1c1410', cardDark: '#221810', accentDark: '#d4876a', flowerColour: '#c4714a', flowerColourDark: '#d4876a' },
  { id: 'rose',       labelKey: 'themeRose',       bg: '#fdf5f6', card: '#ffffff', accent: '#c2637a', bgDark: '#1e1216', cardDark: '#241418', accentDark: '#e08898', flowerColour: '#c2637a', flowerColourDark: '#e08898' },
  { id: 'lavender',   labelKey: 'themeLavender',   bg: '#f7f4fc', card: '#ffffff', accent: '#8b6cae', bgDark: '#16121e', cardDark: '#1c1626', accentDark: '#b094d4', flowerColour: '#8b6cae', flowerColourDark: '#b094d4' },
  { id: 'sage',       labelKey: 'themeSage',       bg: '#f4f7f3', card: '#ffffff', accent: '#5a8c6a', bgDark: '#111a13', cardDark: '#152018', accentDark: '#7aaa8a', flowerColour: '#5a8c6a', flowerColourDark: '#7aaa8a' },
  { id: 'berry',      labelKey: 'themeBerry',      bg: '#fcf4fa', card: '#ffffff', accent: '#8e3a6e', bgDark: '#1a1020', cardDark: '#201226', accentDark: '#c874a8', flowerColour: '#8e3a6e', flowerColourDark: '#c874a8' },
  { id: 'ocean',      labelKey: 'themeOcean',      bg: '#e8f5f5', card: '#ffffff', accent: '#2d6a6a', bgDark: '#0e2a2a', cardDark: '#0e1f1f', accentDark: '#6eb0b0', flowerColour: '#2d6a6a', flowerColourDark: '#6eb0b0' },
  { id: 'willow',     labelKey: 'themeWillow',     bg: '#f4f6f0', card: '#ffffff', accent: '#6b7a4a', bgDark: '#11160e', cardDark: '#121910', accentDark: '#96a868', flowerColour: '#6b7a4a', flowerColourDark: '#96a868' },
];

const BACKGROUNDS = [
  { id: 'floral', labelKey: 'backgroundFloral', subKey: 'backgroundFloralSub' },
  { id: 'realistic', labelKey: 'backgroundRealistic', subKey: 'backgroundRealisticSub' },
  { id: 'plain-white', labelKey: 'backgroundPlainWhite', subKey: 'backgroundPlainWhiteSub' },
  { id: 'cotton', labelKey: 'backgroundCotton', subKey: 'backgroundCottonSub' },
  { id: 'soft-paper', labelKey: 'backgroundSoftPaper', subKey: 'backgroundSoftPaperSub' },
  { id: 'warm-linen', labelKey: 'backgroundWarmLinen', subKey: 'backgroundWarmLinenSub' },
];

function normalizeBackgroundId(id) {
  if (id === 'default' || id === 'floral-light' || id === 'floral-dark') return 'floral';
  if (id === 'realistic-light' || id === 'realistic-dark') return 'realistic';
  return id;
}

function ThemeSwatch({ themeData, isSelected, isDark, onClick }) {
  const { t } = useApp();
  const bg     = isDark ? themeData.bgDark     : themeData.bg;
  const card   = isDark ? themeData.cardDark   : themeData.card;
  const accent = isDark ? themeData.accentDark : themeData.accent;
  const fc     = isDark ? themeData.flowerColourDark : themeData.flowerColour;

  return (
    <button className={`theme-swatch ${isSelected ? 'selected' : ''}`} onClick={onClick} aria-label={t(themeData.labelKey)} aria-pressed={isSelected}>
      <div className="swatch-preview" style={{ background: bg }}>
        <div className="swatch-header" style={{ background: card, borderBottom: `1px solid ${accent}22` }}>
          <div className="swatch-dot" style={{ background: accent }} />
          <div className="swatch-line short" style={{ background: accent + '55' }} />
        </div>
        <div className="swatch-grid">
          {[0,1,2,3].map(i => (
            <div key={i} className="swatch-card" style={{ background: card, boxShadow: `0 1px 4px ${accent}22` }}>
              {i === 0 && (
                <svg viewBox="0 0 20 20" width="14" height="14" style={{ margin: '2px auto', display: 'block' }}>
                  <circle cx="10" cy="10" r="3" fill={fc} opacity="0.9" />
                  <circle cx="10" cy="4"  r="2.5" fill={fc} opacity="0.55" />
                  <circle cx="10" cy="16" r="2.5" fill={fc} opacity="0.55" />
                  <circle cx="4"  cy="10" r="2.5" fill={fc} opacity="0.55" />
                  <circle cx="16" cy="10" r="2.5" fill={fc} opacity="0.55" />
                </svg>
              )}
              <div className="swatch-line" style={{ background: accent + '33', marginTop: i === 0 ? 2 : 6 }} />
              <div className="swatch-line short" style={{ background: accent + '22' }} />
            </div>
          ))}
        </div>
        <div className="swatch-accent-bar" style={{ background: accent }} />
      </div>
      {isSelected && (
        <div className="swatch-check" style={{ background: accent }}>
          <svg viewBox="0 0 12 12" width="10" height="10">
            <polyline points="2,6 5,9 10,3" fill="none" stroke="#fff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
          </svg>
        </div>
      )}
    </button>
  );
}

function BackgroundSwatch({ backgroundData, isSelected, onClick }) {
  const { t } = useApp();
  return (
    <button
      className={`background-swatch background-swatch--${backgroundData.id} ${isSelected ? 'selected' : ''}`}
      onClick={onClick}
      aria-pressed={isSelected}
    >
      <span className="background-swatch-preview" />
      <span className="background-swatch-copy">
        <strong>{t(backgroundData.labelKey)}</strong>
        <small>{t(backgroundData.subKey)}</small>
      </span>
      {isSelected && <span className="background-swatch-check"><CheckCircle size={18} /></span>}
    </button>
  );
}

function AppearancePickerHeader({ title, onBack }) {
  const { t } = useApp();
  return (
    <div className="appearance-picker-header">
      <button className="appearance-picker-back" onClick={onBack}>
        <ChevronLeft size={18} />
        <span>{t('appearance')}</span>
      </button>
      <h4>{title}</h4>
    </div>
  );
}

const BRANDING_CROP_SIZE = 280;
const BRANDING_MIN_IMAGE_DIMENSION = 64;
const BRANDING_MAX_IMAGE_DIMENSION = 4096;

async function createSafeBrandingPreview(file) {
  const bitmap = await createImageBitmap(file);
  try {
    if (
      Math.min(bitmap.width, bitmap.height) < BRANDING_MIN_IMAGE_DIMENSION
      || Math.max(bitmap.width, bitmap.height) > BRANDING_MAX_IMAGE_DIMENSION
    ) {
      throw new Error('Invalid branding image dimensions');
    }

    const canvas = document.createElement('canvas');
    canvas.width = bitmap.width;
    canvas.height = bitmap.height;
    const context = canvas.getContext('2d');
    if (!context) throw new Error('Canvas is unavailable');
    context.drawImage(bitmap, 0, 0);

    return await new Promise((resolve, reject) => {
      canvas.toBlob(
        blob => blob ? resolve(blob) : reject(new Error('Could not encode branding image')),
        'image/png'
      );
    });
  } finally {
    bitmap.close();
  }
}

function IconCropModal({ sourceUrl, onCancel, onSave, saving }) {
  const { t } = useApp();
  const imageRef = useRef(null);
  const dragRef = useRef(null);
  const [zoom, setZoom] = useState(1);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const dirty = useDirty([zoom, offset]);
  const [naturalSize, setNaturalSize] = useState({ width: 1, height: 1 });

  const geometry = React.useMemo(() => {
    const baseScale = Math.max(
      BRANDING_CROP_SIZE / naturalSize.width,
      BRANDING_CROP_SIZE / naturalSize.height
    );
    const scale = baseScale * zoom;
    const width = naturalSize.width * scale;
    const height = naturalSize.height * scale;
    const maxX = Math.max(0, (width - BRANDING_CROP_SIZE) / 2);
    const maxY = Math.max(0, (height - BRANDING_CROP_SIZE) / 2);
    return {
      scale,
      width,
      height,
      x: Math.max(-maxX, Math.min(maxX, offset.x)),
      y: Math.max(-maxY, Math.min(maxY, offset.y)),
    };
  }, [naturalSize, offset, zoom]);

  const startDrag = (event) => {
    event.currentTarget.setPointerCapture(event.pointerId);
    dragRef.current = { x: event.clientX, y: event.clientY, offset: { x: geometry.x, y: geometry.y } };
  };
  const moveDrag = (event) => {
    if (!dragRef.current) return;
    setOffset({
      x: dragRef.current.offset.x + event.clientX - dragRef.current.x,
      y: dragRef.current.offset.y + event.clientY - dragRef.current.y,
    });
  };
  const endDrag = () => { dragRef.current = null; };

  const createCrop = async () => {
    const image = imageRef.current;
    if (!image) return;
    const sourceSize = BRANDING_CROP_SIZE / geometry.scale;
    const sourceX = (naturalSize.width - sourceSize) / 2 - geometry.x / geometry.scale;
    const sourceY = (naturalSize.height - sourceSize) / 2 - geometry.y / geometry.scale;
    const canvas = document.createElement('canvas');
    canvas.width = 512;
    canvas.height = 512;
    const context = canvas.getContext('2d');
    context.clearRect(0, 0, 512, 512);
    context.drawImage(image, sourceX, sourceY, sourceSize, sourceSize, 0, 0, 512, 512);
    const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
    if (blob) onSave(blob);
  };

  return (
    <Dialog label={t('brandingCropTitle')} overlay="branding-crop-overlay" className="branding-crop-modal" onClose={onCancel} dirty={dirty} busy={saving}>
      {close => <>
        <div className="branding-crop-heading">
          <h4>{t('brandingCropTitle')}</h4>
          <button className="modal-close" onClick={close} aria-label={t('close')}><X size={18} /></button>
        </div>
        <p className="settings-row-sub">{t('brandingCropSub')}</p>
        <div
          className="branding-crop-frame"
          onPointerDown={startDrag}
          onPointerMove={moveDrag}
          onPointerUp={endDrag}
          onPointerCancel={endDrag}
        >
          <img
            ref={imageRef}
            src={sourceUrl}
            alt=""
            draggable="false"
            onLoad={event => setNaturalSize({
              width: event.currentTarget.naturalWidth,
              height: event.currentTarget.naturalHeight,
            })}
            style={{
              width: geometry.width,
              height: geometry.height,
              transform: `translate(calc(-50% + ${geometry.x}px), calc(-50% + ${geometry.y}px))`,
            }}
          />
        </div>
        <label className="branding-zoom">
          <span>{t('brandingZoom')}</span>
          <input
            type="range"
            min="1"
            max="3"
            step="0.01"
            value={zoom}
            onChange={event => setZoom(Number(event.target.value))}
          />
        </label>
        <div className="branding-actions">
          <button className="btn-secondary" onClick={close} disabled={saving}>{t('cancel')}</button>
          <button className="btn-primary" onClick={createCrop} disabled={saving}>
            {saving ? t('brandingSaving') : t('brandingUseIcon')}
          </button>
        </div>
      </>}
    </Dialog>
  );
}

function BrandingSettings() {
  const { branding, applyBranding, t } = useApp();
  const fileRef = useRef(null);
  const fileSelectionRef = useRef(0);
  const [title, setTitle] = useState(branding.title);
  const [cropUrl, setCropUrl] = useState('');
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState('');

  useEffect(() => setTitle(branding.title), [branding.title]);
  useEffect(() => () => { if (cropUrl) URL.revokeObjectURL(cropUrl); }, [cropUrl]);

  const run = async (operation, successKey) => {
    setSaving(true);
    setStatus('');
    try {
      const next = await operation();
      applyBranding(next);
      setStatus(successKey);
      return true;
    } catch (error) {
      setStatus(`error:${error.message}`);
      return false;
    } finally {
      setSaving(false);
    }
  };

  const chooseFile = async (event) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type)) {
      setStatus(`error:${t('brandingImageTypeError')}`);
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      setStatus(`error:${t('brandingImageSizeError')}`);
      return;
    }

    const selectionId = ++fileSelectionRef.current;
    try {
      // Decode and re-encode the upload before it reaches an <img> src. This
      // prevents attacker-controlled file bytes from being interpreted as HTML.
      const previewBlob = await createSafeBrandingPreview(file);
      if (selectionId !== fileSelectionRef.current) return;
      const objectUrl = URL.createObjectURL(previewBlob);
      if (cropUrl) URL.revokeObjectURL(cropUrl);
      setCropUrl(objectUrl);
      setStatus('');
    } catch {
      if (selectionId === fileSelectionRef.current) {
        setStatus(`error:${t('brandingImageTypeError')}`);
      }
    }
  };

  const saveIcon = async (blob) => {
    const ok = await run(() => uploadBrandingIcon(blob), 'iconSaved');
    if (ok) {
      URL.revokeObjectURL(cropUrl);
      setCropUrl('');
    }
  };

  return (
    <div className="branding-settings-card">
      <div className="settings-row-info">
        <p className="settings-row-label">{t('brandingTitle')}</p>
        <p className="settings-row-sub">{t('brandingSub')}</p>
      </div>
      <div className="branding-title-row">
        <input
          className="form-input"
          value={title}
          maxLength={60}
          onChange={event => setTitle(event.target.value)}
          aria-label={t('brandingAppTitle')}
        />
        <button
          className="btn-primary"
          disabled={saving || !title.trim() || title.trim() === branding.title}
          onClick={() => run(() => saveBrandingTitle(title), 'titleSaved')}
        >
          {saving ? t('brandingSaving') : t('save')}
        </button>
        <button
          className="btn-secondary"
          disabled={saving || !branding.has_custom_title}
          onClick={() => run(() => saveBrandingTitle(''), 'titleReset')}
        >
          {t('reset')}
        </button>
      </div>

      <div className="branding-icon-editor">
        <img src={branding.icon_url} alt={t('brandingIconPreview')} />
        <div className="branding-icon-copy">
          <strong>{t('brandingAppIcon')}</strong>
          <small>{t('brandingIconSub')}</small>
          <div className="branding-actions">
            <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={chooseFile} />
            <button className="btn-secondary" onClick={() => fileRef.current?.click()} disabled={saving}>
              <ImagePlus size={16} /> {t('brandingChooseImage')}
            </button>
            <button
              className="btn-secondary"
              onClick={() => run(deleteBrandingIcon, 'iconReset')}
              disabled={saving || !branding.has_custom_icon}
            >
              <RotateCcw size={16} /> {t('reset')}
            </button>
          </div>
        </div>
      </div>

      {(branding.has_custom_title || branding.has_custom_icon) && (
        <button
          className="branding-reset-all"
          disabled={saving}
          onClick={() => run(resetBranding, 'brandingReset')}
        >
          {t('brandingResetAll')}
        </button>
      )}
      {status && !status.startsWith('error:') && <p className="status-success">{t(status)}</p>}
      {status.startsWith('error:') && <p className="status-error" role="alert">{t('projectActionFailed')} ({status.slice(6)})</p>}

      {cropUrl && (
        <IconCropModal
          sourceUrl={cropUrl}
          saving={saving}
          onCancel={() => { URL.revokeObjectURL(cropUrl); setCropUrl(''); }}
          onSave={saveIcon}
        />
      )}
    </div>
  );
}

function AppearanceSection() {
  const { user, theme, colourTheme, background, language, currency, t, updateSettings } = useApp();
  const [mobilePicker, setMobilePicker] = useState(null);
  const normalizedBackground = normalizeBackgroundId(background);
  const selectedTheme = COLOUR_THEMES.find(ct => ct.id === colourTheme) || COLOUR_THEMES[0];
  const selectedBackground = BACKGROUNDS.find(bg => bg.id === normalizedBackground) || BACKGROUNDS[0];
  const saveTheme = (nextColourTheme) => updateSettings(theme, language, currency, nextColourTheme, background);
  const saveBackground = (nextBackground) => updateSettings(theme, language, currency, colourTheme, nextBackground);

  if (mobilePicker === 'themes') {
    return (
      <div className="settings-section appearance-picker-page">
        <AppearancePickerHeader title={t('colourTheme')} onBack={() => setMobilePicker(null)} />
        <div className="theme-swatch-grid theme-swatch-grid--picker">
          {COLOUR_THEMES.map(ct => (
            <div key={ct.id} className="theme-swatch-wrap">
              <ThemeSwatch
                themeData={ct}
                isSelected={colourTheme === ct.id}
                isDark={theme === 'dark'}
                onClick={() => saveTheme(ct.id)}
              />
              <span className="swatch-label">{t(ct.labelKey)}</span>
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (mobilePicker === 'backgrounds') {
    return (
      <div className="settings-section appearance-picker-page">
        <AppearancePickerHeader title={t('backgroundSection')} onBack={() => setMobilePicker(null)} />
        <div className="background-swatch-grid">
          {BACKGROUNDS.map(bg => (
            <BackgroundSwatch
              key={bg.id}
              backgroundData={bg}
              isSelected={normalizedBackground === bg.id}
              onClick={() => saveBackground(bg.id)}
            />
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="settings-section">
      <h3 className="section-heading">{t('appearance')}</h3>
      {user?.is_admin && <BrandingSettings />}

      <div className="appearance-mobile-options">
        <button className="appearance-option-row" onClick={() => setMobilePicker('themes')}>
          <span className="appearance-option-icon"><Palette size={19} /></span>
          <span className="appearance-option-copy">
            <span>{t('colourTheme')}</span>
            <small>{t(selectedTheme.labelKey)}</small>
          </span>
          <ChevronRight size={18} />
        </button>
        <button className="appearance-option-row" onClick={() => setMobilePicker('backgrounds')}>
          <span className={`appearance-background-mini background-swatch--${selectedBackground.id}`} />
          <span className="appearance-option-copy">
            <span>{t('backgroundSection')}</span>
            <small>{t(selectedBackground.labelKey)}</small>
          </span>
          <ChevronRight size={18} />
        </button>
      </div>

      <div className="settings-row settings-row--column appearance-desktop-options">
        <div className="settings-row-info">
          <p className="settings-row-label">{t('colourTheme')}</p>
          <p className="settings-row-sub">{t('colourThemeSub')}</p>
        </div>
        <div className="theme-swatch-grid">
          {COLOUR_THEMES.map(ct => (
            <div key={ct.id} className="theme-swatch-wrap">
              <ThemeSwatch themeData={ct} isSelected={colourTheme === ct.id} isDark={theme === 'dark'}
                onClick={() => saveTheme(ct.id)} />
              <span className="swatch-label">{t(ct.labelKey)}</span>
            </div>
          ))}
        </div>
      </div>

      <div className="settings-row settings-row--column appearance-desktop-options">
        <div className="settings-row-info">
          <p className="settings-row-label">{t('backgroundSection')}</p>
          <p className="settings-row-sub">{t('backgroundSectionSub')}</p>
        </div>
        <div className="background-swatch-grid">
          {BACKGROUNDS.map(bg => (
            <BackgroundSwatch
              key={bg.id}
              backgroundData={bg}
              isSelected={normalizedBackground === bg.id}
              onClick={() => saveBackground(bg.id)}
            />
          ))}
        </div>
      </div>

      <div className="settings-row">
        <div className="settings-row-info">
          <p className="settings-row-label">{t('darkMode')}</p>
          <p className="settings-row-sub">{theme === 'dark' ? t('darkMode') : t('lightMode')}</p>
        </div>
        <button type="button" role="switch" aria-checked={theme === 'dark'} aria-label={t('darkMode')} className={`theme-toggle ${theme === 'dark' ? 'dark' : ''}`}
          onClick={() => updateSettings(theme === 'dark' ? 'light' : 'dark', language, currency, colourTheme, background)}>
          <span className="theme-toggle-knob">{theme === 'dark' ? <Moon size={14} /> : <Sun size={14} />}</span>
        </button>
      </div>
      <div className="settings-row">
        <div className="settings-row-info"><p className="settings-row-label">{t('language')}</p></div>
        <div className="lang-switcher">
          {LANGUAGE_OPTIONS.map(option => (
            <button
              key={option.code}
              className={`lang-btn ${language === option.code ? 'active' : ''}`}
              onClick={() => updateSettings(theme, option.code, currency, colourTheme, background)}
            >
              {option.flag} {option.nativeName}
            </button>
          ))}
        </div>
      </div>
      <div className="settings-row">
        <div className="settings-row-info">
          <p className="settings-row-label">{t('currency')}</p>
          <p className="settings-row-sub">{t('currencySub')}</p>
        </div>
        <div className="lang-switcher">
          {CURRENCIES.map(c => (
            <button key={c.code} className={`lang-btn ${currency === c.code ? 'active' : ''}`}
              onClick={() => updateSettings(theme, language, c.code, colourTheme, background)}>
              {c.label.split(' — ')[0]} {c.code}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

/* ─── Account Section ─────────────────────────────────────────────────────── */
function AccountSection() {
  const { user, t, logout } = useApp();
  const [oldPw, setOldPw]       = useState('');
  const fresh = useNewPassword();
  const [status, setStatus]     = useState(null);
  const [saving, setSaving]     = useState(false);

  // 2FA self-service state
  const [twoFactor, setTwoFactor] = useState(Boolean(user?.two_factor));
  const [totpSetup, setTotpSetup] = useState(null);  // { secret, qr_code }
  const [totpCode, setTotpCode]   = useState('');
  const [totpStatus, setTotpStatus] = useState(null);
  const [disablePw, setDisablePw] = useState('');
  const [showDisable, setShowDisable] = useState(false);

  const handlePasswordSubmit = async () => {
    if (!oldPw) return;
    if (fresh.problem) { setStatus('error:' + t(fresh.problem)); return; }
    setSaving(true); setStatus(null);
    try {
      await changePassword(oldPw, fresh.first);
      setStatus('success');
      setOldPw(''); fresh.clear();
    } catch (e) { setStatus('error:' + problemText(t, e)); }
    finally { setSaving(false); }
  };

  const handleSetup2FA = async () => {
    setTotpStatus(null);
    try {
      const data = await startTwoFactor();
      setTotpSetup(data);
      setTotpCode('');
    } catch (e) { setTotpStatus('error:' + problemText(t, e)); }
  };

  const handleVerify2FA = async () => {
    setTotpStatus(null);
    try {
      await confirmTwoFactor(totpCode);
      setTotpStatus('success');
      setTwoFactor(true);
      setTotpSetup(null);
    } catch (e) { setTotpStatus('error:' + problemText(t, e)); setTotpCode(''); }
  };

  const handleDisable2FA = async () => {
    try {
      await stopTwoFactor(disablePw);
      setTwoFactor(false);
      setShowDisable(false);
      setDisablePw('');
      setTotpStatus('disabled');
    } catch (e) { setTotpStatus('error:' + problemText(t, e)); }
  };

  const isError  = status?.startsWith('error:');
  const errorMsg = isError ? status.slice(6) : '';
  const totpIsError = totpStatus?.startsWith('error:');
  const totpErrMsg  = totpIsError ? totpStatus.slice(6) : '';

  return (
    <div className="settings-section">
      <h3 className="section-heading">{t('account')}</h3>
      <div className="user-badge">
        <div className="user-badge-avatar">{user?.username?.[0]?.toUpperCase()}</div>
        <div>
          <p className="user-badge-name">{user?.username}</p>
          <p className="user-badge-role">{user?.is_admin ? t('admin') : t('member')}</p>
        </div>
      </div>

      <h4 className="subsection-heading">{t('changePassword')}</h4>
      <div className="form-stack">
        <div className="form-field">
          <label className="form-label" htmlFor="current-password">{t('currentPassword')}</label>
          <input id="current-password" type="password" className="form-input" value={oldPw} onChange={e => setOldPw(e.target.value)} autoComplete="current-password" />
        </div>
        <NewPassword value={fresh} disabled={saving} fieldClass="form-field" inputClass="form-input" />
        <p className="settings-row-sub">{t('passwordSignsOut')}</p>
        {status === 'success' && <p className="status-success" role="status">{t('passwordChanged')}</p>}
        {isError && <p className="status-error" role="alert">{errorMsg}</p>}
        <button className="btn-primary" onClick={handlePasswordSubmit} disabled={saving || !oldPw || !fresh.first || !fresh.second}>
          {saving ? t('saving') : t('savePassword')}
        </button>
      </div>

      {/* ── 2FA self-service ─────────────────────────────────────────── */}
      <h4 className="subsection-heading" style={{ marginTop: '2rem' }}>{t('twoFA')}</h4>
      <div className="form-stack">
        {totpStatus === 'success' && <p className="status-success">{t('twoFAEnabled')}</p>}
        {totpStatus === 'disabled' && <p className="status-success">{t('twoFADisabled')}</p>}
        {totpIsError && <p className="status-error">{totpErrMsg}</p>}

        {!totpSetup && !showDisable && (
          <div className="totp-actions">
            {twoFactor
              ? <button className="btn-ghost-danger" onClick={() => setShowDisable(true)}>{t('disable2FA')}</button>
              : <button className="btn-secondary" onClick={handleSetup2FA}><Smartphone size={15} /> {t('setup2FA')}</button>}
          </div>
        )}

        {totpSetup && (
          <div className="totp-setup-card">
            <p className="totp-instructions">{t('twoFAScanQR')}</p>
            <img src={totpSetup.qr_code} alt={t('qrCode')} className="totp-qr" />
            <p className="totp-secret-label">{t('twoFAManualCode')}</p>
            <code className="totp-secret">{totpSetup.secret}</code>
            <div className="form-field" style={{ marginTop: '1rem' }}>
              <label className="form-label" htmlFor="settings-field-1">{t('twoFAEnterCode')}</label>
              <input id="settings-field-1" className="form-input totp-verify-input" type="text" inputMode="numeric"
                maxLength={6} value={totpCode}
                onChange={e => setTotpCode(e.target.value.replace(/\D/g, ''))}
                placeholder="000000" />
            </div>
            <div className="modal-footer" style={{ padding: 0, marginTop: '0.75rem' }}>
              <button className="btn-secondary" onClick={() => setTotpSetup(null)}>{t('cancel')}</button>
              <button className="btn-primary" onClick={handleVerify2FA} disabled={totpCode.length !== 6}>
                {t('twoFAConfirm')}
              </button>
            </div>
          </div>
        )}

        {showDisable && (
          <div className="totp-setup-card">
            <p className="totp-instructions">{t('twoFADisableConfirm')}</p>
            <div className="form-field">
              <label className="form-label" htmlFor="settings-field-2">{t('currentPassword')}</label>
              <input id="settings-field-2" className="form-input" type="password" value={disablePw}
                onChange={e => setDisablePw(e.target.value)} autoFocus />
            </div>
            <div className="modal-footer" style={{ padding: 0, marginTop: '0.75rem' }}>
              <button className="btn-secondary" onClick={() => setShowDisable(false)}>{t('cancel')}</button>
              <button className="btn-danger" onClick={handleDisable2FA} disabled={!disablePw}>
                {t('disable2FA')}
              </button>
            </div>
          </div>
        )}
      </div>

      <div className="settings-logout-row">
        <button className="btn-logout" onClick={logout}><LogOut size={16} />{t('logout')}</button>
      </div>
    </div>
  );
}

/* ─── Logs Section (Admin) ────────────────────────────────────────────────── */
function LogsSection() {
  const { t, branding } = useApp();
  const [lines, setLines]         = useState([]);
  const [loading, setLoading]     = useState(true);
  const [error, setError]         = useState('');
  const [autoRefresh, setAutoRefresh] = useState(false);
  const [source, setSource]       = useState('all');
  const bottomRef  = useRef(null);
  const intervalRef = useRef(null);

  const loadLogs = useCallback(async () => {
    try {
      const data = await fetchLogs(300, source);
      setLines(data.lines || []);
      setError('');
    } catch (e) {
      setError(t('projectActionFailed'));
    } finally {
      setLoading(false);
    }
  }, [source, t]);

  useEffect(() => { setLoading(true); loadLogs(); }, [loadLogs]);

  useEffect(() => {
    if (autoRefresh) {
      intervalRef.current = setInterval(loadLogs, 3000);
    } else {
      clearInterval(intervalRef.current);
    }
    return () => clearInterval(intervalRef.current);
  }, [autoRefresh, loadLogs]);

  useEffect(() => {
    if (bottomRef.current) bottomRef.current.scrollIntoView({ behavior: 'smooth' });
  }, [lines]);

  const getLineClass = (line) => {
    const l = line.toLowerCase();
    if (l.includes('auth_fail') || l.includes(' 4') || l.includes(' 5') || l.includes('error') || l.includes('failed') || l.includes('exception')) return 'log-line--error';
    if (l.includes('auth_ok') || l.includes('user_action') || l.includes('200') || l.includes('started') || l.includes('success')) return 'log-line--ok';
    if (l.includes('warn') || l.includes('warning') || l.includes('429')) return 'log-line--warn';
    return '';
  };

  return (
    <div className="settings-section">
      <div className="section-heading-row">
        <h3 className="section-heading">{t('adminLogs')}</h3>
        <div className="log-controls">
          <label className="checkbox-row" style={{ margin: 0 }}>
            <input type="checkbox" checked={autoRefresh} onChange={e => setAutoRefresh(e.target.checked)} />
            <span style={{ fontSize: '0.85rem' }}>{t('autoRefresh')}</span>
          </label>
          <button className="icon-btn" title={t('refresh')} aria-label={t('refresh')} onClick={loadLogs}><RefreshCw size={16} /></button>
        </div>
      </div>

      {/* Source tabs */}
      <div className="log-source-tabs">
        {['all', 'uvicorn', 'supervisord', 'auth', ...(branding.features?.ai ? ['ai'] : []), 'user_actions'].map(s => (
          <button key={s} className={`log-tab ${source === s ? 'active' : ''}`} aria-pressed={source === s} onClick={() => setSource(s)}>
            {s === 'uvicorn' ? 'API' : s === 'ai' ? t('adminAI') : t({ all: 'all', supervisord: 'logSystem', auth: 'logSignIn', user_actions: 'userActions' }[s])}
          </button>
        ))}
      </div>

      {error && <p className="status-error">{error}</p>}
      <div className="log-viewer">
        {loading ? (
          <p className="log-loading">{t('loading')}</p>
        ) : lines.length === 0 ? (
          <p className="log-loading">{t('noLogs')}</p>
        ) : (
          lines.map((line, i) => (
            <div key={i} className={`log-line ${getLineClass(line)}`}>{line}</div>
          ))
        )}
        <div ref={bottomRef} />
      </div>
    </div>
  );
}

/* ─── Mail default templates (mirrors backend _DEFAULT_* constants) ──────── */
const defaultWelcomeSubject = (t) => t('defaultWelcomeSubject');
const defaultWelcomeBody = (t) => t('defaultWelcomeBody');

/* ─── Mail Section (Admin) ────────────────────────────────────────────────── */
function MailSection() {
  const { t } = useApp();
  const [cfg, setCfg]         = useState({ mail_host: '', mail_port: '587', mail_username: '', mail_password: '', mail_from: '', mail_security: 'starttls', mail_enabled: 'false', mail_announcements_enabled: 'false', mail_tmpl_welcome_subject: '', mail_tmpl_welcome_body: '' });
  const [managed, setManaged] = useState([]);
  const [configError, setConfigError] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving]   = useState(false);
  const [testTo, setTestTo]   = useState('');
  const [testing, setTesting] = useState(false);
  const [status, setStatus]   = useState(null);
  const [templateModal, setTemplateModal] = useState(null); // null | 'welcome'

  useEffect(() => {
    fetchMailSettings()
      .then(data => {
        const { environment_managed = [], configuration_error = '', ...settings } = data;
        setManaged(environment_managed);
        setConfigError(configuration_error);
        setCfg(prev => ({ ...prev, ...settings }));
      })
      .catch(console.error)
      .finally(() => setLoading(false));
  }, []);

  const handleSave = async () => {
    setSaving(true); setStatus(null);
    try {
      const payload = Object.fromEntries(Object.entries(cfg).filter(([key]) => !managed.includes(key) && key !== 'mail_tls'));
      await saveMailSettings(payload);
      setConfigError('');
      setStatus('saved');
    } catch (e) { setStatus('error:' + e.message); }
    finally { setSaving(false); }
  };

  const handleTest = async () => {
    if (!testTo) return;
    setTesting(true); setStatus(null);
    try {
      await testMail(testTo);
      setStatus('test_ok');
    } catch (e) { setStatus('error:' + e.message); }
    finally { setTesting(false); }
  };

  const f = (key, val) => setCfg(prev => ({ ...prev, [key]: val }));
  const isManaged = (key) => managed.includes(key);

  const handleTemplateSave = (subjectKey, bodyKey, subject, body) => {
    setCfg(prev => ({ ...prev, [subjectKey]: subject, [bodyKey]: body }));
    setTemplateModal(null);
    // Save to backend immediately
    saveMailSettings({ [subjectKey]: subject, [bodyKey]: body }).catch(console.error);
  };

  if (loading) return <div className="settings-section"><p className="loading-text">{t('loading')}…</p></div>;

  return (
    <div className="settings-section">
      <h3 className="section-heading">{t('adminMail')}</h3>
      <p className="settings-row-sub" style={{ marginBottom: '1.5rem' }}>{t('mailDesc')}</p>
      {managed.length > 0 && <p className="settings-row-sub" style={{ marginBottom: '1rem' }}>{t('mailManagedEnvironment')}</p>}
      {configError && <p className="status-error" style={{ marginBottom: '1rem' }}>{configError}</p>}

      <div className="form-stack">
        <div className="settings-row" style={{ padding: '0.5rem 0', marginBottom: '0.25rem' }}>
          <div className="settings-row-info">
            <p className="settings-row-label">{t('mailEnable')}</p>
            <p className="settings-row-sub">{t('mailEnableSub')}</p>
          </div>
          <button type="button" role="switch" aria-checked={cfg.mail_enabled === 'true'} aria-label={t('mailEnable')} className={`theme-toggle ${cfg.mail_enabled === 'true' ? 'dark' : ''}`}
            disabled={isManaged('mail_enabled')}
            onClick={() => f('mail_enabled', cfg.mail_enabled === 'true' ? 'false' : 'true')}>
            <span className="theme-toggle-knob" />
          </button>
        </div>

        <div className="settings-divider" style={{ margin: '0.25rem 0 0.75rem' }} />

        <div className="form-row-two">
          <div className="form-field">
            <label className="form-label" htmlFor="settings-field-3">{t('mailHost')}</label>
            <input id="settings-field-3" className="form-input" value={cfg.mail_host} disabled={isManaged('mail_host')} onChange={e => f('mail_host', e.target.value)} placeholder="smtp.gmail.com" />
          </div>
          <div className="form-field" style={{ maxWidth: 100 }}>
            <label className="form-label" htmlFor="settings-field-4">{t('mailPort')}</label>
            <input id="settings-field-4" className="form-input" type="number" value={cfg.mail_port} disabled={isManaged('mail_port')} onChange={e => f('mail_port', e.target.value)} placeholder="587" />
          </div>
        </div>
        <div className="form-field">
          <label className="form-label" htmlFor="settings-field-5">{t('mailUsername')}</label>
          <input id="settings-field-5" className="form-input" value={cfg.mail_username} disabled={isManaged('mail_username')} onChange={e => f('mail_username', e.target.value)} placeholder="you@gmail.com" autoComplete="off" />
        </div>
        <div className="form-field">
          <label className="form-label" htmlFor="settings-field-6">{t('mailPassword')}</label>
          <input id="settings-field-6" className="form-input" type="password" value={cfg.mail_password} disabled={isManaged('mail_password')} onChange={e => f('mail_password', e.target.value)} autoComplete="new-password" />
        </div>
        <div className="form-field">
          <label className="form-label" htmlFor="settings-field-7">{t('mailFrom')}</label>
          <input id="settings-field-7" className="form-input" value={cfg.mail_from} disabled={isManaged('mail_from')} onChange={e => f('mail_from', e.target.value)} placeholder="Stitch Studio <you@gmail.com>" />
        </div>
        <div className="form-field">
          <label className="form-label" htmlFor="settings-field-8">{t('mailSecurity')}</label>
          <select id="settings-field-8" className="form-input" value={cfg.mail_security} disabled={isManaged('mail_security')} onChange={e => f('mail_security', e.target.value)}>
            <option value="none">{t('mailSecurityNone')}</option>
            <option value="starttls">{t('mailSecurityStarttls')}</option>
            <option value="ssl">{t('mailSecuritySsl')}</option>
          </select>
        </div>

        {status === 'saved'   && <p className="status-success">{t('saved')}</p>}
        {status === 'test_ok' && <p className="status-success">{t('mailTestOk')}</p>}
        {status?.startsWith('error:') && <p className="status-error" role="alert">{t('projectActionFailed')} ({status.slice(6)})</p>}

        <button className="btn-primary" onClick={handleSave} disabled={saving}>
          {saving ? t('saving') : t('saveSettings')}
        </button>

        <div className="mail-test-row">
          <input className="form-input" value={testTo} onChange={e => setTestTo(e.target.value)}
            placeholder={t('mailTestPlaceholder')} aria-label={t('testAddress')} type="email" />
          <button className="btn-secondary" onClick={handleTest} disabled={testing || !testTo}>
            <Send size={15} /> {testing ? t('sending') : t('sendTestEmail')}
          </button>
        </div>

        {/* ── Email Templates ── */}
        <div className="settings-divider" />
        <h4 className="section-subheading">{t('emailTemplates')}</h4>

        <div className="settings-row">
          <div className="settings-row-info">
            <p className="settings-row-label">{t('welcomeEmail')}</p>
            <p className="settings-row-sub">{t('welcomeEmailSub')} <code>{'{USERNAME}'}</code>.</p>
          </div>
          <button className="btn-secondary btn-icon-label" onClick={() => setTemplateModal('welcome')}>
            <Pencil size={14} /> {t('edit')}
          </button>
        </div>

      </div>

      {templateModal === 'welcome' && (
        <TemplateEditorModal
          t={t}
          title={t('welcomeEmail')}
          subjectKey="mail_tmpl_welcome_subject"
          bodyKey="mail_tmpl_welcome_body"
          subject={cfg.mail_tmpl_welcome_subject || defaultWelcomeSubject(t)}
          body={cfg.mail_tmpl_welcome_body || defaultWelcomeBody(t)}
          requiredTokens={['{USERNAME}']}
          availableTokens={['{USERNAME}', '{APP_URL}']}
          onClose={() => setTemplateModal(null)}
          onSave={handleTemplateSave}
        />
      )}
    </div>
  );
}

/* ─── AI Text Recognition Section (Admin) ─────────────────────────────────── */
function AISection() {
  const { t, language } = useApp();
  const [formattedPrompt, setFormattedPrompt] = useState('');
  useEffect(() => {
    let cancelled = false;
    fetchFormattedPrompt(language).then(value => { if (!cancelled) setFormattedPrompt(value); }).catch(() => {});
    return () => { cancelled = true; };
  }, [language]);
  const providerPresets = [
    {
      id: 'openai',
      title: t('aiPresetOpenAI'),
      description: t('aiPresetOpenAISub'),
      baseUrl: 'https://api.openai.com/v1',
      model: 'gpt-4o-mini',
    },
    {
      id: 'ollama',
      title: t('aiPresetOllama'),
      description: t('aiPresetOllamaSub'),
      baseUrl: 'http://host.docker.internal:11434/v1',
      model: '',
    },
    {
      id: 'lmstudio',
      title: t('aiPresetLMStudio'),
      description: t('aiPresetLMStudioSub'),
      baseUrl: 'http://host.docker.internal:1234/v1',
      model: '',
    },
  ];
  const [cfg, setCfg] = useState({
    ai_enabled: 'false',
    ai_provider: 'openai_compatible',
    ai_base_url: 'http://host.docker.internal:11434/v1',
    ai_model: '',
    ai_chatgpt_model: '',
    ai_chatgpt_mode: 'formatted',
    ai_chatgpt_reasoning: 'low',
    ai_chatgpt_detail: 'original',
    ai_chatgpt_concurrency: '2',
    ai_api_key: '',
    ai_timeout: '600',
    ai_max_pages: '8',
    ai_max_output_tokens: '32768',
    ai_scan_temperature: '0.02',
    ai_cleanup_temperature: '0.05',
    ai_prompt_mode: 'default',
    ai_custom_prompt: '',
    ai_cleanup_enabled: 'false',
    ai_cleanup_custom_prompt: '',
  });
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [models, setModels] = useState([]);
  const [modelsLoading, setModelsLoading] = useState(false);
  const [modelStatus, setModelStatus] = useState('');
  const [status, setStatus] = useState(null);

  useEffect(() => {
    fetchAISettings()
      .then(data => setCfg(prev => ({ ...prev, ...data })))
      .catch(console.error)
      .finally(() => setLoading(false));
  }, []);

  const f = (key, value) => setCfg(prev => ({ ...prev, [key]: value }));

  const applyProviderPreset = (preset) => {
    setCfg(prev => ({
      ...prev,
      ai_provider: 'openai_compatible',
      ai_base_url: preset.baseUrl,
      ai_model: preset.model || prev.ai_model,
    }));
    setModels([]);
    setModelStatus('');
  };

  const loadModels = useCallback(async (nextCfg) => {
    if (!nextCfg.ai_base_url) {
      setModels([]);
      return;
    }
    setModelsLoading(true);
    setModelStatus('');
    try {
      const result = await fetchAIModels(nextCfg);
      setModels(result.models || []);
      setModelStatus((result.models || []).length ? 'loaded' : 'empty');
    } catch (e) {
      setModels([]);
      setModelStatus('error:' + e.message);
    } finally {
      setModelsLoading(false);
    }
  }, []);

  useEffect(() => {
    if (loading || !cfg.ai_base_url || cfg.ai_provider === 'chatgpt_subscription') return;
    const timer = setTimeout(() => loadModels(cfg), 650);
    return () => clearTimeout(timer);
  }, [cfg.ai_base_url, cfg.ai_api_key, cfg.ai_provider, loading, loadModels]);

  const handleSave = async () => {
    setSaving(true); setStatus(null);
    try {
      await saveAISettings(cfg);
      setStatus('saved');
    } catch (e) { setStatus('error:' + e.message); }
    finally { setSaving(false); }
  };

  const handleTest = async () => {
    setTesting(true); setStatus(null);
    try {
      const result = await testAISettings(cfg);
      setStatus('test_ok:' + (result.response || 'OK'));
    } catch (e) { setStatus('error:' + e.message); }
    finally { setTesting(false); }
  };

  if (loading) return <div className="settings-section"><p className="loading-text">{t('loading')}…</p></div>;

  return (
    <div className="settings-section">
      <h3 className="section-heading">{t('adminAI')}</h3>
      <p className="settings-row-sub ai-section-intro">{t('aiDesc')}</p>

      <div className="form-stack ai-settings-form">
        <div className="form-field">
          <label className="form-label" htmlFor="ai-provider">{t('aiConnection')}</label>
          <select id="ai-provider" className="form-input" value={cfg.ai_provider} onChange={e => f('ai_provider', e.target.value)}>
            <option value="openai_compatible">{t('chatgptOtherProvider')}</option>
            <option value="chatgpt_subscription">{t('chatgptPlan')}</option>
          </select>
        </div>
        {cfg.ai_provider === 'chatgpt_subscription' && <><ChatGPTConnectionPanel model={cfg.ai_chatgpt_model} onModelChange={value => {
          setCfg(prev => ({ ...prev, ai_chatgpt_model: value, ai_chatgpt_reasoning: prev.ai_chatgpt_reasoning === 'none' && !supportsNoReasoning(value) ? 'low' : prev.ai_chatgpt_reasoning }));
        }} /><TranscriptionControls cfg={cfg} onChange={f} /></>}
        <div className="ai-settings-card ai-enable-card">
          <div className="settings-row-info">
            <p className="settings-row-label">{t('aiEnable')}</p>
            <p className="settings-row-sub">{t('aiEnableSub')}</p>
          </div>
          <button type="button" role="switch" aria-checked={cfg.ai_enabled === 'true'} aria-label={t('aiEnable')} className={`theme-toggle ${cfg.ai_enabled === 'true' ? 'dark' : ''}`}
            onClick={() => f('ai_enabled', cfg.ai_enabled === 'true' ? 'false' : 'true')}>
            <span className="theme-toggle-knob" />
          </button>
        </div>

        <div className="ai-settings-card">
          <div className="ai-card-heading">
            <div>
              <h4>{t('recognitionMode')}</h4>
              <p>{t('recognitionModeSub')}</p>
            </div>
          </div>
          <div className="ai-provider-grid">
            <div className="ai-provider-card active" aria-current="true">
              <span>{t('recognitionAIVision')}</span>
              <small>{t('recognitionAIVisionSub')}</small>
            </div>
          </div>
        </div>

        {cfg.ai_provider !== 'chatgpt_subscription' && <div className="ai-settings-card">
          <div className="ai-card-heading">
            <div>
              <h4>{t('aiConnection')}</h4>
              <p>{t('aiConnectionSub')}</p>
            </div>
          </div>

          <div className="ai-provider-grid">
            {providerPresets.map(preset => (
              <button
                key={preset.id}
                type="button"
                className={`ai-provider-card ${cfg.ai_base_url === preset.baseUrl ? 'active' : ''}`}
                onClick={() => applyProviderPreset(preset)}
              >
                <span>{preset.title}</span>
                <small>{preset.description}</small>
              </button>
            ))}
          </div>

          <div className="form-field">
            <label className="form-label" htmlFor="settings-field-9">{t('aiProvider')}</label>
            <select id="settings-field-9" className="form-input" value={cfg.ai_provider} onChange={e => f('ai_provider', e.target.value)}>
              <option value="openai_compatible">{t('aiProviderOpenAICompatible')}</option>
            </select>
          </div>

          <div className="form-field">
            <label className="form-label" htmlFor="settings-field-10">{t('aiBaseUrl')}</label>
            <input id="settings-field-10" className="form-input" value={cfg.ai_base_url} onChange={e => f('ai_base_url', e.target.value)} placeholder="https://api.openai.com/v1" />
            <p className="settings-row-sub ai-inline-help">{t('aiBaseUrlHint')}</p>
          </div>

          <div className="ai-model-grid">
            <div className="form-field">
              <label className="form-label" htmlFor="settings-field-11">{t('aiModel')}</label>
              <div className="ai-model-row">
                {models.length > 0 ? (
                  <select id="settings-field-11" className="form-input" value={cfg.ai_model} onChange={e => f('ai_model', e.target.value)}>
                    {!cfg.ai_model && <option value="">{t('selectModel')}</option>}
                    {cfg.ai_model && !models.includes(cfg.ai_model) && <option value={cfg.ai_model}>{cfg.ai_model}</option>}
                    {models.map(model => <option key={model} value={model}>{model}</option>)}
                  </select>
                ) : (
                  <input className="form-input" value={cfg.ai_model} onChange={e => f('ai_model', e.target.value)} placeholder="gpt-4o-mini, llava, qwen2.5-vl" />
                )}
                <button className="btn-secondary ai-model-refresh" onClick={() => loadModels(cfg)} disabled={modelsLoading || !cfg.ai_base_url} title={t('refreshModels')}>
                  <RefreshCw size={15} className={modelsLoading ? 'spin-icon' : ''} />
                </button>
              </div>
              {modelStatus === 'loaded' && <p className="settings-row-sub ai-inline-help">{t('modelsLoaded').replace('{COUNT}', String(models.length))}</p>}
              {modelStatus === 'empty' && <p className="settings-row-sub ai-inline-help">{t('noModelsFound')}</p>}
              {modelStatus?.startsWith('error:') && <p className="status-error ai-inline-help" role="alert">{t('projectActionFailed')} ({modelStatus.slice(6)})</p>}
            </div>
            <div className="form-field">
              <label className="form-label" htmlFor="settings-field-12">{t('aiApiKey')}</label>
              <input id="settings-field-12" className="form-input" type="password" value={cfg.ai_api_key} onChange={e => f('ai_api_key', e.target.value)} autoComplete="new-password" placeholder={t('optional')} />
              <p className="settings-row-sub ai-inline-help">{t('aiApiKeyHint')}</p>
            </div>
          </div>

          <div className="ai-number-grid">
            <div className="form-field">
              <label className="form-label" htmlFor="settings-field-13">{t('aiTimeout')}</label>
              <input id="settings-field-13" className="form-input" type="number" min="60" max="1800" value={cfg.ai_timeout} onChange={e => f('ai_timeout', e.target.value)} />
            </div>
            <div className="form-field">
              <label className="form-label" htmlFor="settings-field-14">{t('aiMaxPages')}</label>
              <input id="settings-field-14" className="form-input" type="number" min="1" max="30" value={cfg.ai_max_pages} onChange={e => f('ai_max_pages', e.target.value)} />
            </div>
          </div>
        </div>}

        {cfg.ai_provider === 'chatgpt_subscription' && <div className="ai-settings-card ai-number-grid">
          <div className="form-field"><label className="form-label" htmlFor="settings-field-15">{t('aiTimeout')}</label><input id="settings-field-15" className="form-input" type="number" min="60" max="1800" value={cfg.ai_timeout} onChange={e => f('ai_timeout', e.target.value)} /></div>
          <div className="form-field"><label className="form-label" htmlFor="settings-field-16">{t('aiMaxPages')}</label><input id="settings-field-16" className="form-input" type="number" min="1" max="30" value={cfg.ai_max_pages} onChange={e => f('ai_max_pages', e.target.value)} /></div>
        </div>}
        {cfg.ai_provider !== 'chatgpt_subscription' && <div className="ai-settings-card">
          <div className="ai-card-heading">
            <div>
              <h4>{t('aiGenerationSettings')}</h4>
              <p>{t('aiGenerationSettingsSub')}</p>
            </div>
          </div>
          <div className="ai-number-grid ai-generation-grid">
            <div className="form-field">
              <label className="form-label" htmlFor="settings-field-17">{t('aiMaxOutputTokens')}</label>
              <input id="settings-field-17" className="form-input" type="number" min="64" max="131072" step="64" value={cfg.ai_max_output_tokens} onChange={e => f('ai_max_output_tokens', e.target.value)} />
            </div>
            <div className="form-field">
              <label className="form-label" htmlFor="settings-field-18">{t('aiScanTemperature')}</label>
              <input id="settings-field-18" className="form-input" type="number" min="0" max="2" step="0.01" value={cfg.ai_scan_temperature} onChange={e => f('ai_scan_temperature', e.target.value)} />
            </div>
            <div className="form-field">
              <label className="form-label" htmlFor="settings-field-19">{t('aiCleanupTemperature')}</label>
              <input id="settings-field-19" className="form-input" type="number" min="0" max="2" step="0.01" value={cfg.ai_cleanup_temperature} onChange={e => f('ai_cleanup_temperature', e.target.value)} />
            </div>
          </div>
          <p className="settings-row-sub ai-inline-help">{t('aiGenerationSettingsHint')}</p>
        </div>}

        <div className="ai-settings-card">
          <div className="ai-card-heading ai-card-heading-row">
            <div>
              <h4>{t('aiPrompt')}</h4>
              <p>{t('aiPromptModeSub')}</p>
            </div>
            <div className="ai-segmented">
              <button className={cfg.ai_prompt_mode !== 'custom' ? 'active' : ''} onClick={() => f('ai_prompt_mode', 'default')}>{t('default')}</button>
              <button className={cfg.ai_prompt_mode === 'custom' ? 'active' : ''} onClick={() => f('ai_prompt_mode', 'custom')}>{t('custom')}</button>
            </div>
          </div>
          <div className="form-field">
            <label className="form-label" htmlFor="settings-field-20">{cfg.ai_prompt_mode === 'custom' ? t('aiCustomPrompt') : t('aiDefaultPromptPreview')}</label>
            <textarea id="settings-field-20"
              className="form-input form-textarea ai-prompt-textarea"
              value={cfg.ai_prompt_mode === 'custom' ? cfg.ai_custom_prompt : cfg.ai_provider === 'chatgpt_subscription' && cfg.ai_chatgpt_mode !== 'legacy' ? formattedPrompt : t('defaultOcrPrompt')}
              onChange={e => f('ai_custom_prompt', e.target.value)}
              readOnly={cfg.ai_prompt_mode !== 'custom'}
              rows={7}
            />
            <p className="settings-row-sub ai-inline-help">
              {cfg.ai_prompt_mode === 'custom' ? t('aiCustomPromptHint') : t('aiDefaultPromptHint').replace('{LANGUAGE}', language)}
            </p>
          </div>
        </div>

        {(cfg.ai_provider !== 'chatgpt_subscription' || cfg.ai_chatgpt_mode === 'legacy') && <div className="ai-settings-card">
          <div className="ai-card-heading ai-card-heading-row">
            <div>
              <h4>{t('aiCleanupWorkflow')}</h4>
              <p>{t('aiCleanupWorkflowSub')}</p>
            </div>
            <button type="button" role="switch" aria-checked={cfg.ai_cleanup_enabled === 'true'} aria-label={t('aiCleanupWorkflow')} className={`theme-toggle ${cfg.ai_cleanup_enabled === 'true' ? 'dark' : ''}`}
              onClick={() => f('ai_cleanup_enabled', cfg.ai_cleanup_enabled === 'true' ? 'false' : 'true')}>
              <span className="theme-toggle-knob" />
            </button>
          </div>
          <div className="form-field">
            <label className="form-label" htmlFor="settings-field-21">{t('aiCleanupPrompt')}</label>
            <textarea id="settings-field-21"
              className="form-input form-textarea ai-prompt-textarea"
              value={cfg.ai_cleanup_enabled === 'true' ? cfg.ai_cleanup_custom_prompt : t('defaultAiCleanupPrompt')}
              onChange={e => f('ai_cleanup_custom_prompt', e.target.value)}
              placeholder={t('defaultAiCleanupPrompt')}
              readOnly={cfg.ai_cleanup_enabled !== 'true'}
              rows={7}
            />
            <p className="settings-row-sub ai-inline-help">
              {cfg.ai_cleanup_enabled === 'true' ? t('aiCleanupPromptHint') : t('aiCleanupDisabledHint')}
            </p>
          </div>
        </div>

        }
        {status === 'saved' && <p className="status-success">{t('saved')}</p>}
        {status?.startsWith('test_ok:') && <p className="status-success">{t('aiTestOk')} {status.slice(8)}</p>}
        {status?.startsWith('error:') && <p className="status-error" role="alert">{t('projectActionFailed')} ({status.slice(6)})</p>}

        <div className="mail-test-row">
          <button className="btn-primary" onClick={handleSave} disabled={saving}>{saving ? t('saving') : t('saveSettings')}</button>
          <button className="btn-secondary" onClick={handleTest} disabled={testing || (cfg.ai_provider === 'chatgpt_subscription' ? !cfg.ai_chatgpt_model : (!cfg.ai_base_url || !cfg.ai_model))}>
            <Send size={15} /> {testing ? t('testing') : t('testConnection')}
          </button>
        </div>
      </div>
    </div>
  );
}

/* ─── GitHub Releases Section (Admin) ───────────────────────────────────── */
function AnnouncementsSection() {
  const { t, language } = useApp();
  const [releaseData, setReleaseData] = useState({ items: [] });
  const [loading, setLoading]         = useState(true);
  const [syncing, setSyncing]         = useState(false);
  const [error, setError]             = useState('');

  const load = () => {
    setLoading(true);
    setError('');
    listReleases()
      .then(setReleaseData)
      .catch(e => setError(t('releaseLoadError')))
      .finally(() => setLoading(false));
  };
  useEffect(() => { load(); }, []);

  const formatDate = (iso) => {
    try { return new Date(iso).toLocaleDateString(getLanguageLocale(language), { year: 'numeric', month: 'short', day: 'numeric' }); } catch { return iso; }
  };

  const handleSync = async () => {
    setSyncing(true);
    setError('');
    try {
      await syncReleases();
      await load();
    } catch (e) {
      setError(t('releaseSyncError'));
    } finally {
      setSyncing(false);
    }
  };

  return (
    <div className="settings-section">
      <div className="section-heading-row">
        <h3 className="section-heading">{t('githubReleaseNotes')}</h3>
        <button className="btn-primary btn-icon-label" onClick={handleSync} disabled={syncing}>
          <RefreshCw size={15} className={syncing ? 'spin-icon' : ''} />
          {syncing ? t('syncingReleases') : t('syncReleases')}
        </button>
      </div>
      <p className="settings-row-sub" style={{ marginBottom: '1.25rem' }}>
        {t('githubReleaseNotesSub')}
      </p>
      {releaseData.last_sync_at && (
        <p className="settings-row-sub" style={{ marginBottom: '0.75rem' }}>
          {t('lastSynced')}: {formatDate(releaseData.last_sync_at)}
        </p>
      )}
      {(error || releaseData.last_sync_error) && (
        <p className="status-error">{error || releaseData.last_sync_error}</p>
      )}

      {loading ? (
        <p className="loading-text">{t('loading')}…</p>
      ) : releaseData.items?.length === 0 ? (
        <p className="settings-row-sub">{t('noGithubReleases')}</p>
      ) : (
        <div className="announcement-history">
          {releaseData.items.map(release => (
            <div key={release.id} className="announcement-history-item">
              <div className="announcement-history-title">
                <Github size={15} />
                <span>{release.title || release.name || release.tag_name}</span>
                {release.prerelease && <em>{t('releasePrerelease')}</em>}
              </div>
              {release.body && <div className="announcement-history-body">{release.body}</div>}
              <div className="announcement-history-meta">
                <strong>{release.tag_name}</strong> · {formatDate(release.published_at || release.created_at)}
                {release.html_url && (
                  <a href={release.html_url} target="_blank" rel="noreferrer">
                    <ExternalLink size={13} /> {t('openOnGitHub')}
                  </a>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/* ─── Recipes Section (Admin: PDF settings + bulk migration) ─────────────── */
function RecipesSection() {
  const { t } = useApp();
  const [cfg, setCfg]       = useState({ recipes_auto_convert_to_pdf: 'false' });
  const [loading, setLoading] = useState(true);
  const [saving, setSaving]   = useState(false);
  const [status, setStatus]   = useState(null);
  const [job, setJob]         = useState(null);
  const [jobError, setJobError] = useState('');
  const [starting, setStarting] = useState(false);
  const pollRef = useRef(null);

  useEffect(() => {
    fetchRecipeSettings()
      .then(data => setCfg(prev => ({ ...prev, ...data })))
      .catch(console.error)
      .finally(() => setLoading(false));
  }, []);

  const f = (key, value) => setCfg(prev => ({ ...prev, [key]: value }));

  const handleSave = async () => {
    setSaving(true); setStatus(null);
    try {
      await saveRecipeSettings(cfg);
      setStatus('saved');
    } catch (e) { setStatus('error:' + e.message); }
    finally { setSaving(false); }
  };

  const loadJobStatus = useCallback(async () => {
    try {
      const result = await fetchPdfMigrationStatus();
      setJob(result.job || null);
    } catch (e) {
      setJobError(t('migrationStatusError'));
    }
  }, [t]);

  useEffect(() => { loadJobStatus(); }, [loadJobStatus]);

  useEffect(() => {
    if (job?.status !== 'running') {
      if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; }
      return;
    }
    if (pollRef.current) return undefined;
    pollRef.current = setInterval(loadJobStatus, 2000);
    return () => {
      if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; }
    };
  }, [job?.status, loadJobStatus]);

  const handleStartMigration = async () => {
    setStarting(true); setJobError('');
    try {
      const result = await startPdfMigration();
      setJob(result.job || result);
    } catch (e) {
      setJobError(t('migrationStartError'));
    } finally {
      setStarting(false);
    }
  };

  const handleCancelMigration = async () => {
    try {
      await cancelPdfMigration();
      await loadJobStatus();
    } catch (e) {
      setJobError(t('migrationCancelError'));
    }
  };

  const running = job?.status === 'running';
  let results = [];
  try { results = JSON.parse(job?.results_json || '[]'); } catch { /* ignore malformed results */ }

  if (loading) return <div className="settings-section"><p className="loading-text">{t('loading')}…</p></div>;

  return (
    <div className="settings-section">
      <h3 className="section-heading">{t('adminRecipes')}</h3>
      <p className="settings-row-sub" style={{ marginBottom: '1.5rem' }}>{t('adminRecipesDesc')}</p>

      <div className="form-stack">
        <div className="settings-row">
          <div className="settings-row-info">
            <p className="settings-row-label">{t('autoConvertToPdf')}</p>
            <p className="settings-row-sub">{t('autoConvertToPdfSub')}</p>
          </div>
          <button type="button" role="switch" aria-checked={cfg.recipes_auto_convert_to_pdf === 'true'} aria-label={t('autoConvertToPdf')} className={`theme-toggle ${cfg.recipes_auto_convert_to_pdf === 'true' ? 'dark' : ''}`}
            onClick={() => f('recipes_auto_convert_to_pdf', cfg.recipes_auto_convert_to_pdf === 'true' ? 'false' : 'true')}>
            <span className="theme-toggle-knob" />
          </button>
        </div>

        {status === 'saved' && <p className="status-success">{t('saved')}</p>}
        {status?.startsWith('error:') && <p className="status-error" role="alert">{t('projectActionFailed')} ({status.slice(6)})</p>}

        <button className="btn-primary" onClick={handleSave} disabled={saving}>
          {saving ? t('saving') : t('saveSettings')}
        </button>

        <div className="settings-divider" />

        <div className="section-heading-row">
          <h4 className="section-subheading">{t('migratePdfTitle')}</h4>
          {running ? (
            <button className="btn-secondary btn-icon-label" onClick={handleCancelMigration}>
              <XCircle size={15} /> {t('cancelMigration')}
            </button>
          ) : (
            <button className="btn-primary btn-icon-label" onClick={handleStartMigration} disabled={starting}>
              <RotateCcw size={15} className={starting ? 'spin-icon' : ''} />
              {starting ? t('startingMigration') : t('migratePdfButton')}
            </button>
          )}
        </div>
        <p className="settings-row-sub" style={{ marginBottom: '1rem' }}>{t('migratePdfSub')}</p>
        <p className="settings-row-sub migration-caveat">{t('migratePdfCaveat')}</p>

        {jobError && <p className="status-error">{jobError}</p>}

        {job && (
          <div className="migration-status-card">
            {running && (
              <>
                <p className="settings-row-sub">
                  {t('migrationProgress')}: {job.processed}/{job.total}
                  {job.current_recipe_title ? ` — ${job.current_recipe_title}` : ''}
                </p>
                <div className="migration-progress-bar">
                  <div
                    className="migration-progress-fill"
                    style={{ width: `${job.total ? Math.round((job.processed / job.total) * 100) : 0}%` }}
                  />
                </div>
              </>
            )}
            {!running && job.status && job.status !== 'interrupted' && (
              <p className="settings-row-sub">
                {t('migrationFinished')} — {t('migrationConverted')}: {job.converted}, {t('migrationSkipped')}: {job.skipped_up_to_date + job.skipped_manual_pdf}, {t('migrationFailed')}: {job.failed}
              </p>
            )}
            {!running && job.status === 'interrupted' && (
              <p className="status-error">{t('migrationInterrupted')}</p>
            )}
            {results.length > 0 && (
              <ul className="migration-results-list">
                {results.map((r, i) => (
                  <li key={`${r.recipe_id}-${i}`}>
                    <strong>{r.title || r.recipe_id}</strong> — {r.outcome === 'manual_pdf' ? t('migrationSkippedManualPdf') : (r.detail || t('migrationFailedGeneric'))}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

/* ─── Template Editor Modal ──────────────────────────────────────────────── */
function TemplateEditorModal({ t, title, subjectKey, bodyKey, subject, body, requiredTokens, availableTokens, onClose, onSave }) {
  const [subj, setSubj]     = useState(subject || '');
  const [bodyText, setBody] = useState(body || '');
  const dirty = useDirty([subj, bodyText]);
  const [testTo, setTestTo] = useState('');
  const [testing, setTesting] = useState(false);
  const [testStatus, setTestStatus] = useState(null);
  const [error, setError]   = useState('');

  const validate = () => {
    for (const tok of requiredTokens) {
      if (!subj.includes(tok) && !bodyText.includes(tok)) {
        return t('requiredTokenMissing').replace('{TOKEN}', tok);
      }
    }
    return '';
  };

  const handleSave = () => {
    const err = validate();
    if (err) { setError(err); return; }
    onSave(subjectKey, bodyKey, subj, bodyText);
  };

  const handleTest = async () => {
    if (!testTo) return;
    setTesting(true); setTestStatus(null);
    try {
      await testMailTemplate(testTo, subj, bodyText);
      setTestStatus('ok');
    } catch (e) { setTestStatus('error:' + e.message); }
    finally { setTesting(false); }
  };

  const insertToken = (tok) => {
    setBody(prev => prev + tok);
  };

  return (
    <Dialog label={title} className="settings-modal settings-modal--wide" onClose={onClose} dirty={dirty}>
      {close => <>
        <div className="modal-header">
          <h3>{title}</h3>
          <button className="modal-close" onClick={close} aria-label={t('close')}><X size={20} /></button>
        </div>
        <div className="modal-body">
          <div className="form-field">
            <label className="form-label" htmlFor="template-subject">{t('emailSubject')}</label>
            <input id="template-subject" className="form-input" value={subj} onChange={e => { setSubj(e.target.value); setError(''); }} placeholder={t('emailSubjectPlaceholder')} />
          </div>
          <div className="form-field" style={{ marginTop: '0.75rem' }}>
            <label className="form-label" htmlFor="template-body">{t('emailBody')}</label>
            <textarea
              id="template-body"
              className="form-input form-textarea"
              value={bodyText}
              onChange={e => { setBody(e.target.value); setError(''); }}
              rows={10}
              placeholder={t('emailBodyPlaceholder')}
            />
          </div>
          <div className="template-tokens">
            <span className="template-tokens-label">{t('insertToken')}</span>
            {availableTokens.map(tok => (
              <button key={tok} className={`token-chip ${requiredTokens.includes(tok) ? 'token-chip--required' : ''}`} onClick={() => insertToken(tok)} type="button">
                {tok}
              </button>
            ))}
            <span className="template-tokens-hint">{t('requiredTokensHint')}</span>
          </div>
          {error && <p className="status-error" style={{ marginTop: '0.5rem' }}>{error}</p>}

          <div className="settings-divider" style={{ margin: '1rem 0' }} />
          <p className="settings-row-sub" style={{ marginBottom: '0.5rem' }}>{t('templateTestHint')}</p>
          <div className="mail-test-row">
            <input className="form-input" value={testTo} onChange={e => setTestTo(e.target.value)} placeholder="test@example.com" aria-label={t('testAddress')} type="email" />
            <button className="btn-secondary" onClick={handleTest} disabled={testing || !testTo}>
              <Send size={15} /> {testing ? t('sending') : t('sendTestEmail')}
            </button>
          </div>
          {testStatus === 'ok' && <p className="status-success" style={{ marginTop: '0.5rem' }}>{t('mailTestOk')}</p>}
          {testStatus?.startsWith('error:') && <p className="status-error" style={{ marginTop: '0.5rem' }} role="alert">{t('projectActionFailed')} ({testStatus.slice(6)})</p>}
        </div>
        <div className="modal-footer">
          <button className="btn-secondary" onClick={close}>{t('cancel')}</button>
          <button className="btn-primary" onClick={handleSave}>{t('saveTemplate')}</button>
        </div>
      </>}
    </Dialog>
  );
}

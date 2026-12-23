import React, { useEffect, useRef, useState } from 'react';
import { ArrowUp, ChevronDown, Search, X } from 'lucide-react';
import { useApp } from '../utils/AppContext';
import { useDialog } from './dialog.tsx';
import { fill } from '../projects/text.ts';
import './CollectionToolbar.css';

export default function CollectionToolbar({
  title,
  heading,
  subtitle,
  searchValue,
  onSearchChange,
  placeholder,
  searchLabel,
  searchType = 'search',
  datalistId,
  datalistOptions = [],
  fieldOptions = [],
  fieldValue = '',
  onFieldChange,
  filterButton,
  middleControls,
  viewOptions = [],
  viewValue,
  onViewChange,
  actions = [],
  primaryAction,
  children,
  compactSearch = false,
}) {
  const { t } = useApp();
  const [fieldOpen, setFieldOpen] = useState(false);
  const [compactVisible, setCompactVisible] = useState(false);
  const fieldMenu = useRef(null);
  const toolbarRef = useRef(null);
  const currentField = fieldOptions.find(option => option.key === fieldValue) || fieldOptions[0];
  const hasFieldSelector = fieldOptions.length > 0 && onFieldChange;

  // ST-164: one button for the card size. It shows the size in use, and each press moves to the next one, back round to the first.
  const viewIndex = Math.max(0, viewOptions.findIndex(option => option.key === viewValue));
  const currentView = viewOptions[viewIndex];
  const nextView = viewOptions[(viewIndex + 1) % (viewOptions.length || 1)];
  const viewCycleLabel = currentView && nextView
    ? fill(t('cardSizeCycle'), { current: currentView.label, next: nextView.label })
    : '';

  useDialog(fieldMenu, { open: fieldOpen, onClose: () => setFieldOpen(false), modal: false });

  useEffect(() => {
    if (!compactSearch) return undefined;

    const updateCompactVisibility = () => {
      const toolbar = toolbarRef.current;
      if (!toolbar) return;
      setCompactVisible(toolbar.getBoundingClientRect().bottom < 0);
    };

    updateCompactVisibility();
    window.addEventListener('scroll', updateCompactVisibility, { passive: true });
    window.addEventListener('resize', updateCompactVisibility);
    return () => {
      window.removeEventListener('scroll', updateCompactVisibility);
      window.removeEventListener('resize', updateCompactVisibility);
    };
  }, [compactSearch]);

  const scrollToTop = () => {
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  return (
    <div
      ref={toolbarRef}
      className={`collection-toolbar ${compactSearch ? 'collection-toolbar--compact-source' : ''}`}
    >
      <div className="collection-toolbar-inner">
        {title && (
          <div className={`collection-toolbar-heading ${primaryAction ? 'collection-toolbar-heading--action' : ''}`}>
            <div className="collection-toolbar-heading-copy">
              {heading ?? <h1>{title}</h1>}
              {subtitle && <p>{subtitle}</p>}
            </div>
            {primaryAction && <button type="button" className="collection-primary-action" onClick={primaryAction.onClick}
              aria-label={primaryAction.label} title={primaryAction.label}>
              {primaryAction.icon}<span>{primaryAction.label}</span>
            </button>}
          </div>
        )}

        <div className={`collection-search ${hasFieldSelector ? 'collection-search--with-field' : ''}`}>
          {hasFieldSelector && (
            <div className="collection-field">
              <button
                type="button"
                className="collection-field-btn"
                onClick={() => setFieldOpen(open => !open)}
                aria-expanded={fieldOpen}
              >
                <span>{currentField?.label}</span>
                <ChevronDown size={13} className={fieldOpen ? 'rotated' : ''} />
              </button>
              {fieldOpen && (
                <div className="collection-field-menu" ref={fieldMenu} tabIndex={-1} role="group" aria-label={t('searchIn')}>
                  {fieldOptions.map(option => (
                    <button
                      type="button"
                      key={option.key}
                      className={`collection-field-option ${fieldValue === option.key ? 'active' : ''}`}
                      aria-pressed={fieldValue === option.key}
                      onClick={() => {
                        onFieldChange(option.key);
                        setFieldOpen(false);
                      }}
                    >
                      {option.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          {hasFieldSelector && <span className="collection-search-divider" />}

          <div className="collection-search-input-wrap">
            <Search size={17} className="collection-search-icon" />
            <input
              list={datalistId}
              type={searchType}
              className="collection-search-input"
              placeholder={placeholder}
              value={searchValue}
              onChange={event => onSearchChange(event.target.value)}
              aria-label={searchLabel || placeholder}
            />
            {datalistId && datalistOptions.length > 0 && (
              <datalist id={datalistId}>
                {datalistOptions.map(option => <option key={option} value={option} />)}
              </datalist>
            )}
            {searchValue && (
              <button
                type="button"
                className="collection-search-clear"
                onClick={() => onSearchChange('')}
                aria-label={t('clearSearch')}
              >
                <X size={16} />
              </button>
            )}
          </div>
        </div>

        <div className="collection-toolbar-rail" role="group" aria-label={t('viewAndFilter')}>
          {filterButton}
          {middleControls}

          {/* ST-164: the card size sits with the other actions, as one button that names the size now in use and the next one. */}
          {currentView && nextView && (
            <button
              type="button"
              className="collection-view-cycle"
              data-view-cycle
              data-view-current={currentView.key}
              onClick={() => onViewChange(nextView.key)}
              title={viewCycleLabel}
              aria-label={viewCycleLabel}
            >
              {currentView.icon}
            </button>
          )}

          {actions.map(action => (
            <button
              type="button"
              key={action.key}
              className={`collection-action ${action.variant === 'secondary' ? 'collection-action--secondary' : ''} ${action.active ? 'active' : ''}`}
              onClick={action.onClick}
              title={action.title || action.label}
              aria-pressed={action.active || undefined}
            >
              {action.icon}
              <span>{action.label}</span>
            </button>
          ))}
        </div>
      </div>
      {children}
      {compactSearch && (
        <div className={`collection-compact-search ${compactVisible ? 'visible' : ''}`} inert={compactVisible ? undefined : ''}>
          <div className={`collection-compact-search-inner ${primaryAction ? 'collection-compact-search-inner--action' : ''}`}>
            <Search size={17} className="collection-compact-search-icon" />
            <input
              type={searchType}
              className="collection-compact-search-input"
              placeholder={placeholder}
              value={searchValue}
              onChange={event => onSearchChange(event.target.value)}
              aria-label={searchLabel || placeholder}
            />
            {searchValue && (
              <button
                type="button"
                className="collection-compact-search-clear"
                onClick={() => onSearchChange('')}
                aria-label={t('clearSearch')}
              >
                <X size={15} />
              </button>
            )}
            {primaryAction && <button type="button" className="collection-primary-action collection-primary-action--compact"
              onClick={primaryAction.onClick} aria-label={primaryAction.label} title={primaryAction.label}>
              {primaryAction.icon}
            </button>}
            <button
              type="button"
              className="collection-compact-top"
              onClick={scrollToTop}
              aria-label={t('backToTop')}
              title={t('backToTop')}
            >
              <ArrowUp size={18} />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

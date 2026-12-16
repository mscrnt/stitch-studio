import React, { useState } from 'react';
import { Play, CheckCircle, FileText, Heart, UserRound } from 'lucide-react';
import { thumbnailUrl } from '../utils/api';
import { useApp } from '../utils/AppContext';
import './RecipeCard.css';
import '../library/library.css';
import '../community/community.css';

export default function RecipeCard({ recipe, onClick, style, selectionMode, selected, onToggleSelect, variant = 'card' }) {
  const { t } = useApp();
  const [imgError, setImgError] = useState(false);
  const status = recipe.project_status || 'none';

  const handleCardClick = () => {
    if (selectionMode) {
      // In selection mode the whole card acts as a toggle
      onToggleSelect(recipe.id);
    } else {
      onClick();
    }
  };

  const statusLabel = status === 'none' ? '' : t(`project_${status}`);

  return (
    <button
      className={[
        'recipe-card fade-in',
        variant === 'list' ? 'recipe-card--list' : '',
        status !== 'none' ? `recipe-card--${status}` : '',
        selectionMode ? 'recipe-card--selectable' : '',
        selected       ? 'recipe-card--selected'   : '',
      ].join(' ')}
      onClick={handleCardClick}
      style={style}
      aria-label={[recipe.title, statusLabel, recipe.favorite && t('favorite'), recipe.personal && t('onlyYou')].filter(Boolean).join(', ')}
      aria-pressed={selectionMode ? Boolean(selected) : undefined}
    >
      <div className="recipe-card-thumb">
        {recipe.thumbnail_path && !imgError ? (
          <img
            src={thumbnailUrl(recipe.id, recipe.thumbnail_version)}
            alt=""
            loading="lazy"
            onError={() => setImgError(true)}
          />
        ) : (
          <div className="recipe-card-placeholder">
            <span>{recipe.file_type === 'text' ? <FileText size={44} aria-hidden="true" /> : recipe.file_type === 'pdf' ? '📄' : '🖼️'}</span>
          </div>
        )}

        {/* ── Selection checkbox — top-left of thumbnail ── */}
        {/* Always in the DOM so CSS can animate it in/out smoothly. The whole card is the control. */}
        <span
          aria-hidden="true"
          className={[
            'recipe-select-btn',
            selectionMode ? 'visible' : '',
            selected      ? 'checked' : '',
          ].join(' ')}
        >
          {selected
            ? <CheckCircle size={16} />
            : <span className="recipe-select-circle" />
          }
        </span>

        <span className="recipe-type-badge">
          {{ pdf: 'PDF', text: 'TXT' }[recipe.file_type] || 'IMG'}
        </span>
        {recipe.favorite && <span className="recipe-favorite-badge"><Heart size={14} fill="currentColor" /></span>}
        {statusLabel && (
          <span className={`recipe-status-badge recipe-status-badge--${status}`}>
            {status === 'completed' ? <CheckCircle size={12} /> : status === 'active' ? <Play size={12} /> : null} {statusLabel}
          </span>
        )}
        {recipe.avg_score != null && (
          <span className="recipe-score-badge">
            ★ {recipe.avg_score}
          </span>
        )}
      </div>

      <div className="recipe-card-info">
        <h3 className="recipe-card-title">{recipe.title}</h3>
        {recipe.personal && <p className="recipe-card-own"><UserRound size={12} /> {t('onlyYou')}</p>}
        {recipe.categories.length > 0 && (
          <p className="recipe-card-categories">
            {recipe.categories.join(' · ')}
          </p>
        )}
        {recipe.found_in_text && <p className="recipe-card-found">{recipe.found_in_text}</p>}
        {recipe.tags.length > 0 && (
          <div className="recipe-card-tags">
            {recipe.tags.slice(0, 3).map(tag => (
              <span key={tag} className="recipe-tag">{tag}</span>
            ))}
            {recipe.tags.length > 3 && (
              <span className="recipe-tag-more">+{recipe.tags.length - 3}</span>
            )}
          </div>
        )}
      </div>
    </button>
  );
}

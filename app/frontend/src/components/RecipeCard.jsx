import React, { useId, useState } from 'react';
import { Play, CheckCircle, FileText, Heart } from 'lucide-react';
import { thumbnailUrl } from '../utils/api';
import { useApp } from '../utils/AppContext';
import {fill} from '../projects/text.ts';
import './RecipeCard.css';
import '../library/library.css';

/** One pattern among one's own. ST-187: a pattern shared with this person is drawn the same way, with its own picture
 * address (picture) and who shared it (byline), and without what only one's own patterns have. */
export default function RecipeCard({ recipe, onClick, style, selectionMode, selected, onToggleSelect, variant = 'card', picture, byline, cardProps }) {
  const { t } = useApp();
  const [imgError, setImgError] = useState(false);
  const bylineId = useId();
  const status = recipe.project_status || 'none';
  const categories = recipe.categories ?? [], tags = recipe.tags ?? [];
  const src = picture ?? (recipe.thumbnail_path ? thumbnailUrl(recipe.id, recipe.thumbnail_version) : null);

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
    <div className={`recipe-card-wrap${variant === 'list' ? ' recipe-card-wrap--list' : ''}${onToggleSelect ? ' recipe-card-wrap--selectable' : ''}`}>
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
      aria-label={[recipe.title, statusLabel, recipe.favorite && t('favorite')].filter(Boolean).join(', ')}
      aria-pressed={selectionMode ? Boolean(selected) : undefined}
      aria-describedby={byline ? bylineId : undefined}
      {...cardProps}
    >
      <div className="recipe-card-thumb">
        {src && !imgError ? (
          <img
            src={src}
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
        {statusLabel && variant !== 'list' && (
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
        {byline && <p className="recipe-card-byline" id={bylineId}>{byline}</p>}
        {/* In a list the picture stays clear: how far the project is stands under the title (ST-165). */}
        {statusLabel && variant === 'list' && (
          <span className={`recipe-status-badge recipe-status-badge--${status} recipe-status-badge--inline`} data-card-status={status}>
            {status === 'completed' ? <CheckCircle size={12} /> : status === 'active' ? <Play size={12} /> : null} {statusLabel}
          </span>
        )}
        {categories.length > 0 && (
          <p className="recipe-card-categories">
            {categories.join(' · ')}
          </p>
        )}
        {recipe.found_in_text && <p className="recipe-card-found">{recipe.found_in_text}</p>}
        {tags.length > 0 && (
          <div className="recipe-card-tags">
            {tags.slice(0, 3).map(tag => (
              <span key={tag} className="recipe-tag">{tag}</span>
            ))}
            {tags.length > 3 && (
              <span className="recipe-tag-more">+{tags.length - 3}</span>
            )}
          </div>
        )}
      </div>
    </button>
    {onToggleSelect&&<label className="recipe-card-check">
      <input type="checkbox" aria-label={fill(t('folderSelect'),{name:recipe.title})} checked={!!selected} onChange={()=>onToggleSelect(recipe.id)}/>
    </label>}
    </div>
  );
}

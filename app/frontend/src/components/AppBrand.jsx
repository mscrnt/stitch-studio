import { useApp } from '../utils/AppContext';
import { BRAND_ICON, BRAND_LOGO } from '../brand/bundled.ts';
import './AppBrand.css';

const DEFAULT_TITLE = 'Stitch Studio';

/** Drawn inline so the colours follow the theme chosen in the app. The name is given once, as text beside it. */
function Art({ art, className }) {
  return (
    <svg className={`brand-art ${className}`} viewBox={art.viewBox} aria-hidden="true" focusable="false">
      {art.shapes.map(shape => <path key={shape.part} className={`brand-art-${shape.part}`} fill={shape.fill} fillRule={shape.fillRule} d={shape.d} />)}
    </svg>
  );
}

/**
 * The owner's wide logo carries the words Stitch Studio, so it appears only while the
 * app has its own name and icon. An operator's title or icon replaces it, with the
 * square icon or the operator's icon beside the operator's title.
 */
export default function AppBrand({ variant = 'shell', compact = false }) {
  const { branding } = useApp();
  const title = branding?.title || DEFAULT_TITLE;
  const customIcon = branding?.has_custom_icon ? branding.icon_url : null;
  const ownName = !customIcon && !branding?.has_custom_title && title === DEFAULT_TITLE;
  const classes = `brand-mark brand-mark--${variant}${compact ? ' brand-mark--compact' : ''}`;
  if (ownName && !compact) {
    return (
      <div className={`${classes} brand-mark--logo`}>
        <Art art={BRAND_LOGO} className="brand-mark-logo" />
        <span className="brand-mark-name">{title}</span>
      </div>
    );
  }
  return (
    <div className={classes}>
      {customIcon
        ? <img className="brand-mark-icon" src={customIcon} alt="" aria-hidden="true" />
        : <Art art={BRAND_ICON} className="brand-mark-icon brand-mark-icon--art" />}
      <span className={compact ? 'brand-mark-name' : 'brand-mark-title'} title={compact ? undefined : title}>{title}</span>
    </div>
  );
}

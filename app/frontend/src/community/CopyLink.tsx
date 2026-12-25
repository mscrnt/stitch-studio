/** ST-181: the link to one Community pattern, to paste anywhere (community/link.ts). As the other copy buttons: none
 * where the browser cannot copy (without https), and "Copied" once it is. */
import { useState } from 'react';
import { Check, Link2 } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { patternLink } from './link.ts';

export default function CopyLink({ id }: { id: string }) {
  const { t } = useApp();
  const [copied, setCopied] = useState(false);
  if (!navigator.clipboard) return null;
  const copy = async () => { try { await navigator.clipboard.writeText(patternLink(id)); setCopied(true); } catch { /* it can still be shared from the address */ } };
  return (
    <button type="button" className="project-button" data-copy-link onClick={() => void copy()}>
      {copied ? <Check size={16} aria-hidden="true" /> : <Link2 size={16} aria-hidden="true" />} {copied ? t('temporaryCopied') : t('communityCopyLink')}
    </button>
  );
}

import { useState } from 'react';
import { useApp } from './app.ts';
import { KeptBadge } from '../offline/Offline.tsx';
import { usePinnedFile } from '../offline/keep.ts';
import { counterName } from './text.ts';
import type { ProjectSummary } from './types.ts';
import './projects.css';

export default function ProjectCard({ project, onOpen, highlight = '' }: {
  project: ProjectSummary; onOpen: (id: string) => void; highlight?: string;
}) {
  const { t } = useApp();
  const [noImage, setNoImage] = useState(false);
  const picture = usePinnedFile(project.id, project.thumbnail_asset_id);
  const counted = project.counters.filter(counter => counter.value > 0);
  return (
    <button type="button" className={`project-card ${highlight ? 'project-card--highlight' : ''}`} onClick={() => onOpen(project.id)}>
      <span className="project-card-thumb">
        {picture && !noImage
          ? <img src={picture} alt="" loading="lazy" onError={() => setNoImage(true)} />
          : <span aria-hidden="true">{project.name.slice(0, 1)}</span>}
      </span>
      <span className="project-card-copy">
        {highlight && <span className="project-card-action">{highlight}</span>}
        <strong>{project.name}</strong>
        {project.name !== project.pattern_title && <span className="project-card-pattern">{project.pattern_title}</span>}
        <span className="project-card-facts">
          <span className={`project-badge project-badge--${project.status}`}>{t(`project_${project.status}`)}</span>
          {project.section && <span>{project.section}</span>}
          <KeptBadge projectId={project.id} />
          {counted.slice(0, 3).map(counter => <span key={counter.key}>{counterName(t, counter)} {counter.value}</span>)}
        </span>
      </span>
    </button>
  );
}

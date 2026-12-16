import { useMemo } from 'react';
import { RecipeMarkdown } from '../components/RecipeReader.jsx';
import type { TextFormat } from '../projects/types.ts';
import './library.css';

const MOST_PARTS = 2000;

/**
 * A pattern's text for reading. Plain text is shown exactly as it is, because crochet patterns are full of signs
 * that Markdown would swallow. In both cases the parts are direct children of `.recipe-markdown`.
 */
export default function PatternText({ content, format, prefix, below }: { content: string; format: TextFormat; prefix?: string; below?: number }) {
  const parts = useMemo(() => {
    if (format !== 'plain') return [];
    const found = content.replace(/\n+$/, '').split(/\n(?=\n+[^\n])/);
    const size = Math.ceil(found.length / MOST_PARTS);
    return size === 1 ? found : Array.from({ length: Math.ceil(found.length / size) }, (_, index) => found.slice(index * size, (index + 1) * size).join('\n'));
  }, [content, format]);
  if (format !== 'plain') return <RecipeMarkdown content={content} prefix={prefix} below={below} />;
  return <div className="recipe-markdown pattern-plain">{parts.map((part, index) => <p key={index}>{index ? part.replace(/^\n/, '') : part}</p>)}</div>;
}

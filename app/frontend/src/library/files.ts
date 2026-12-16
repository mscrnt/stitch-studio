/** Which chosen files can be imported, and which of them belong together. */
export type Kind = 'pdf' | 'text' | 'images';
export interface Group { name: string; files: File[]; kind: Kind }

const KINDS: Record<string, Kind> = { pdf: 'pdf', txt: 'text', md: 'text', markdown: 'text', jpg: 'images', jpeg: 'images', png: 'images', webp: 'images' };
const kindOf = (file: File) => KINDS[file.name.split('.').pop()!.toLowerCase()];
export const ACCEPT = Object.keys(KINDS).map(extension => `.${extension}`).join(',');

/**
 * Which files make one pattern: each PDF and each text file is one, the pictures of a folder are one together.
 * Pictures are in the order of their names, so that page 10 comes after page 9.
 */
export function groupFiles(files: File[], pictures: string): { groups: Group[]; left: File[] } {
  const groups = new Map<string, Group>(), left: File[] = [];
  for (const file of files) {
    const kind = kindOf(file);
    const folder = file.webkitRelativePath.split('/').slice(0, -1);
    if (!kind) { if (!file.name.startsWith('.')) left.push(file); continue; }
    const key = kind === 'images' ? `images:${folder.join('/')}` : `${kind}:${file.webkitRelativePath || `${groups.size}:${file.name}`}`;
    const group = groups.get(key) ?? { name: kind === 'images' ? folder.at(-1) ?? pictures : file.name, files: [], kind };
    group.files.push(file);
    groups.set(key, group);
  }
  for (const group of groups.values()) group.files.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
  return { groups: [...groups.values()], left };
}

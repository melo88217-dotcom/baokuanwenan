import type { MaterialOut } from '../types';

const directoryIndexSlugs = new Set(['tools', 'sources', 'questions', 'people']);
const directoryIndexFiles = new Set(['index.md', '_index.md']);

function normalizedPathParts(path: string) {
  return path
    .replace(/\\/g, '/')
    .split('/')
    .map((part) => part.trim().toLowerCase())
    .filter(Boolean);
}

export function isCopywritingMaterial(material: Pick<MaterialOut, 'path' | 'summary' | 'tags' | 'title'>) {
  const parts = normalizedPathParts(material.path);
  if (parts.length > 0 && directoryIndexFiles.has(parts[parts.length - 1])) {
    return false;
  }

  const titleTokens = material.title.toLowerCase().split(/[\s/_-]+/).filter(Boolean);
  const tags = material.tags.map((tag) => tag.trim().toLowerCase());
  const looksLikeDirectoryNote = material.summary.includes('本目录');
  return !(looksLikeDirectoryNote && [...titleTokens, ...tags].some((value) => directoryIndexSlugs.has(value)));
}

export function getVisibleCopywritingMaterials<T extends Pick<MaterialOut, 'path' | 'summary' | 'tags' | 'title'>>(
  materials: T[]
) {
  return materials.filter(isCopywritingMaterial);
}

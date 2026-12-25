import type { RankedFile } from '@blast-radius/api-client';
import { nameOf, symbolsOf, type MapFile, type Role } from './map-file';

export const ROLES: Record<Role, string> = {
  edit: 'most likely to change',
  check: 'worth checking',
  unaffected: 'not affected',
};

const CHANNELS: Record<RankedFile['found_by'][number], string> = {
  lexical: 'by its words',
  vector: 'by its meaning',
  graph: 'through the graph',
};

export function foundBy(channels: RankedFile['found_by']): string {
  const ways = channels.map((channel) => CHANNELS[channel]);
  return ways.length < 2 ? ways.join('') : `${ways.slice(0, -1).join(', ')} and ${ways.at(-1)}`;
}

/** How a file is connected to the ticket, in words. */
export function connection(file: RankedFile): string {
  if (file.relation === 'entry') return `matches the ticket, found ${foundBy(file.found_by)}`;
  const steps = file.hops === 1 ? 'directly' : `over ${file.hops} steps`;
  const start = nameOf(file.path[0]?.file ?? '');
  return file.relation === 'dependent' ? `uses ${start} ${steps}` : `is used by ${start} ${steps}`;
}

/** What a screen reader says for a mark on the map. */
export function describe(file: MapFile): string {
  const judged = file.role ? ROLES[file.role] : file.evidence.length > 0 ? 'not judged yet' : 'not shown to the model';
  return `${file.file}, ${judged}, ${connection(file)}`;
}

export function way(file: RankedFile): string {
  return symbolsOf(file.path).join(' → ');
}

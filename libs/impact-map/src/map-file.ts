import type { ImpactItem, PathStep, RankedFile } from '@blast-radius/api-client';

export type Role = ImpactItem['role'];

/** A file on the map: what the search knows about it, plus what the model said. */
export interface MapFile extends RankedFile {
  /** `null` until the model has judged it. A file with several pieces of evidence counts as its strongest one. */
  role: Role | null;
  /** Ids of its evidence, for example `E03`. Empty when the file was found but not shown to the model. */
  evidence: string[];
}

export type Shape = 'code' | 'test' | 'other';

const CODE = new Set(['python', 'typescript', 'tsx', 'javascript', 'jsx']);

export function shapeOf(file: RankedFile): Shape {
  if (file.is_test) return 'test';
  return CODE.has(file.language) ? 'code' : 'other';
}

export function folderOf(path: string): string {
  return path.slice(0, Math.max(0, path.lastIndexOf('/')));
}

/** The files on the way from an entry point to this one, both included. Steps inside one file count once. */
export function chainOf(file: RankedFile): string[] {
  if (file.path.length === 0) return [file.file];
  return file.path.map((step) => step.file).filter((name, index, all) => name !== all[index - 1]);
}

/** The symbols on that way, for reading: `split → pay_out → close_batch`. */
export function symbolsOf(path: PathStep[]): string[] {
  return path.map((step) => step.symbol?.split('.').at(-1) ?? nameOf(step.file));
}

export function nameOf(path: string): string {
  return path.slice(path.lastIndexOf('/') + 1);
}

/** The shortest end of each path that no other path shares: `service.py`, or `payouts/service.py` if there are two. */
export function shortNames(paths: readonly string[]): Map<string, string> {
  const names = new Map<string, string>();
  for (const path of paths) {
    const parts = path.split('/');
    let length = 1;
    const name = () => parts.slice(-length).join('/');
    while (length < parts.length && paths.some((other) => other !== path && `/${other}`.endsWith(`/${name()}`))) length += 1;
    names.set(path, name());
  }
  return names;
}

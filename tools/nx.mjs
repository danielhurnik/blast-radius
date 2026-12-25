#!/usr/bin/env node
// Runs Nx with its caches inside .local/ and without a daemon, questions or reports. Used by the npm scripts.
import { spawnSync } from 'node:child_process';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { root } from './uv.mjs';

const local = join(root, '.local');
export const nxPath = join(root, 'node_modules', 'nx', 'dist', 'bin', 'nx.js');

export function nodeEnv() {
  return {
    ...process.env,
    npm_config_cache: join(local, 'npm-cache'),
    NX_DAEMON: 'false',
    NX_NO_CLOUD: 'true',
    NX_TUI: 'false',
    NX_NATIVE_FILE_CACHE_DIRECTORY: join(local, 'nx', 'native'),
    NODE_COMPILE_CACHE: join(local, 'nx', 'compile-cache'),
  };
}

export function nx(args) {
  return spawnSync(process.execPath, [nxPath, ...args], { cwd: root, stdio: 'inherit', env: nodeEnv() }).status ?? 1;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.exit(nx([...process.argv.slice(2), '--outputStyle=static']));
}

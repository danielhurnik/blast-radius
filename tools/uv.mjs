#!/usr/bin/env node
// Runs the project's own copy of uv with every cache and environment inside .local/.
// `node tools/uv.mjs run pytest` works from any folder; it always acts on services/engine.
import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const local = join(root, '.local');
const engine = join(root, 'services', 'engine');

export const uvPath = join(local, 'tools', 'uv', 'bin', process.platform === 'win32' ? 'uv.exe' : 'uv');
export const pythonPath =
  process.platform === 'win32'
    ? join(local, 'venv', 'Scripts', 'python.exe')
    : join(local, 'venv', 'bin', 'python');

export function uvEnv(env = process.env) {
  const result = {
    ...env,
    UV_CACHE_DIR: join(local, 'uv', 'cache'),
    UV_PROJECT_ENVIRONMENT: join(local, 'venv'),
    // Use the Python that is on this machine. Never download one, never touch the registry or the user's PATH.
    UV_PYTHON_DOWNLOADS: 'never',
    UV_PYTHON_PREFERENCE: 'only-system',
    UV_PYTHON_INSTALL_DIR: join(local, 'uv', 'python'),
    UV_PYTHON_INSTALL_REGISTRY: '0',
    UV_TOOL_DIR: join(local, 'uv', 'tools'),
    UV_NO_PROGRESS: '1',
    PYTHONUTF8: '1',
    BLAST_ROOT: root,
  };
  // An activated virtual environment of another project would only produce warnings.
  delete result.VIRTUAL_ENV;
  return result;
}

export function uv(args, options = {}) {
  if (!existsSync(uvPath)) {
    console.error('The Python tools are not installed yet. Run `npm run setup` first.');
    return 127;
  }
  const done = spawnSync(uvPath, args, { cwd: engine, stdio: 'inherit', env: uvEnv(), ...options });
  if (done.error) console.error(String(done.error));
  return done.status ?? 1;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.exit(uv(process.argv.slice(2)));
}

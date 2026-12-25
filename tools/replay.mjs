#!/usr/bin/env node
// Builds the page that plays the recorded demo without an API, into .local/replay. Any web server can hand it out.
//   npm run replay                        for this computer; it says how to look at it
//   npm run replay -- /blast-radius/      for a web server that has the page in this folder
//   npm run replay -- / <recording.json>  with another recording
import { spawnSync } from 'node:child_process';
import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { nx, nodeEnv } from './nx.mjs';
import { root } from './uv.mjs';

const [base = '/', from = join(root, 'docs', 'replay', 'recording.json')] = process.argv.slice(2);
const folder = join(root, '.local', 'replay');
const vite = join(root, 'node_modules', 'vite', 'bin', 'vite.js');
const { brief, ...recording } = JSON.parse(readFileSync(resolve(from), 'utf8'));

must(nx(['run', 'api-client:codegen', '--outputStyle=static']));
must(spawnSync(process.execPath, [vite, 'build', '--mode', 'replay', '--base', base], { cwd: join(root, 'apps', 'web'), stdio: 'inherit', env: nodeEnv() }).status);

writeFileSync(join(folder, 'recording.json'), JSON.stringify(recording));
const run = join(folder, 'api', 'runs', brief.runId);
mkdirSync(run, { recursive: true });
writeFileSync(join(run, 'brief.md'), brief.markdown);
// GitHub Pages shows this file for every address that is not a file, for example /runs/…
copyFileSync(join(folder, 'index.html'), join(folder, '404.html'));
writeFileSync(join(folder, '.nojekyll'), '');
if (base === '/') console.log('\nTo look at it: node node_modules/vite/bin/vite.js preview --outDir .local/replay');

function must(status) {
  if (status !== 0) process.exit(status ?? 1);
}

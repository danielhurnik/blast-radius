#!/usr/bin/env node
// Films the demo. It plays in a browser without a window, and every caption becomes one picture.
//   npm run demo:capture                  with the real models, into docs/media for the README
//   npm run demo:capture -- --scripted    with canned answers, into .local/capture; the end-to-end test does this
// Both fail if the page reports an error, or if it asks anything but this computer.
import { spawn } from 'node:child_process';
import { mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { join, relative } from 'node:path';
import { animate } from './apng.mjs';
import { Browser } from './browser.mjs';
import { root } from './uv.mjs';

const SIZE = { width: 1440, height: 900 };
const SETTLE_MS = 900; // the map needs this long to draw itself
const SHORTEST_MS = 1_800;
const WORDS_PER_SECOND = 4;
const SINGLE = { search: 'map', check: 'check', bounce: 'brief', resume: 'resumed', audit: 'approved', evals: 'evals' };

const options = process.argv.slice(2);
const scripted = options.includes('--scripted');
const folder = scripted ? join(root, '.local', 'capture') : join(root, 'docs', 'media');
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const started = Date.now();
const demo = spawn(process.execPath, [join(root, 'tools', 'blast.mjs'), 'demo', '--no-open', '--exit-when-done', ...options], { stdio: ['ignore', 'pipe', 'inherit'] });
const ended = new Promise((resolve) => demo.once('exit', resolve));
const url = await addressOf(demo);

const browser = await Browser.start();
let page;
let frames;
try {
  page = await browser.open(url, SIZE);
  frames = await film(page);
} finally {
  await browser.close();
}
const code = await ended;

const problems = [];
if (code !== 0) problems.push(`The demo ended with code ${code}.`);
if (frames.at(-1)?.beat !== 'end') problems.push(`The demo stopped at "${frames.at(-1)?.beat ?? 'nothing'}".`);
const strangers = [...page.hosts].filter((host) => host !== '127.0.0.1');
if (strangers.length > 0) problems.push(`The page has asked other computers: ${strangers.join(', ')}.`);
problems.push(...page.errors.map((error) => `The page reports: ${error}`));

if (frames.length > 0) save(frames);
console.log(`\n${frames.length} pictures in ${relative(root, folder)}, ${Math.round((Date.now() - started) / 1000)} s in all.`);
if (problems.length > 0) {
  console.error(problems.join('\n'));
  process.exitCode = 1;
}

/** Reads what the demo prints until it says where the page is, and passes everything on. */
function addressOf(child) {
  return new Promise((resolve, reject) => {
    let said = '';
    child.stdout.on('data', (chunk) => {
      process.stdout.write(chunk);
      said += chunk;
      const found = /Page: (http:\/\/127\.0\.0\.1:\d+)/.exec(said);
      if (found) resolve(found[1]);
    });
    child.once('exit', (code) => reject(new Error(`The demo ended with code ${code} before it had a page.`)));
  });
}

/** One picture for every caption, taken when the page has come to rest. */
async function film(page) {
  const taken = [];
  let last = '';
  while (demo.exitCode === null) {
    const now = await fetch(`${url}/api/demo`).then((reply) => reply.json(), () => null); // null while the API is down
    if (now === null || now.caption === last) {
      await pause(100);
      continue;
    }
    last = now.caption;
    await pause(SETTLE_MS);
    if (demo.exitCode !== null) break;
    const ms = Math.max(SHORTEST_MS, (now.caption.split(' ').length / WORDS_PER_SECOND) * 1000);
    taken.push({ beat: now.beat, png: await page.picture(), ms });
  }
  return taken;
}

function save(frames) {
  rmSync(folder, { recursive: true, force: true });
  mkdirSync(folder, { recursive: true });
  writeFileSync(join(folder, 'demo.png'), animate(frames));
  for (const [beat, name] of Object.entries(SINGLE)) {
    const frame = frames.findLast((candidate) => candidate.beat === beat);
    if (frame) writeFileSync(join(folder, `${name}.png`), frame.png);
  }
}

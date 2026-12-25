#!/usr/bin/env node
// Films the demo. It plays in a browser without a window, and every caption becomes one picture.
// Everything that the API says is recorded as well, for the page that plays the demo without it (`npm run replay`).
//   npm run demo:capture                  with the real models, into docs/media for the README, and docs/replay
//   npm run demo:capture -- --scripted    with canned answers, into .local/capture; the end-to-end test does this
// Both fail if the page reports an error, or if it asks anything but this computer.
import { spawn, spawnSync } from 'node:child_process';
import { mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { homedir, userInfo } from 'node:os';
import { join, relative } from 'node:path';
import { animate } from './apng.mjs';
import { Browser } from './browser.mjs';
import { Recorder } from './record.mjs';
import { root } from './uv.mjs';

const SIZE = { width: 1440, height: 900 };
const SETTLE_MS = 900; // the map needs this long to draw itself
const SHORTEST_MS = 1_800;
const WORDS_PER_SECOND = 4;
const SINGLE = { search: 'map', check: 'check', bounce: 'brief', resume: 'resumed', audit: 'approved', evals: 'evals' };

const options = process.argv.slice(2);
const scripted = options.includes('--scripted');
const folder = scripted ? join(root, '.local', 'capture') : join(root, 'docs', 'media');
const recordingFolder = scripted ? folder : join(root, 'docs', 'replay');
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const started = Date.now();
const demo = spawn(process.execPath, [join(root, 'tools', 'blast.mjs'), 'demo', '--no-open', ...options], {
  stdio: ['ignore', 'pipe', 'inherit'],
  env: { ...process.env, LOGNAME: 'demo' }, // the audit log names the account, and the recording is made to be published
});
const ended = new Promise((resolve) => demo.once('exit', resolve));
const url = await addressOf(demo);

const recorder = new Recorder(url);
const listening = recorder.listen(() => demo.exitCode !== null);
const browser = await Browser.start();
let page;
let frames;
let recording;
const problems = [];
try {
  page = await browser.open(url, SIZE);
  frames = await film(page);
  await listening;
  recording = await recorder.finish().catch((error) => void problems.push(`There is no recording: ${error.message}`));
  if (demo.exitCode !== null) problems.push(`The demo ended with code ${demo.exitCode}.`);
} finally {
  await browser.close();
  // It would stay open for whoever watches it, and nobody does. Neo4j and Ollama end with it.
  if (process.platform === 'win32') spawnSync('taskkill', ['/pid', String(demo.pid), '/t', '/f'], { stdio: 'ignore' });
  else demo.kill();
  await ended;
}

if (frames.at(-1)?.beat !== 'end') problems.push(`The demo stopped at "${frames.at(-1)?.beat ?? 'nothing'}".`);
const strangers = [...page.hosts].filter((host) => host !== '127.0.0.1');
if (strangers.length > 0) problems.push(`The page has asked other computers: ${strangers.join(', ')}.`);
problems.push(...page.errors.map((error) => `The page reports: ${error}`));

if (frames.length > 0) save(frames);
if (recording) {
  const text = JSON.stringify(recording);
  const mine = [homedir(), userInfo().username].filter((name) => text.includes(JSON.stringify(name).slice(1, -1)));
  if (mine.length > 0) problems.push(`The recording names this computer's user or folders (${mine.join(', ')}), so it was not saved.`);
  else {
    mkdirSync(recordingFolder, { recursive: true });
    writeFileSync(join(recordingFolder, 'recording.json'), `${text}\n`);
  }
}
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
  while (demo.exitCode === null && !(recorder.isOver && recorder.last.caption === last)) {
    const now = recorder.last;
    if (!now?.caption || now.caption === last) {
      await pause(100);
      continue;
    }
    last = now.caption;
    await pause(SETTLE_MS);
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

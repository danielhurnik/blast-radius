#!/usr/bin/env node
// The way into everything: `npm start`, `npm run demo` and the others end up here.
// Only `setup` uses the network. All other commands run the project's own Python and stay on this computer.
import { spawn } from 'node:child_process';
import { missing, setup, SetupError } from './setup.mjs';
import { pythonPath, root, uvEnv } from './uv.mjs';

const SETUP_NEEDED = 3;
const [command, ...rest] = process.argv.slice(2);

try {
  if (command === 'setup') {
    await setup();
    console.log('\nChecking what this computer has to provide:\n');
    process.exitCode = await blast(['doctor']);
    if (process.exitCode === 0) console.log('\nReady. `npm run demo` plays the demo, `npm start` opens an empty page for your own tickets.');
  } else {
    const wanted = await missing();
    if (wanted.length > 0) {
      console.error(`Not installed yet: ${wanted.join(', ')}.\nRun \`npm run setup\` first.`);
      process.exitCode = SETUP_NEEDED;
    } else {
      process.exitCode = await blast(command ? [command, ...rest] : ['--help']);
    }
  }
} catch (error) {
  if (!(error instanceof SetupError)) throw error;
  console.error(`\n${error.message}`);
  process.exitCode = 1;
}

/** Runs `python -m blast_radius ...` in this terminal and returns its exit code. */
function blast(args) {
  // Ctrl+C reaches Python directly. Node only has to stay until Python has stopped everything.
  process.on('SIGINT', () => {});
  return new Promise((resolve, reject) => {
    const python = spawn(pythonPath, ['-X', 'utf8', '-m', 'blast_radius', ...args], { stdio: 'inherit', env: { ...uvEnv(), BLAST_ROOT: process.env.BLAST_ROOT ?? root } });
    python.on('error', reject);
    python.on('exit', (code) => resolve(code ?? 1));
  });
}

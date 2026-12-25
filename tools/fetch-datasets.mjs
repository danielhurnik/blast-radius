#!/usr/bin/env node
// Fetches the public repositories and issue texts for the independent evals into .local/datasets.
// Apart from `npm run setup` this is the only command that goes online. Only `npm run eval -- flask requests hono`
// needs what it fetches. The issue texts have no stated licence, so they are never committed.
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { root } from './uv.mjs';

const SWE_BENCH = 'https://datasets-server.huggingface.co/filter';
const FIELDS = ['instance_id', 'base_commit', 'created_at', 'problem_statement', 'patch', 'test_patch'];
const PAGE = 100;

const sources = JSON.parse(readFileSync(join(root, 'evals', 'datasets', 'sources.json'), 'utf8'));
const datasets = join(root, '.local', 'datasets');
const issues = join(datasets, 'swebench');
mkdirSync(issues, { recursive: true });

try {
  for (const [name, source] of Object.entries(sources)) {
    cloneRepository(name, source);
    if (source.tickets === 'swe-bench') await fetchIssues(name, source);
  }
  console.log('\nReady. `npm run eval -- flask requests hono` scores the search on them.');
} catch (error) {
  console.error(`\n${error.message}\nWhat has arrived is kept. Run the command again to continue.`);
  process.exitCode = 1;
}

function cloneRepository(name, { title, git, commit }) {
  const target = join(datasets, `${name}.git`);
  if (has(target, commit)) return console.log(`ready    ${title}, its history`);
  console.log(`fetch    ${title}, its history\n         ${git}`);
  const draft = `${target}.part`;
  for (const folder of [draft, target]) rmSync(folder, { recursive: true, force: true });
  const { status } = spawnSync('git', ['clone', '--quiet', '--bare', git, draft], { stdio: 'inherit' });
  if (status !== 0) throw new Error(`${title} could not be cloned.`);
  if (!has(draft, commit)) throw new Error(`${title} no longer contains commit ${commit}.`);
  renameSync(draft, target);
}

function has(repository, commit) {
  return existsSync(repository) && spawnSync('git', ['--git-dir', repository, 'cat-file', '-e', `${commit}^{commit}`], { stdio: 'ignore' }).status === 0;
}

/** SWE-bench pairs GitHub issues with the pull requests that solved them: https://www.swebench.com */
async function fetchIssues(name, { title, git }) {
  const target = join(issues, `${name}.json`);
  if (existsSync(target)) return console.log(`ready    ${title}, issue texts`);
  const repository = new URL(git).pathname.slice(1).replace(/\.git$/, '');
  console.log(`fetch    ${title}, issue texts\n         ${SWE_BENCH}`);
  const rows = [];
  for (let total = Infinity; rows.length < total; ) {
    const query = new URLSearchParams({
      dataset: 'princeton-nlp/SWE-bench',
      config: 'default',
      split: 'test',
      where: `"repo"='${repository}'`,
      offset: rows.length,
      length: PAGE,
    });
    const reply = await fetch(`${SWE_BENCH}?${query}`).catch((error) => {
      throw new Error(`The issue texts could not be fetched (${error.cause?.code ?? error.message}). Is this computer online?`);
    });
    if (!reply.ok) throw new Error(`The issue texts could not be fetched: the server answered with status ${reply.status}.`);
    const page = await reply.json();
    if (page.rows.length === 0) throw new Error(`The server sent ${rows.length} of ${page.num_rows_total} issue texts.`);
    rows.push(...page.rows.map(({ row }) => Object.fromEntries(FIELDS.map((field) => [field, row[field]]))));
    total = page.num_rows_total;
  }
  writeFileSync(`${target}.part`, JSON.stringify(rows, null, 1) + '\n');
  renameSync(`${target}.part`, target);
}

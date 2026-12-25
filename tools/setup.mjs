// Installs everything into .local/ and node_modules/. The only command of this project that uses the network.
// Every step has a stamp. A step whose stamp has not changed is skipped, so an interrupted setup is simply run again.
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { createReadStream, createWriteStream, existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { readdir } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { Readable } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { nodeEnv, nx, nxPath } from './nx.mjs';
import { pythonPath, root, uv, uvPath } from './uv.mjs';

const pins = JSON.parse(readFileSync(join(root, 'tools', 'pins.json'), 'utf8'));
const local = join(root, '.local');
const stampFile = join(local, 'run', 'setup.json');

export class SetupError extends Error {}

// -- steps -------------------------------------------------------------------------------------------------------------

const steps = [
  {
    name: 'uv',
    title: 'uv, the package manager for Python (16 MB)',
    there: () => existsSync(uvPath),
    stamp: () => hashFiles(['tools/uv-requirements.txt']),
    run: installUv,
  },
  {
    name: 'python',
    title: 'Python packages (35 MB)',
    there: () => existsSync(pythonPath),
    // A virtual environment contains absolute paths, so a moved project folder needs a new one.
    stamp: () => hashFiles(['services/engine/uv.lock', 'services/engine/pyproject.toml'], root),
    run: () => must(uv(['sync', '--locked']), 'uv could not install the Python packages'),
  },
  {
    name: 'neo4j',
    title: `Neo4j Community ${pins.neo4j.version} (${megabytes(pins.neo4j.bytes)} MB)`,
    there: () => existsSync(join(local, 'neo4j', 'dist', 'lib')),
    stamp: () => pins.neo4j.sha256,
    run: installNeo4j,
  },
  {
    name: 'node',
    title: 'Node packages (80 MB)',
    there: () => existsSync(nxPath),
    stamp: () => hashFiles(['package-lock.json']),
    run: () => must(npm(['ci', '--loglevel=error']), 'npm could not install the Node packages'),
  },
  {
    name: 'page',
    title: 'the web page',
    there: () => existsSync(join(root, 'apps', 'web', 'dist', 'index.html')),
    stamp: pageSources,
    run: () => must(nx(['run', 'web:build', '--outputStyle=static']), 'the web page could not be built'),
  },
];

export async function setup() {
  checkPrerequisites();
  mkdirSync(dirname(stampFile), { recursive: true });
  for (const step of steps) {
    const stamp = await step.stamp();
    if (step.there() && stamps()[step.name] === stamp) {
      console.log(`ready    ${step.title}`);
      continue;
    }
    console.log(`install  ${step.title}`);
    const started = Date.now();
    await step.run();
    writeFileSync(stampFile, JSON.stringify({ ...stamps(), [step.name]: stamp }, null, 2) + '\n');
    console.log(`done     in ${Math.round((Date.now() - started) / 1000)} s`);
  }
}

/** What has to be installed, or installed again, before anything can run. */
export async function missing() {
  const found = [];
  for (const step of steps) {
    // Editing the page must not stop the program from starting, so an outdated page only gets a hint.
    const outdated = stamps()[step.name] !== (await step.stamp());
    if (!step.there() || (outdated && step.name !== 'page')) found.push(step.title);
    else if (outdated) console.log('The web page was built from older sources. `npm run build` brings it up to date.');
  }
  return found;
}

function stamps() {
  try {
    return JSON.parse(readFileSync(stampFile, 'utf8'));
  } catch {
    return {};
  }
}

// -- prerequisites -----------------------------------------------------------------------------------------------------

function checkPrerequisites() {
  if (process.platform !== 'win32') {
    throw new SetupError('Blast Radius has only been built and tested on Windows so far.');
  }
  if (compare(process.versions.node, pins.node) < 0) {
    throw new SetupError(`Node ${pins.node} or newer is needed, this is ${process.versions.node}. See https://nodejs.org.`);
  }
  if (spawnSync('git', ['--version']).status !== 0) {
    throw new SetupError('Git is needed. Get it from https://git-scm.com.');
  }
  systemPython();
}

/** The Python that is already on this computer. We never download one. */
function systemPython() {
  const wanted = `import sys; sys.exit(0 if "%d.%d" % sys.version_info[:2] == "${pins.python}" else 1)`;
  for (const command of [['py', `-${pins.python}`], ['python'], [`python${pins.python}`]]) {
    if (spawnSync(command[0], [...command.slice(1), '-I', '-c', wanted]).status === 0) return command;
  }
  throw new SetupError(`Python ${pins.python} is needed. Get it from https://www.python.org or the Microsoft Store.`);
}

function compare(a, b) {
  const [left, right] = [a, b].map((text) => text.split('.').map(Number));
  return left[0] - right[0] || left[1] - right[1] || left[2] - right[2];
}

// -- how things are installed ------------------------------------------------------------------------------------------

function installUv() {
  const [python, ...args] = systemPython();
  const target = join(local, 'tools', 'uv');
  rmSync(target, { recursive: true, force: true });
  const pip = ['-I', '-m', 'pip', 'install', '--isolated', '--disable-pip-version-check', '--no-cache-dir', '--no-deps'];
  const checked = ['--only-binary=:all:', '--require-hashes', '--target', target, '-r', join(root, 'tools', 'uv-requirements.txt')];
  must(spawnSync(python, [...args, ...pip, ...checked], { stdio: ['ignore', 'ignore', 'inherit'] }).status, 'pip could not install uv');
}

async function installNeo4j() {
  const zip = join(local, 'downloads', pins.neo4j.file);
  if (!existsSync(zip)) await download(pins.neo4j.url, zip);
  const found = await hashOf(zip);
  if (found !== pins.neo4j.sha256) {
    rmSync(zip);
    throw new SetupError(`${pins.neo4j.file} is damaged or not the original: its SHA-256 is ${found}. Run setup again.`);
  }
  const dist = join(local, 'neo4j', 'dist');
  const draft = join(local, 'neo4j', 'unpacking');
  for (const folder of [draft, dist]) rmSync(folder, { recursive: true, force: true });
  mkdirSync(draft, { recursive: true });
  // Part of Windows. The tar that comes with Git does not know zip files.
  const tar = join(process.env.SystemRoot ?? 'C:\\Windows', 'System32', 'tar.exe');
  must(spawnSync(tar, ['-xf', zip, '-C', draft], { stdio: 'inherit' }).status, 'the archive could not be unpacked');
  await renamePatiently(join(draft, `neo4j-community-${pins.neo4j.version}`), dist);
  rmSync(draft, { recursive: true, force: true });
}

async function download(url, target) {
  console.log(`         ${url}`);
  mkdirSync(dirname(target), { recursive: true });
  const reply = await fetch(url).catch((error) => {
    throw new SetupError(`The download failed (${error.cause?.code ?? error.message}). Is this computer online?`);
  });
  if (!reply.ok) throw new SetupError(`The download failed: the server answered with status ${reply.status}.`);
  await pipeline(Readable.fromWeb(reply.body), createWriteStream(`${target}.part`));
  renameSync(`${target}.part`, target);
}

/** A virus scanner may hold on to new files for a moment. */
async function renamePatiently(from, to) {
  for (let attempt = 1; ; attempt += 1) {
    try {
      return renameSync(from, to);
    } catch (error) {
      if (attempt === 20 || !['EPERM', 'EBUSY', 'EACCES'].includes(error.code)) throw error;
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
  }
}

function npm(args) {
  const beside = join(dirname(process.execPath), 'node_modules', 'npm', 'bin', 'npm-cli.js');
  const cli = process.env.npm_execpath ?? beside;
  return spawnSync(process.execPath, [cli, ...args], { cwd: root, stdio: 'inherit', env: nodeEnv() }).status;
}

function must(status, otherwise) {
  if (status !== 0) throw new SetupError(`Setup stopped: ${otherwise}. The reason is above. Run it again to continue.`);
}

// -- stamps ------------------------------------------------------------------------------------------------------------

function hashFiles(files, extra = '') {
  const hash = createHash('sha256').update(extra);
  for (const file of files) hash.update(file).update(existsSync(join(root, file)) ? readFileSync(join(root, file)) : '');
  return hash.digest('hex');
}

/** The page depends on its own sources, on the libraries and on the models of the API. */
async function pageSources() {
  const files = ['package-lock.json', 'nx.json', 'tsconfig.base.json'];
  for (const folder of ['apps/web', 'libs', 'services/engine/src/blast_radius/models', 'services/engine/src/blast_radius/api']) {
    if (!existsSync(join(root, folder))) continue;
    for (const entry of await readdir(join(root, folder), { recursive: true, withFileTypes: true })) {
      const path = join(entry.parentPath, entry.name).slice(root.length + 1).replaceAll('\\', '/');
      if (entry.isFile() && !/(^|\/)(dist|node_modules|generated|__pycache__)\//.test(path)) files.push(path);
    }
  }
  return hashFiles(files.sort());
}

async function hashOf(file) {
  const hash = createHash('sha256');
  await pipeline(createReadStream(file), hash);
  return hash.digest('hex');
}

function megabytes(bytes) {
  return Math.round(bytes / 1e6);
}

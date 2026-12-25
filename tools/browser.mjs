// Drives an installed Chrome or Edge without a window, for pictures and for the end-to-end test. No packages needed.
import { spawn } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, rmSync } from 'node:fs';
import { isAbsolute, join } from 'node:path';
import { root } from './uv.mjs';

const PLACES = [
  [process.env.ProgramFiles, 'Google/Chrome/Application/chrome.exe'],
  [process.env['ProgramFiles(x86)'], 'Google/Chrome/Application/chrome.exe'],
  [process.env.LOCALAPPDATA, 'Google/Chrome/Application/chrome.exe'],
  [process.env['ProgramFiles(x86)'], 'Microsoft/Edge/Application/msedge.exe'],
  [process.env.ProgramFiles, 'Microsoft/Edge/Application/msedge.exe'],
];

export class Browser {
  #waiting = new Map();
  #listeners = [];
  #next = 0;

  /** Starts a browser of our own, with an empty profile that is deleted at the end. */
  static async start() {
    const program = PLACES.filter(([base]) => base).map(([base, rest]) => join(base, rest)).find(existsSync);
    if (!program) throw new Error('Chrome or Edge is needed for this.');
    const run = join(root, '.local', 'run');
    mkdirSync(run, { recursive: true });
    const profile = mkdtempSync(join(run, 'browser-'));
    // Chrome ignores a profile folder that is not absolute and opens the person's own profile instead.
    if (!isAbsolute(profile)) throw new Error(`${profile} is not an absolute path.`);
    const browser = new Browser();
    browser.profile = profile;
    browser.process = spawn(
      program,
      ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`, '--no-first-run', '--no-default-browser-check', '--hide-scrollbars', '--force-color-profile=srgb', 'about:blank'],
      { stdio: ['ignore', 'ignore', 'pipe'] },
    );
    try {
      await browser.#connect(await browser.#address());
    } catch (error) {
      await browser.close();
      throw error;
    }
    return browser;
  }

  #address() {
    return new Promise((resolve, reject) => {
      let said = '';
      const giveUp = setTimeout(() => reject(new Error(`The browser did not start: ${said.trim().slice(-500)}`)), 20_000);
      this.process.stderr.on('data', (chunk) => {
        said += chunk;
        const found = /ws:\/\/127\.0\.0\.1\S+/.exec(said);
        if (!found) return;
        clearTimeout(giveUp);
        resolve(found[0]);
      });
    });
  }

  async #connect(address) {
    this.socket = new WebSocket(address);
    await new Promise((resolve, reject) => {
      this.socket.onopen = resolve;
      this.socket.onerror = () => reject(new Error('The browser does not answer.'));
    });
    this.socket.onmessage = ({ data }) => {
      const message = JSON.parse(data);
      if (!message.id) return this.#listeners.forEach((listener) => listener(message));
      const { resolve, reject } = this.#waiting.get(message.id);
      this.#waiting.delete(message.id);
      if (message.error) reject(new Error(message.error.message));
      else resolve(message.result);
    };
  }

  send(method, params = {}, sessionId = undefined) {
    return new Promise((resolve, reject) => {
      this.#next += 1;
      this.#waiting.set(this.#next, { resolve, reject });
      this.socket.send(JSON.stringify({ id: this.#next, method, params, sessionId }));
    });
  }

  /** A page that remembers its own errors and every address it has asked for. */
  async open(url, { width, height }) {
    const { targetId } = await this.send('Target.createTarget', { url: 'about:blank' });
    const { sessionId } = await this.send('Target.attachToTarget', { targetId, flatten: true });
    const call = (method, params) => this.send(method, params, sessionId);
    const page = { errors: [], hosts: new Set() };
    this.#listeners.push(({ method, params, sessionId: from }) => {
      if (from !== sessionId) return;
      if (method === 'Runtime.exceptionThrown') page.errors.push(params.exceptionDetails.exception?.description ?? params.exceptionDetails.text);
      if (method === 'Runtime.consoleAPICalled' && params.type === 'error') page.errors.push(params.args.map((arg) => arg.value ?? arg.description).join(' '));
      if (method === 'Log.entryAdded' && params.entry.source === 'security') page.errors.push(params.entry.text);
      if (method === 'Network.requestWillBeSent' && /^(https?|wss?):/.test(params.request.url)) page.hosts.add(new URL(params.request.url).hostname);
    });
    for (const domain of ['Page', 'Runtime', 'Log', 'Network']) await call(`${domain}.enable`);
    await call('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
    await call('Page.navigate', { url });
    page.picture = async () => Buffer.from((await call('Page.captureScreenshot', { format: 'png' })).data, 'base64');
    page.evaluate = async (expression) => (await call('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true })).result.value;
    return page;
  }

  async close() {
    if (this.socket?.readyState === WebSocket.OPEN) await this.send('Browser.close').catch(() => {});
    if (this.process.exitCode === null) {
      const ended = new Promise((resolve) => this.process.once('exit', resolve));
      const stubborn = setTimeout(() => this.process.kill(), 5_000);
      await ended;
      clearTimeout(stubborn);
    }
    rmSync(this.profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
  }
}

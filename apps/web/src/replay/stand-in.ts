import { Player } from './player';
import type { Recording } from './recording';

const LOOK_EVERY_MS = 50;

/** Loads the recording and puts it where the page expects the API. The rest of the page does not know about it. */
export async function playRecording(): Promise<void> {
  const reply = await fetch(`${import.meta.env.BASE_URL}recording.json`);
  if (!reply.ok) throw new Error(`The recording could not be loaded (${reply.status}).`);
  const player = new Player((await reply.json()) as Recording);

  // The page compares times of events with the clock, so the clock has to show the time of the recording.
  Date.now = () => player.now;
  globalThis.fetch = async (input, init) => {
    const request = new Request(input, init);
    const body: unknown = request.method === 'GET' ? undefined : await request.json();
    return player.answer(request.method, new URL(request.url), body);
  };
  globalThis.EventSource = streamOf(player);
}

/** As much of an `EventSource` as `followRun` uses. It loses its connection whenever the API was down. */
export function streamOf(player: Player): typeof EventSource {
  class RecordedStream {
    static readonly CLOSED = 2;
    readyState = 0;
    onopen?: () => void;
    onerror?: () => void;
    onmessage?: (message: { data: string }) => void;

    readonly #timer: ReturnType<typeof setInterval>;
    #sent = 0;

    constructor(url: string) {
      const runId = decodeURIComponent(url.split('/').at(-2) ?? '');
      this.#timer = setInterval(() => this.#look(runId), LOOK_EVERY_MS);
    }

    close() {
      clearInterval(this.#timer);
      this.readyState = 2;
    }

    #look(runId: string) {
      const isOpen = !player.isDown;
      if (isOpen !== (this.readyState === 1)) {
        this.readyState = isOpen ? 1 : 0;
        if (isOpen) this.onopen?.();
        else this.onerror?.();
      }
      if (!isOpen) return;
      for (const event of player.events(runId).slice(this.#sent)) {
        this.#sent += 1;
        this.onmessage?.({ data: JSON.stringify(event) });
      }
    }
  }
  return RecordedStream as unknown as typeof EventSource;
}

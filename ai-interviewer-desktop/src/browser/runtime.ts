import { ApiClient } from "./api";
import { Bus } from "./bus";
import { type Command, createCommands } from "./commands";
import {
  databaseEvents,
  databaseNotes,
  databaseSegments,
  deviceKey,
  openDatabase,
} from "./database";
import { openJournal } from "./journal";
import { Page } from "./page";
import { Recordings } from "./recordings";
import { ScreenShare } from "./screen-share";
import { Services } from "./services";
import { BrowserSession } from "./session";
import { browserName, systemName } from "./support";
import { ThirdEye } from "./third-eye";

/** The browser's side of the app, put together once before the first screen is drawn. */
export interface Browser {
  commands: Readonly<Record<string, Command>>;
  bus: Bus;
  page: Page;
  share: ScreenShare;
  recordings: Recordings;
}

let current: Browser | null = null;

export function browser(): Browser {
  if (!current) throw new Error("the browser's side hasn't been started");
  return current;
}

/** For tests that need only some of it. */
export function useBrowser(made: Browser): void {
  current = made;
}

export function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal?.aborted) {
      resolve();
      return;
    }
    const timer = setTimeout(finish, ms);
    function finish() {
      clearTimeout(timer);
      signal?.removeEventListener("abort", finish);
      resolve();
    }
    signal?.addEventListener("abort", finish, { once: true });
  });
}

export async function startBrowser(): Promise<Browser> {
  // Asks that the browser doesn't clear a waiting recording when the disk runs low.
  void navigator.storage?.persist?.().catch(() => false);
  const database = await openDatabase();
  const { origin } = window.location;
  const reach: typeof fetch = (input, init) => window.fetch(input, init);
  const about = { name: browserName(navigator.userAgent), os: systemName(navigator.userAgent) };
  const api = new ApiClient({
    origin,
    key: await deviceKey(database),
    fetch: reach,
    now: Date.now,
    cookies: () => document.cookie,
  });
  const session = new BrowserSession(api, about, origin);
  const notes = databaseNotes(database);
  const journal = await openJournal(notes);
  journal.note(`page: started, ${about.name} on ${about.os}`);
  const bus = new Bus();
  const page = new Page();
  const share = new ScreenShare();
  const thirdEye = new ThirdEye(session, notes);
  const recordings = new Recordings({
    session,
    store: await databaseSegments(database),
    notes,
    blob: { fetch: reach, now: Date.now, sleep },
    bus,
    share,
  });
  const services = new Services(
    {
      session,
      events: databaseEvents(database),
      bus,
      share,
      thirdEye,
      fetch: reach,
      now: Date.now,
      sleep,
      appVersion: about.name,
      // The browser's own picker takes the focus while the candidate chooses the screen.
      presence: () => (share.asking.get()?.busy ? "here" : page.presence()),
      secondScreen: page.secondScreen,
    },
    recordings,
    share,
    page,
    bus,
  );
  // The press on "Choose screen" is for the browser's picker; full screen comes after it.
  page.pressTaken = () => share.asking.get() !== null;
  share.asking.subscribe(page.fill);
  const sending = () => ["sending", "checking"].includes(recordings.progress.get().phase);
  page.busy = sending;
  page.settled = () =>
    new Promise((resolve) => {
      if (!sending()) {
        resolve();
        return;
      }
      const stop = recordings.progress.subscribe(() => {
        if (sending()) return;
        stop();
        resolve();
      });
    });
  current = {
    commands: createCommands({
      about,
      session,
      recordings,
      services,
      share,
      thirdEye,
      page,
      journal,
    }),
    bus,
    page,
    share,
    recordings,
  };
  return current;
}

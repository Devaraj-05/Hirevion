import { Watched } from "./bus";

/**
 * Sharing the whole screen, which a browser does only when the candidate presses a button and
 * chooses it themselves. The page asks in a panel of its own (`ui/share-panel.tsx`): at the
 * computer check, after a reload, and whenever the sharing stops.
 *
 * A window or a tab isn't taken. Firefox doesn't say what was chosen, so its share is taken and
 * kept as "not checked in a browser", never as the whole screen.
 */

export type Surface = "monitor" | "unknown";
/** Why the last try didn't count. */
export type ShareProblem = "part" | "refused" | "failed" | null;

export interface Asking {
  /** The sharing had begun and has stopped, or the page was reloaded. */
  again: boolean;
  /** The interview can't go on without it, so there is no "not now". */
  needed: boolean;
  problem: ShareProblem;
  busy: boolean;
}

export interface Shared {
  stream: MediaStream;
  track: MediaStreamTrack;
  surface: Surface;
}

export type AskForScreen = () => Promise<MediaStream>;

/** 1080p and eight pictures a second: enough to read a screen by, and kind to the connection. */
const OPTIONS = {
  video: {
    displaySurface: "monitor",
    width: { max: 1920 },
    height: { max: 1080 },
    frameRate: { max: 8 },
  },
  audio: false,
  // Chrome and Edge: offer whole screens first, never this very tab, and no switching afterwards.
  monitorTypeSurfaces: "include",
  selfBrowserSurface: "exclude",
  surfaceSwitching: "exclude",
};

export const askTheBrowser: AskForScreen = () =>
  navigator.mediaDevices.getDisplayMedia(OPTIONS as DisplayMediaStreamOptions);

export function surfaceOf(track: MediaStreamTrack): Surface | "part" {
  const { displaySurface } = track.getSettings();
  if (displaySurface === undefined) return "unknown";
  return displaySurface === "monitor" ? "monitor" : "part";
}

export class ScreenShare {
  /** What the panel shows; null while nothing is asked. */
  readonly asking = new Watched<Asking | null>(null);
  private shared: Shared | null = null;
  private waiting: ((shared: Shared | null) => void)[] = [];
  /** The candidate, or the system, ended the sharing. */
  onStopped: () => void = () => undefined;

  constructor(private readonly ask: AskForScreen = askTheBrowser) {}

  get current(): Shared | null {
    return this.shared?.track.readyState === "live" ? this.shared : null;
  }

  /** The screen, asking for it when it isn't shared; null when the candidate said "not now". */
  want(how: { again?: boolean; needed?: boolean } = {}): Promise<Shared | null> {
    const current = this.current;
    if (current) return Promise.resolve(current);
    const before = this.asking.get();
    this.asking.set({
      again: how.again ?? before?.again ?? false,
      needed: (how.needed ?? false) || (before?.needed ?? false),
      problem: before?.problem ?? null,
      busy: before?.busy ?? false,
    });
    return new Promise((resolve) => this.waiting.push(resolve));
  }

  /** The button in the panel: only a press lets a browser show its picker. */
  async choose(): Promise<void> {
    const asking = this.asking.get();
    if (!asking || asking.busy) return;
    this.asking.set({ ...asking, busy: true, problem: null });
    let stream: MediaStream;
    try {
      stream = await this.ask();
    } catch (error) {
      const refused = error instanceof DOMException && error.name === "NotAllowedError";
      this.asking.set({ ...asking, busy: false, problem: refused ? "refused" : "failed" });
      return;
    }
    const track = stream.getVideoTracks()[0];
    const surface = track ? surfaceOf(track) : "part";
    if (!track || surface === "part") {
      for (const one of stream.getTracks()) one.stop();
      this.asking.set({ ...asking, busy: false, problem: "part" });
      return;
    }
    // Text stays sharp when the connection is slow; the picture may come less often.
    track.contentHint = "detail";
    this.shared = { stream, track, surface };
    track.addEventListener("ended", () => {
      if (this.shared?.track !== track) return; // We let go of it ourselves.
      this.shared = null;
      this.onStopped();
    });
    this.settle(this.shared);
  }

  notNow(): void {
    if (this.asking.get()?.needed) return;
    this.settle(null);
  }

  /** The interview is over, or the check was left. */
  release(): void {
    const shared = this.shared;
    this.shared = null;
    for (const track of shared?.stream.getTracks() ?? []) track.stop();
    this.settle(null);
  }

  private settle(shared: Shared | null): void {
    this.asking.set(null);
    const waiting = this.waiting;
    this.waiting = [];
    for (const resolve of waiting) resolve(shared);
  }
}

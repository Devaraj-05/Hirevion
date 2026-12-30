import type { Presence } from "./focus-watch";

/**
 * The page itself: full screen, keeping the computer awake, leaving. A browser gives the first
 * two only for a press, or takes them back by itself, so each is asked for again when it can be.
 */
const FULLSCREEN_MS = 3_000;

export class Page {
  private wantsFullscreen = false;
  /** Settled once the last change to full screen is done, or was refused. */
  private filling: Promise<void> = Promise.resolve();
  private awake: WakeLockSentinel | null = null;
  private wantsAwake = false;
  private live = false;
  /** Whether closing the page now would lose or delay something. */
  busy: () => boolean = () => false;
  /** What to do before the page may be left; resolves when it may. */
  settled: () => Promise<void> = async () => undefined;
  /** Whether the page needs the next press for something else: one press lets it do one thing. */
  pressTaken: () => boolean = () => false;

  constructor() {
    document.addEventListener("pointerup", this.fill);
    document.addEventListener("keyup", this.fill);
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible" && this.wantsAwake) void this.lockAwake();
    });
    window.addEventListener("beforeunload", (event) => {
      // The browser asks in its own words; a page can't choose them.
      if (this.live || this.busy()) event.preventDefault();
    });
  }

  presence = (): Presence => {
    if (document.visibilityState === "hidden") return "hidden";
    return document.hasFocus() ? "here" : "away";
  };

  secondScreen = (): boolean | null =>
    (screen as Screen & { isExtended?: boolean }).isExtended ?? null;

  /** Closing or reloading the page asks first while the interview is on. */
  setLive(live: boolean): void {
    this.live = live;
  }

  async setFullscreen(on: boolean): Promise<void> {
    this.wantsFullscreen = on;
    if (on) await this.enter();
    else if (document.fullscreenElement) await document.exitFullscreen().catch(() => undefined);
  }

  /** Full screen again, when it was wanted and is gone. */
  fill = (): void => {
    if (this.wantsFullscreen && !document.fullscreenElement && !this.pressTaken()) {
      void this.enter();
    }
  };

  /** Not given without a press: the next one gets it. */
  private async enter(): Promise<void> {
    const filled = document.documentElement
      .requestFullscreen?.({ navigationUI: "hide" })
      .catch(() => undefined);
    const late = new Promise<void>((resolve) => setTimeout(resolve, FULLSCREEN_MS));
    this.filling = Promise.race([filled, late]);
    await this.filling;
  }

  /** Before the browser is asked for the camera, the microphone or the screen: Firefox takes back
   * every such question that is open when a page fills the screen. */
  still(): Promise<void> {
    return this.filling;
  }

  async keepAwake(on: boolean): Promise<void> {
    this.wantsAwake = on;
    if (on) {
      await this.lockAwake();
    } else {
      await this.awake?.release().catch(() => undefined);
      this.awake = null;
    }
  }

  private async lockAwake(): Promise<void> {
    if (this.awake && !this.awake.released) return;
    // Refused on a low battery, and missing in some browsers: the interview goes on without.
    this.awake = (await navigator.wakeLock?.request("screen").catch(() => null)) ?? null;
  }

  /** Back to the candidate's own pages, once the recording is safe. */
  async leave(): Promise<void> {
    await this.settled();
    this.live = false;
    window.location.assign("/");
  }
}

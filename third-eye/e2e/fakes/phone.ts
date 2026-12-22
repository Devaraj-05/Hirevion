import type { Page } from "@playwright/test";

/**
 * The phone around the page: its cameras, the permission question, the screen lock and the wake
 * lock. No engine can be told to receive a phone call, and Playwright's WebKit on Windows has no
 * camera API at all (no `mediaDevices`, no canvas capture, no WebRTC), so an init script supplies
 * `getUserMedia`, the camera permission and the wake lock in every engine alike. The camera is a
 * drawn canvas or, in WebKit, a stand-in track without a picture.
 */

export interface PhoneOptions {
  /** What happens to the permission question: allowed, refused, or closed without an answer. */
  permission?: "allow" | "deny" | "dismiss";
  /** The phone answers with the front camera whatever is asked (some Android phones do), until
   * the page asks for exactly one. */
  wrongLens?: boolean;
  /** The phone may keep its screen on for the page. */
  keepsAwake?: boolean;
}

/** What `window.phone` offers the tests. */
export interface PhoneControls {
  permission: "allow" | "deny" | "dismiss";
  wrongLens: boolean;
  /** Another app or a call holds the camera. */
  busy: boolean;
  /** Which cameras film now, by facing; more than one would be a leak. */
  filming(): string[];
  /** Every facing the page asked for, in order. */
  asked: string[];
  awake: boolean;
  /** A call begins: the running camera ends (`ended`), or only goes dark (`muted`, as iOS). */
  call(how: "ended" | "muted"): void;
  hangUp(): void;
}

function install(options: Required<PhoneOptions>): void {
  type Lens = "environment" | "user";
  // Each running camera, with the bell its events ring on: the page hears `ended`, `mute` and
  // `unmute` from there, because Firefox doesn't pass a script's own events on a captured track.
  const live = new Map<MediaStreamTrack, { lens: Lens; bell: EventTarget }>();
  let muted = false;

  /** A camera's track: a drawn picture where the engine can capture one. */
  function film(lens: Lens): { stream: MediaStream; track: MediaStreamTrack } {
    const canvas = document.createElement("canvas");
    canvas.width = 1280;
    canvas.height = 720;
    const pen = canvas.getContext("2d");
    const draw = () => {
      if (!pen) return;
      pen.fillStyle = lens === "environment" ? "#24476b" : "#6b3f24";
      pen.fillRect(0, 0, 1280, 720);
      pen.fillStyle = "#fff";
      pen.fillRect((performance.now() / 8) % 1280, 340, 60, 40);
    };
    draw();
    let track: MediaStreamTrack;
    let stream: MediaStream;
    const painting = window.setInterval(draw, 66);
    if (typeof canvas.captureStream === "function") {
      stream = canvas.captureStream(15);
      track = stream.getVideoTracks()[0] as MediaStreamTrack;
    } else {
      const standIn = Object.assign(new EventTarget(), {
        kind: "video",
        readyState: "live",
        muted: false,
        stop() {
          this.readyState = "ended";
        },
      });
      track = standIn as unknown as MediaStreamTrack;
      stream = {
        getVideoTracks: () => [track],
        getTracks: () => [track],
      } as unknown as MediaStream;
    }
    const bell = new EventTarget();
    track.addEventListener = bell.addEventListener.bind(bell);
    track.removeEventListener = bell.removeEventListener.bind(bell);
    const stop = track.stop.bind(track);
    const over = () => {
      window.clearInterval(painting);
      live.delete(track);
    };
    track.stop = () => {
      over();
      stop();
    };
    track.getSettings = () => ({ facingMode: lens, width: 1280, height: 720, frameRate: 15 });
    Object.defineProperty(track, "muted", { get: () => muted });
    live.set(track, { lens, bell });
    return { stream, track };
  }

  const refuse = (name: string) => Promise.reject(new DOMException("The camera said no", name));
  const facingOf = (video: MediaTrackConstraints): { lens: Lens; exact: boolean } => {
    const asked = video.facingMode;
    if (typeof asked === "string") return { lens: asked as Lens, exact: true };
    const wish = asked as ConstrainDOMStringParameters | undefined;
    return { lens: (wish?.exact ?? wish?.ideal ?? "environment") as Lens, exact: !!wish?.exact };
  };

  const phone: PhoneControls = {
    permission: options.permission,
    wrongLens: options.wrongLens,
    busy: false,
    asked: [],
    awake: false,
    filming: () => [...live.values()].map(({ lens }) => lens),
    call(how) {
      phone.busy = true;
      if (how === "muted") {
        muted = true;
        for (const { bell } of live.values()) bell.dispatchEvent(new Event("mute"));
        return;
      }
      for (const [track, { bell }] of [...live]) {
        track.stop();
        bell.dispatchEvent(new Event("ended"));
      }
    },
    hangUp() {
      phone.busy = false;
      if (!muted) return;
      muted = false;
      for (const { bell } of live.values()) bell.dispatchEvent(new Event("unmute"));
    },
  };
  Object.assign(window, { phone });

  const devices = {
    getUserMedia: async (constraints: MediaStreamConstraints) => {
      const { lens, exact } = facingOf((constraints.video ?? {}) as MediaTrackConstraints);
      phone.asked.push(lens);
      if (phone.permission === "deny") return refuse("NotAllowedError");
      if (phone.permission === "dismiss") {
        phone.permission = "allow"; // the next question is answered
        return refuse("NotAllowedError");
      }
      if (phone.busy) return refuse("NotReadableError");
      return film(phone.wrongLens && !exact ? "user" : lens).stream;
    },
  };
  Object.defineProperty(navigator, "mediaDevices", { value: devices, configurable: true });
  Object.defineProperty(navigator, "permissions", {
    configurable: true,
    value: {
      query: async () => ({ state: phone.permission === "deny" ? "denied" : "prompt" }),
    },
  });

  // The browser lets a wake lock go when the page is hidden, as the real ones do.
  Object.defineProperty(navigator, "wakeLock", {
    configurable: true,
    value: {
      request: async () => {
        if (!options.keepsAwake) throw new DOMException("Low battery", "NotAllowedError");
        const held: EventTarget & { released: boolean; release(): Promise<void> } = Object.assign(
          new EventTarget(),
          {
            released: false,
            async release(this: { released: boolean }) {
              if (this.released) return;
              this.released = true;
              phone.awake = false;
              held.dispatchEvent(new Event("release"));
            },
          },
        );
        phone.awake = true;
        document.addEventListener("visibilitychange", () => {
          if (document.visibilityState === "hidden") void held.release();
        });
        return held;
      },
    },
  });
}

declare global {
  interface Window {
    phone: PhoneControls;
    room?: { drop(): void };
  }
}

export async function givePhone(page: Page, options: PhoneOptions = {}): Promise<void> {
  const all: Required<PhoneOptions> = {
    permission: "allow",
    wrongLens: false,
    keepsAwake: true,
    ...options,
  };
  await page.addInitScript(install, all);
}

/** Locks or unlocks the phone, as the page sees it. */
export async function screen(page: Page, state: "locked" | "unlocked"): Promise<void> {
  await page.evaluate(
    (value) => {
      Object.defineProperty(document, "visibilityState", { value, configurable: true });
      document.dispatchEvent(new Event("visibilitychange"));
    },
    state === "locked" ? "hidden" : "visible",
  );
}

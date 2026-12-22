import { kbps, summarizeConnection, type VideoSample, videoSample } from "@hirevion/rtc-stats";
import {
  BatteryCharging,
  Camera,
  Lightbulb,
  MonitorSmartphone,
  RotateCw,
  ScanEye,
  SwitchCamera,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  brandOf,
  type JoinResponse,
  PairingError,
  redeem,
  rejoin,
  roomUrl,
  stillValid,
} from "./api";
import { type Facing, needsTurning, nextFacing } from "./camera";
import { cameraHelp, cameraPermission, detectBrowser, type PermissionState } from "./guidance";
import { type MessageKey, t } from "./i18n";
import { browserDeps, type LiveCamera } from "./livekit";
import { type LockResult, lockLandscape, turnAdvice } from "./orientation";
import { EyeSession, type EyeState, retryDelay } from "./session";
import {
  forgetFilming,
  readToken,
  recallDevice,
  rememberDevice,
  rememberFilming,
  wantsAutoStart,
  wasFilming,
} from "./token";

/** Before the camera: pairing, then placing the phone. From `Start camera` on, the session's
 * own state decides what the page shows (`viewOf`). */
type Phase = "pairing" | "ready" | "camera" | "error";
type View = Phase | "streaming" | "denied" | "over" | "ended";

function viewOf(phase: Phase, state: EyeState): View {
  if (phase !== "camera") return phase;
  switch (state) {
    case "live":
    case "paused":
    case "reconnecting":
    case "interrupted":
      return "streaming";
    case "blocked":
      return "denied";
    case "over":
      return "over";
    case "ended":
      return "ended";
    default:
      return "camera";
  }
}

const STATS_INTERVAL_MS = 2_000;
const STATE_TEXT: Record<EyeState, MessageKey> = {
  idle: "state.idle",
  starting: "state.starting",
  live: "state.live",
  paused: "state.paused",
  reconnecting: "state.reconnecting",
  interrupted: "state.interrupted",
  blocked: "state.blocked",
  failed: "state.failed",
  over: "state.over",
  ended: "state.ended",
};

// Read once, before the fragment is removed from the address bar (and the history).
const hash = window.location.hash;
const pairingToken = readToken(hash);
// A test's `auto=1`, or a reload while the camera was on: no second tap for the same camera.
const autoStart = wantsAutoStart(hash) || (!pairingToken && wasFilming(storage()));
const pageOpened = performance.now();
if (hash) {
  window.history.replaceState(null, "", window.location.pathname + window.location.search);
}

function storage(): Storage | undefined {
  try {
    return window.sessionStorage;
  } catch {
    return undefined;
  }
}

/** Waits `ms`, or less when the network comes back. */
function waitOrOnline(ms: number): Promise<void> {
  return new Promise((resolve) => {
    const done = () => {
      window.clearTimeout(timer);
      window.removeEventListener("online", done);
      resolve();
    };
    const timer = window.setTimeout(done, ms);
    window.addEventListener("online", done);
  });
}

/** Spends the QR code's token, or (after a reload) uses the device secret it was given. */
function pair(): Promise<JoinResponse> {
  if (pairingToken) return redeem(pairingToken, navigator.userAgent);
  const device = recallDevice(storage());
  return device
    ? rejoin(device)
    : Promise.reject(new PairingError("no-token", t("pairing.noToken"), true));
}

const credentialsOf = (answer: JoinResponse) => ({
  url: roomUrl(answer.livekit_url, window.location.host),
  token: answer.participant_token,
});

export function App() {
  const browser = detectBrowser(navigator.userAgent);
  const preview = useRef<HTMLVideoElement>(null);
  const session = useRef<EyeSession | null>(null);
  const camera = useRef<LiveCamera | null>(null);
  // The camera the candidate chose; a ref too, because the session reopens cameras by itself.
  const wanted = useRef<Facing>("environment");
  const started = useRef(false);
  const [phase, setPhase] = useState<Phase>("pairing");
  const [joined, setJoined] = useState<JoinResponse | null>(null);
  const [state, setState] = useState<EyeState>("idle");
  const [error, setError] = useState<string | null>(null);
  /** The page is still trying by itself while it shows `error`. */
  const [retrying, setRetrying] = useState(false);
  const [permission, setPermission] = useState<PermissionState>("denied");
  const [pairedIn, setPairedIn] = useState<number | null>(null);
  const [video, setVideo] = useState<string | null>(null);
  const [facing, setFacing] = useState<Facing>("environment");
  const [switching, setSwitching] = useState(false);
  const [screenHeld, setScreenHeld] = useState(true);
  // The picture's shape follows how the phone stands; an upright phone films a tall picture.
  const [upright, setUpright] = useState(false);
  // Whether the page could lock itself to landscape (it can only after a tap).
  const [lock, setLock] = useState<LockResult | null>(null);
  const view = viewOf(phase, state);

  // Spend the token at once: it lives two minutes. A reload rejoins with the device secret.
  // A network that is away is waited for; only an answer that can't change ends it.
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    void (async () => {
      for (let attempt = 0; ; attempt += 1) {
        try {
          const answer = await pair();
          rememberDevice(storage(), answer.device_token);
          setJoined(answer);
          setError(null);
          setPhase("ready");
          return;
        } catch (caught) {
          const final = caught instanceof PairingError && caught.final;
          if (final) forgetFilming(storage());
          setError(caught instanceof PairingError ? caught.message : t("problem.unavailable"));
          setRetrying(!final);
          setPhase("error");
          if (final) return;
        }
        await waitOrOnline(retryDelay(attempt));
      }
    })();
  }, []);

  const changed = useCallback((next: EyeState) => {
    setState(next);
    if (next === "live") {
      rememberFilming(storage());
      setPairedIn((before) => before ?? (performance.now() - pageOpened) / 1000);
    } else if (next === "over" || next === "ended") {
      forgetFilming(storage());
    } else if (next === "blocked") {
      void cameraPermission().then(setPermission);
    }
  }, []);

  const start = useCallback(async () => {
    if (!joined) return;
    setPhase("camera");
    setState("starting");
    setError(null);
    // Before the camera opens, so it films landscape from the start, even with rotation locked.
    // Only on a tap: the browser refuses full screen otherwise.
    if (!autoStart) setLock(await lockLandscape());
    const deps = browserDeps({
      rejoin: async () => {
        const device = recallDevice(storage());
        if (!device) {
          throw new PairingError("no-device", t("pairing.noDevice"), true);
        }
        return credentialsOf(await rejoin(device));
      },
      facing: () => wanted.current,
      onCamera: (opened) => {
        camera.current = opened;
        setFacing(opened.facing);
        setUpright(false); // a new stream reports its own shape
        if (preview.current) opened.track.attach(preview.current);
      },
      onScreen: setScreenHeld,
    });
    // Only the current session speaks for the page; the one before (a camera that wouldn't
    // start) ends quietly.
    const before = session.current;
    session.current = null;
    await before?.stop();
    // The redeem's token lives 10 minutes; a candidate who took longer to place the phone
    // gets a fresh one with the device secret.
    const first = stillValid(joined.expires_at) ? credentialsOf(joined) : null;
    const next: EyeSession = new EyeSession(deps, first, (state) => {
      if (session.current === next) changed(state);
    });
    session.current = next;
    try {
      await next.start();
    } catch (caught) {
      const missing = caught instanceof Error && caught.name === "NotFoundError";
      setError(t(missing ? "camera.missing" : "camera.failed"));
      setRetrying(false);
      setPhase("error");
    }
  }, [joined, changed]);

  useEffect(() => {
    if (phase === "ready" && autoStart) void start();
  }, [phase, start]);

  // A locked phone or another app: unpublish now (the server notices within seconds). The
  // network coming back ends a wait; a new QR code opened in this tab starts afresh.
  useEffect(() => {
    const seen = () => {
      const current = session.current;
      if (!current) return;
      void (document.visibilityState === "hidden" ? current.hidden() : current.visible());
    };
    const leaving = () => void session.current?.hidden();
    // Back from the browser's page cache: `visibilitychange` may have come before the freeze.
    const back = (event: PageTransitionEvent) => {
      if (event.persisted) void session.current?.visible();
    };
    const online = () => void session.current?.online();
    const newCode = () => {
      if (readToken(window.location.hash)) window.location.reload();
    };
    document.addEventListener("visibilitychange", seen);
    window.addEventListener("pagehide", leaving);
    window.addEventListener("pageshow", back);
    window.addEventListener("online", online);
    window.addEventListener("hashchange", newCode);
    return () => {
      document.removeEventListener("visibilitychange", seen);
      window.removeEventListener("pagehide", leaving);
      window.removeEventListener("pageshow", back);
      window.removeEventListener("online", online);
      window.removeEventListener("hashchange", newCode);
    };
  }, []);

  useEffect(() => {
    if (view !== "streaming") return;
    let previous: VideoSample | null = null;
    const timer = window.setInterval(async () => {
      const report = await camera.current?.track.getRTCStatsReport();
      if (!report) return;
      const pair = summarizeConnection(report);
      const sample = videoSample(report);
      const rate = previous && sample ? kbps(previous, sample) : null;
      previous = sample;
      setVideo(
        sample
          ? `${sample.width ?? "?"}×${sample.height ?? "?"}, ${sample.fps ?? "?"} fps, ${rate ?? "?"} kbps${pair ? `, ${pair.protocol.toUpperCase()}` : ""}`
          : null,
      );
    }, STATS_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [view]);

  // Rear or front camera (owner, 2026-11-15): the published track stays, only its camera changes.
  // A camera that won't start is given up for the one before, which the session opens again.
  async function film(next: Facing) {
    const current = camera.current;
    if (!current || switching) return;
    setSwitching(true);
    setError(null);
    try {
      await current.film(next);
      wanted.current = next;
      setFacing(current.facing);
    } catch {
      if (next !== wanted.current) setError(t("camera.switchFailed"));
      session.current?.cameraLost();
    } finally {
      setSwitching(false);
    }
  }

  // Locks the page to landscape, then restarts the camera so it films the new orientation.
  async function turnToLandscape() {
    const result = await lockLandscape();
    setLock(result);
    if (result === "locked") await film(wanted.current);
  }

  const advice = turnAdvice(lock);
  const placing = (view === "ready" || view === "camera" || view === "denied") && joined;
  const look = joined ? brandOf(joined) : { logo: null, accent: null };
  return (
    <main className="eye">
      <header className="brand">
        <span className="mark">
          <ScanEye size={18} aria-hidden />
          {t("brand.product")}
        </span>
        <span>{t("brand.page")}</span>
      </header>

      {view === "pairing" && (
        <div className="waiting" role="status">
          <span className="spinner" aria-hidden />
          {t("pairing.connecting")}
        </div>
      )}

      {view === "error" && (
        <section className="message danger" role="alert">
          <strong>{t(joined ? "camera.title" : "error.title")}</strong>
          <span>{error}</span>
          {joined && (
            <button type="button" className="button" onClick={() => void start()}>
              {t("action.retry")}
            </button>
          )}
          {!joined && retrying && <span>{t("pairing.retrying")}</span>}
        </section>
      )}

      {(view === "over" || view === "ended") && (
        <section className="message" role="alert">
          <strong>{t(`${view}.title`)}</strong>
          <span>{t(`${view}.text`)}</span>
        </section>
      )}

      {placing && (
        <>
          <div
            className="hero"
            style={look.accent ? { borderTop: `3px solid ${look.accent}` } : undefined}
          >
            {look.logo ? <img className="brand-logo" src={look.logo} alt="" /> : null}
            <h1>{t("placing.title")}</h1>
            <p className="context">
              {joined.interview.company} · {joined.interview.job_title}
            </p>
          </div>
          <section className="card" aria-labelledby="placement">
            <h2 id="placement">{t("placing.where")}</h2>
            <figure className="placement" aria-hidden="true">
              <div className="view" />
              <div className="desk" />
              <div className="laptop">{t("placing.laptop")}</div>
              <div className="you">{t("placing.you")}</div>
              <div className="phone">{t("placing.phone")}</div>
              <figcaption>{t("placing.above")}</figcaption>
            </figure>
            <ol className="steps">
              <li>
                <span className="icon">
                  <MonitorSmartphone size={18} aria-hidden />
                </span>
                <span>{t("placing.side", { distance: joined.placement.distance_m })}</span>
              </li>
              <li>
                <span className="icon">
                  <RotateCw size={18} aria-hidden />
                </span>
                <span>{t("placing.landscape")}</span>
              </li>
              <li>
                <span className="icon">
                  <ScanEye size={18} aria-hidden />
                </span>
                <span>{t("placing.view")}</span>
              </li>
              <li>
                <span className="icon">
                  <Lightbulb size={18} aria-hidden />
                </span>
                <span>{t("placing.light")}</span>
              </li>
              <li>
                <span className="icon">
                  <BatteryCharging size={18} aria-hidden />
                </span>
                <span>{t("placing.power")}</span>
              </li>
            </ol>
          </section>
        </>
      )}

      {view === "denied" && (
        <section className="message danger" role="alert" aria-labelledby="denied">
          <strong id="denied">
            {t(permission === "prompt" ? "denied.dismissed" : "denied.title")}
          </strong>
          {permission === "prompt" ? (
            <span>{t("help.dismissed")}</span>
          ) : (
            cameraHelp(browser, "denied").map((line) => <span key={line}>{line}</span>)
          )}
          <button type="button" className="button" onClick={() => void session.current?.retry()}>
            {t("action.retry")}
          </button>
        </section>
      )}

      {view === "ready" &&
        cameraHelp(browser, "prompt").map((line) => (
          <p key={line} className="note">
            {line}
          </p>
        ))}
      {/* Only the button stays under the thumb; the advice above scrolls with the page. */}
      {(view === "ready" || view === "camera") && (
        <div className="action">
          <button
            type="button"
            className="button"
            disabled={view === "camera"}
            onClick={() => void start()}
          >
            <Camera size={18} aria-hidden />
            {view === "camera" ? t("camera.starting") : t("camera.start")}
          </button>
        </div>
      )}

      {view === "streaming" && (
        <div className="hero">
          <h1>{state === "live" ? t("streaming.live") : t("streaming.title")}</h1>
          <p>{t("streaming.leave")}</p>
        </div>
      )}

      {view === "streaming" && upright && (
        <section className="message warning">
          <strong role="alert">{t("turn.warning")}</strong>
          {advice.button && (
            <button type="button" className="button" onClick={() => void turnToLandscape()}>
              <RotateCw size={18} aria-hidden />
              {t("turn.button")}
            </button>
          )}
          {advice.rotationHint && <span>{t("turn.rotationLock")}</span>}
        </section>
      )}

      <div className="preview" hidden={view !== "streaming"}>
        <video
          ref={preview}
          autoPlay
          muted
          playsInline
          hidden={view !== "streaming"}
          // The first size may come with the metadata and no `resize` (some WebKit versions).
          onLoadedMetadata={(event) =>
            setUpright(
              needsTurning(event.currentTarget.videoWidth, event.currentTarget.videoHeight),
            )
          }
          onResize={(event) =>
            setUpright(
              needsTurning(event.currentTarget.videoWidth, event.currentTarget.videoHeight),
            )
          }
        />
      </div>

      {view === "streaming" && (
        <section className="card">
          <p className="status" role="status" data-state={state}>
            {t(STATE_TEXT[state])}
          </p>
          <button
            type="button"
            className="button secondary"
            disabled={switching || state !== "live"}
            onClick={() => void film(nextFacing(facing))}
          >
            <SwitchCamera size={18} aria-hidden />
            {facing === "environment" ? t("camera.front") : t("camera.back")}
          </button>
          {error && (
            <p className="message danger" role="alert">
              {error}
            </p>
          )}
          {!screenHeld && <p className="note">{t("streaming.screen")}</p>}
          <details>
            <summary>{t("details.title")}</summary>
            <dl>
              {pairedIn !== null && (
                <>
                  <dt>{t("details.paired")}</dt>
                  <dd data-testid="paired-in">
                    {t("details.seconds", { value: pairedIn.toFixed(1) })}
                  </dd>
                </>
              )}
              {video && (
                <>
                  <dt>{t("details.video")}</dt>
                  <dd>{video}</dd>
                </>
              )}
            </dl>
          </details>
        </section>
      )}
    </main>
  );
}

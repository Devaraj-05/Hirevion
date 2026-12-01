import { kbps, summarizeConnection, type VideoSample, videoSample } from "@hirevion/rtc-stats";
import type { LocalVideoTrack } from "livekit-client";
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
import { captureOptions, type Facing, needsTurning, nextFacing } from "./camera";
import { cameraHelp, detectBrowser } from "./guidance";
import { type MessageKey, t } from "./i18n";
import { browserDeps } from "./livekit";
import { type LockResult, lockLandscape, turnAdvice } from "./orientation";
import { EyeSession, type EyeState } from "./session";
import { readToken, recallDevice, rememberDevice, wantsAutoStart } from "./token";

type Phase = "pairing" | "ready" | "camera" | "streaming" | "denied" | "error";

const STATS_INTERVAL_MS = 2_000;
const STATE_TEXT: Record<EyeState, MessageKey> = {
  idle: "state.idle",
  starting: "state.starting",
  live: "state.live",
  paused: "state.paused",
  reconnecting: "state.reconnecting",
  failed: "state.failed",
  ended: "state.ended",
};

// Read once, before the fragment is removed from the address bar (and the history).
const hash = window.location.hash;
const pairingToken = readToken(hash);
const autoStart = wantsAutoStart(hash);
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

export function App() {
  const browser = detectBrowser(navigator.userAgent);
  const preview = useRef<HTMLVideoElement>(null);
  const session = useRef<EyeSession | null>(null);
  const camera = useRef<LocalVideoTrack | null>(null);
  const started = useRef(false);
  const [phase, setPhase] = useState<Phase>("pairing");
  const [joined, setJoined] = useState<JoinResponse | null>(null);
  const [state, setState] = useState<EyeState>("idle");
  const [error, setError] = useState<string | null>(null);
  const [pairedIn, setPairedIn] = useState<number | null>(null);
  const [video, setVideo] = useState<string | null>(null);
  const [facing, setFacing] = useState<Facing>("environment");
  const [switching, setSwitching] = useState(false);
  // The picture's shape follows how the phone stands; an upright phone films a tall picture.
  const [upright, setUpright] = useState(false);
  // Whether the page could lock itself to landscape (it can only after a tap).
  const [lock, setLock] = useState<LockResult | null>(null);

  // Spend the token at once: it lives two minutes. A reload rejoins with the device secret.
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const device = recallDevice(storage());
    const join = pairingToken
      ? redeem(pairingToken, navigator.userAgent)
      : device
        ? rejoin(device)
        : Promise.reject(new PairingError("no-token", t("pairing.noToken"), true));
    join
      .then((answer) => {
        rememberDevice(storage(), answer.device_token);
        setJoined(answer);
        setPhase("ready");
      })
      .catch((caught: unknown) => {
        setError(caught instanceof Error ? caught.message : String(caught));
        setPhase("error");
      });
  }, []);

  const start = useCallback(async () => {
    if (!joined) return;
    setPhase("camera");
    setError(null);
    // Before the camera opens, so it films landscape from the start, even with rotation locked.
    // Only on a tap: the browser refuses full screen otherwise.
    if (!autoStart) setLock(await lockLandscape());
    const credentials = async () => {
      const device = recallDevice(storage());
      if (!device) {
        throw new PairingError("no-device", t("pairing.noDevice"), true);
      }
      const answer = await rejoin(device);
      return {
        url: roomUrl(answer.livekit_url, window.location.host),
        token: answer.participant_token,
      };
    };
    const deps = browserDeps(credentials, (track) => {
      camera.current = track;
      if (preview.current) track.attach(preview.current);
    });
    try {
      // The redeem's token lives 10 minutes; a candidate who took longer to place the phone
      // gets a fresh one with the device secret.
      const first = stillValid(joined.expires_at)
        ? {
            url: roomUrl(joined.livekit_url, window.location.host),
            token: joined.participant_token,
          }
        : await credentials();
      await session.current?.stop();
      setUpright(false); // a new stream reports its own shape
      const next = new EyeSession(deps, first, setState);
      session.current = next;
      await next.start();
      setPairedIn((performance.now() - pageOpened) / 1000);
      setPhase("streaming");
    } catch (caught) {
      if (caught instanceof DOMException && caught.name === "NotAllowedError") {
        setPhase("denied");
        return;
      }
      setError(caught instanceof Error ? caught.message : String(caught));
      setPhase("error");
    }
  }, [joined]);

  useEffect(() => {
    if (phase === "ready" && autoStart) void start();
  }, [phase, start]);

  // A locked phone or another app: unpublish now (the server notices within seconds).
  useEffect(() => {
    const changed = () => {
      const current = session.current;
      if (!current) return;
      void (document.visibilityState === "hidden" ? current.hidden() : current.visible());
    };
    const leaving = () => void session.current?.hidden();
    document.addEventListener("visibilitychange", changed);
    window.addEventListener("pagehide", leaving);
    return () => {
      document.removeEventListener("visibilitychange", changed);
      window.removeEventListener("pagehide", leaving);
    };
  }, []);

  useEffect(() => {
    if (phase !== "streaming") return;
    let previous: VideoSample | null = null;
    const timer = window.setInterval(async () => {
      const report = await camera.current?.getRTCStatsReport();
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
  }, [phase]);

  // Rear or front camera (owner, 2026-11-15): the published track stays, only its camera changes.
  async function switchCamera() {
    const track = camera.current;
    if (!track || switching) return;
    const next = nextFacing(facing);
    setSwitching(true);
    try {
      await track.restartTrack(captureOptions(next));
      setFacing(next);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setSwitching(false);
    }
  }

  // Locks the page to landscape, then restarts the camera so it films the new orientation.
  async function turnToLandscape() {
    const result = await lockLandscape();
    setLock(result);
    if (result !== "locked") return;
    try {
      await camera.current?.restartTrack(captureOptions(facing));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    }
  }

  const advice = turnAdvice(lock);
  const placing = (phase === "ready" || phase === "camera" || phase === "denied") && joined;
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

      {phase === "pairing" && (
        <div className="waiting" role="status">
          <span className="spinner" aria-hidden />
          {t("pairing.connecting")}
        </div>
      )}

      {phase === "error" && (
        <section className="message danger" role="alert">
          <strong>{t("error.title")}</strong>
          {error}
          {joined && (
            <button type="button" className="button" onClick={() => void start()}>
              {t("action.retry")}
            </button>
          )}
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

      {phase === "denied" && (
        <section className="message danger" role="alert" aria-labelledby="denied">
          <strong id="denied">{t("denied.title")}</strong>
          {cameraHelp(browser, "denied").map((line) => (
            <span key={line}>{line}</span>
          ))}
          <button type="button" className="button" onClick={() => void start()}>
            {t("action.retry")}
          </button>
        </section>
      )}

      {phase === "ready" &&
        cameraHelp(browser, "prompt").map((line) => (
          <p key={line} className="note">
            {line}
          </p>
        ))}
      {/* Only the button stays under the thumb; the advice above scrolls with the page. */}
      {(phase === "ready" || phase === "camera") && (
        <div className="action">
          <button
            type="button"
            className="button"
            disabled={phase === "camera"}
            onClick={() => void start()}
          >
            <Camera size={18} aria-hidden />
            {phase === "camera" ? t("camera.starting") : t("camera.start")}
          </button>
        </div>
      )}

      {phase === "streaming" && (
        <div className="hero">
          <h1>{state === "live" ? t("streaming.live") : t("streaming.title")}</h1>
          <p>{t("streaming.leave")}</p>
        </div>
      )}

      {phase === "streaming" && upright && (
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

      <div className="preview" hidden={phase !== "streaming"}>
        <video
          ref={preview}
          autoPlay
          muted
          playsInline
          hidden={phase !== "streaming"}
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

      {phase === "streaming" && (
        <section className="card">
          <p className="status" role="status" data-state={state}>
            {t(STATE_TEXT[state])}
          </p>
          <button
            type="button"
            className="button secondary"
            disabled={switching}
            onClick={() => void switchCamera()}
          >
            <SwitchCamera size={18} aria-hidden />
            {facing === "environment" ? t("camera.front") : t("camera.back")}
          </button>
          {error && (
            <p className="message danger" role="alert">
              {error}
            </p>
          )}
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

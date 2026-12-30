import { Room, RoomEvent, Track } from "livekit-client";
import type { VoicePath } from "./network";

/**
 * The sound test of the network check (Q19): the app joins a room of its own twice, speaks a soft
 * test tone from one side and listens on the other, and reads WebRTC's own statistics. It is the
 * same path the interviewer's voice takes, so a network that blocks it blocks the interview.
 * Nothing is played and the microphone stays closed: the tone is made by the computer.
 */

/** What the server gives for one test (`POST …/network-check/room`). */
export interface NetworkRoom {
  livekit_url: string | null;
  sender_token: string | null;
  receiver_token: string | null;
}

const JOIN_MS = 8_000;
const HEAR_MS = 5_000;
const LISTEN_MS = 4_000;
/** Sound travels in packets of 20 ms: a second of it, at least, or the path doesn't count. */
const PACKETS_MIN = 50;

type Stat = Record<string, unknown>;
interface Report {
  values(): Iterable<unknown>;
}

const number = (value: unknown): number | null =>
  typeof value === "number" && Number.isFinite(value) ? value : null;

function find(report: Report | undefined, type: string): Stat | undefined {
  for (const value of report?.values() ?? []) {
    const stat = value as Stat | null;
    if (stat && stat.type === type && (stat.kind === "audio" || stat.kind === undefined)) {
      return stat;
    }
  }
  return undefined;
}

/** The round trip the browser times itself, to the media server and back. */
function roundTrip(report: Report | undefined): number | null {
  for (const value of report?.values() ?? []) {
    const stat = value as Stat | null;
    if (stat?.type === "candidate-pair" && stat.nominated === true) {
      return number(stat.currentRoundTripTime);
    }
  }
  return null;
}

/** What both ends counted, as one path. The server passes gaps on, so the listener's loss covers
 * the way up and the way down; the speaker's own report is used when it says worse. Its round trip
 * is partly the server's clock, which made a second of a few milliseconds on a computer whose
 * clocks drift (Q45), so it only stands in when the browser has none of its own. */
export function voicePath(speaker: Report | undefined, listener: Report | undefined): VoicePath {
  const heard = find(listener, "inbound-rtp");
  const answered = find(speaker, "remote-inbound-rtp");
  const received = number(heard?.packetsReceived) ?? 0;
  if (received < PACKETS_MIN) return { state: "blocked" };
  const lost = Math.max(0, number(heard?.packetsLost) ?? 0);
  const up = (number(answered?.fractionLost) ?? 0) * 100;
  const rtt = roundTrip(speaker) ?? number(answered?.roundTripTime);
  const jitter = Math.max(number(heard?.jitter) ?? 0, number(answered?.jitter) ?? 0);
  return {
    state: "ok",
    rttMs: rtt === null ? null : rtt * 1_000,
    jitterMs: jitter * 1_000,
    lossPercent: Math.max((100 * lost) / (lost + received), up),
  };
}

function within<T>(promise: Promise<T>, ms: number, what: string): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(`${what} took over ${ms} ms`)), ms);
    promise.then(resolve, reject).finally(() => clearTimeout(timer));
  });
}

const pause = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/** A quiet tone that never reaches the speakers. */
function tone(): { track: MediaStreamTrack; stop: () => void } {
  const context = new AudioContext();
  const source = context.createOscillator();
  const level = context.createGain();
  const out = context.createMediaStreamDestination();
  source.frequency.value = 440;
  level.gain.value = 0.2;
  source.connect(level).connect(out);
  source.start();
  void context.resume();
  const [track] = out.stream.getAudioTracks();
  if (!track) throw new Error("no test tone");
  return {
    track,
    stop: () => {
      source.stop();
      track.stop();
      void context.close();
    },
  };
}

/** Speaks and listens through the media server; `untested` when the server has none. */
export async function testVoice(room: NetworkRoom): Promise<VoicePath> {
  const { livekit_url: url, sender_token: speaks, receiver_token: listens } = room;
  if (!url || !speaks || !listens) return { state: "untested" };
  const speaker = new Room();
  const listener = new Room();
  const sound = tone();
  try {
    const arrived = new Promise<{ getRTCStatsReport(): Promise<Report | undefined> }>((resolve) => {
      listener.on(RoomEvent.TrackSubscribed, (track) => {
        if (track.kind === Track.Kind.Audio) resolve(track);
      });
    });
    await within(
      Promise.all([listener.connect(url, listens), speaker.connect(url, speaks)]),
      JOIN_MS,
      "joining",
    );
    // Every packet counts here, so none is left out for silence or sent twice against loss.
    const published = await within(
      speaker.localParticipant.publishTrack(sound.track, {
        source: Track.Source.Microphone,
        dtx: false,
        red: false,
      }),
      HEAR_MS,
      "speaking",
    );
    const track = await within(arrived, HEAR_MS, "listening");
    await pause(LISTEN_MS);
    return voicePath(await published.track?.getRTCStatsReport(), await track.getRTCStatsReport());
  } catch (failure) {
    console.warn("checks: the sound test didn't get through", failure);
    return { state: "blocked" };
  } finally {
    sound.stop();
    await Promise.allSettled([speaker.disconnect(), listener.disconnect()]);
  }
}

import type { CheckResult } from "./types";

/**
 * The measured network check (Q19, ADR-0110): the round trip and its jitter, the upload speed,
 * and whether sound really travels to the media server and back.
 *
 * The numbers repeat `computer_requirements.json` (what the invitation and the portal publish);
 * `requirements.test.ts` fails when they differ.
 */
export const UPLOAD_MIN_MBPS = 5;
export const UPLOAD_RECOMMENDED_MBPS = 10;
/** Above these the interview works, but the voice may break up now and then. */
export const NETWORK_WARN = { roundTripMs: 300, jitterMs: 50, lossPercent: 2 } as const;
/** Beyond these a conversation isn't possible, so only these hold a candidate back. */
export const VOICE_FAILS = { uploadMbps: 0.2, roundTripMs: 1_000, lossPercent: 30 } as const;

/** What the sound test found. */
export type VoicePath =
  | { state: "ok"; rttMs: number | null; jitterMs: number | null; lossPercent: number }
  /** The room was there and no sound came through: this network blocks it. */
  | { state: "blocked" }
  /** Our side couldn't offer a room, so nothing is known about the candidate's network. */
  | { state: "untested" };

export interface NetworkMeasures {
  /** Round trips to the interview service, in milliseconds; empty when it can't be reached. */
  roundTrips: readonly number[];
  /** Null when the upload couldn't be measured. */
  uploadMbps: number | null;
  voice: VoicePath;
}

/** The middle value: one slow answer among six isn't a slow connection. */
export function median(values: readonly number[]): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  const high = sorted[middle] ?? 0;
  return sorted.length % 2 === 1 ? high : ((sorted[middle - 1] ?? 0) + high) / 2;
}

/** The mean change from one round trip to the next. */
export function jitter(values: readonly number[]): number | null {
  if (values.length < 2) return null;
  const changes = values.slice(1).map((value, index) => Math.abs(value - (values[index] ?? value)));
  return changes.reduce((sum, change) => sum + change, 0) / changes.length;
}

/** Megabits in a candidate's words: whole numbers from 10 up, one decimal below. It rounds down,
 * so a speed under the minimum never reads as the minimum. */
export function mbps(value: number): string {
  return value >= 10 ? String(Math.floor(value)) : String(Math.floor(value * 10) / 10);
}

/**
 * The check's result. It fails only when a conversation couldn't work. Between the minimum and
 * the recommended, and below the minimum while the voice still works, it warns: the recording
 * then uploads more slowly, or after the interview.
 */
export function networkResult(measured: NetworkMeasures): CheckResult {
  const { uploadMbps, voice } = measured;
  const serviceRtt = median(measured.roundTrips);
  if (serviceRtt === null) {
    return {
      check: "network",
      status: "fail",
      detail: "We can't reach the interview service. Check your internet connection.",
    };
  }
  const heard = voice.state === "ok" ? voice : null;
  const rtt = heard?.rttMs ?? serviceRtt;
  const unsteady = heard ? heard.jitterMs : jitter(measured.roundTrips);
  const loss = heard?.lossPercent ?? null;
  const value = [
    uploadMbps === null ? "upload not measured" : `${mbps(uploadMbps)} Mbps up`,
    `${Math.round(rtt)} ms round trip`,
    ...(unsteady === null ? [] : [`${Math.round(unsteady)} ms jitter`]),
    ...(loss === null ? [] : [`${Math.round(loss * 10) / 10}% lost`]),
    { ok: "sound ok", blocked: "no sound", untested: "sound not tested" }[voice.state],
  ].join(", ");
  const fail = (detail: string): CheckResult => ({
    check: "network",
    status: "fail",
    value,
    detail,
  });
  if (voice.state === "blocked") {
    return fail(
      "This network blocks the interview's sound. Try another one, such as your phone's hotspot, or turn off a VPN.",
    );
  }
  if (
    (uploadMbps !== null && uploadMbps < VOICE_FAILS.uploadMbps) ||
    rtt >= VOICE_FAILS.roundTripMs ||
    (loss !== null && loss >= VOICE_FAILS.lossPercent)
  ) {
    return fail(
      "Your connection is too slow or unsteady to talk over. Move closer to your router, use a cable, or try another network.",
    );
  }
  const advice: string[] = [];
  if (uploadMbps !== null && uploadMbps < UPLOAD_MIN_MBPS) {
    advice.push(
      `Your upload speed is ${mbps(uploadMbps)} Mbps and the interview asks for ${UPLOAD_MIN_MBPS}. You can go on: the recording may keep uploading after you finish.`,
    );
  } else if (uploadMbps !== null && uploadMbps < UPLOAD_RECOMMENDED_MBPS) {
    advice.push(
      `Your upload speed of ${mbps(uploadMbps)} Mbps is enough. ${UPLOAD_RECOMMENDED_MBPS} is better, so stop other downloads and video calls.`,
    );
  }
  if (
    rtt >= NETWORK_WARN.roundTripMs ||
    (unsteady !== null && unsteady >= NETWORK_WARN.jitterMs) ||
    (loss !== null && loss >= NETWORK_WARN.lossPercent)
  ) {
    advice.push("Your connection is a little unsteady. Move closer to your router or use a cable.");
  }
  if (voice.state === "untested") {
    advice.push("We couldn't test the sound just now. You can go on.");
  }
  return advice.length === 0
    ? { check: "network", status: "pass", value }
    : { check: "network", status: "warn", value, detail: advice.join(" ") };
}

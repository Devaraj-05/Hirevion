import { isCommandError } from "../native/commands";
import { type NetworkMeasures, networkResult, type VoicePath } from "./network";
import type { NetworkRoom } from "./network-media";
import type { CheckResult } from "./types";

/** What the measuring needs from the outside, so a test can stand in for all of it. */
export interface NetworkDeps {
  roundTrip(): Promise<{ rtt_ms: number }>;
  upload(interviewId: string): Promise<{ mbps: number }>;
  room(interviewId: string): Promise<NetworkRoom>;
  voice(room: NetworkRoom): Promise<VoicePath>;
}

const ROUND_TRIPS = 6;

/** The upload speed the last check measured, for the interview's upload limit (Q136). It lives as
 * long as the app: a restarted app that rejoins measures nothing and assumes the minimum. */
let lastUploadMbps: number | null = null;
export const measuredUpload = (): number | null => lastUploadMbps;

/**
 * Measures the connection, about ten seconds in all: six round trips, a short timed upload, then
 * the sound test. One after the other, because an upload running beside the sound would spoil the
 * very thing it measures.
 */
export async function measureNetwork(
  interviewId: string,
  deps: NetworkDeps,
): Promise<NetworkMeasures> {
  const roundTrips: number[] = [];
  let failures = 0;
  for (let count = 0; count <= ROUND_TRIPS && failures < 2; count += 1) {
    try {
      const { rtt_ms: ms } = await deps.roundTrip();
      // The first one also opens the connection, so it isn't the line's own time.
      if (count > 0) roundTrips.push(ms);
    } catch {
      failures += 1;
    }
  }
  if (roundTrips.length === 0) {
    return { roundTrips, uploadMbps: null, voice: { state: "untested" } };
  }
  const uploadMbps = await deps
    .upload(interviewId)
    .then((measured) => measured.mbps)
    .catch(() => null);
  lastUploadMbps = uploadMbps ?? lastUploadMbps;
  let voice: VoicePath;
  try {
    voice = await deps.voice(await deps.room(interviewId));
  } catch (failure) {
    // No room: our media server is down or busy, which says nothing about this network.
    console.warn("checks: no room for the sound test", isCommandError(failure) ? failure.code : "");
    voice = { state: "untested" };
  }
  return { roundTrips, uploadMbps, voice };
}

export async function checkNetwork(interviewId: string, deps: NetworkDeps): Promise<CheckResult> {
  return networkResult(await measureNetwork(interviewId, deps));
}

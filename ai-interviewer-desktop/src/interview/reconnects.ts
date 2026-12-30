import { RoomEvent } from "livekit-client";

/** A line that is back this soon was never missed: the voice goes on without it. */
export const SIGNAL_GRACE_MS = 2_000;

interface Told {
  /** The connection is gone, and LiveKit is looking for it. */
  away(): void;
  /** LiveKit begins the voice anew: nothing was heard since. */
  voiceAway(): void;
  back(): void;
}

/**
 * What LiveKit says while it looks for a lost connection, as the candidate should hear it. A dead
 * line first costs it only the signal, and it says "reconnecting" half a minute later at the
 * earliest, or never when the line is back before that. The candidate has to know within a moment:
 * nobody hears them. Returns what to call when the room is left.
 */
export function followReconnects(
  room: { on(event: RoomEvent, run: () => void): unknown },
  told: Told,
): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const settled = () => clearTimeout(timer);
  room.on(RoomEvent.SignalReconnecting, () => {
    settled();
    timer = setTimeout(told.away, SIGNAL_GRACE_MS);
  });
  room.on(RoomEvent.Reconnecting, () => {
    settled();
    told.away();
    told.voiceAway();
  });
  room.on(RoomEvent.Reconnected, () => {
    settled();
    told.back();
  });
  return settled;
}

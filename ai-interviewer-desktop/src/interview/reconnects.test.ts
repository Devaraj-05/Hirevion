import { RoomEvent } from "livekit-client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { followReconnects, SIGNAL_GRACE_MS } from "./reconnects";

function room() {
  const handlers = new Map<string, () => void>();
  return {
    on: (event: string, run: () => void) => void handlers.set(event, run),
    says: (event: RoomEvent) => handlers.get(event)?.(),
  };
}

function follow() {
  const said: string[] = [];
  const it = room();
  const stop = followReconnects(it, {
    away: () => said.push("away"),
    voiceAway: () => said.push("voice away"),
    back: () => said.push("back"),
  });
  return { said, stop, says: it.says };
}

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

it("says nothing about a line that is back within a moment", () => {
  const { said, says } = follow();
  says(RoomEvent.SignalReconnecting);
  vi.advanceTimersByTime(SIGNAL_GRACE_MS - 1);
  says(RoomEvent.Reconnected);
  vi.advanceTimersByTime(60_000);
  expect(said).toEqual(["back"]);
});

it("tells the candidate when it stays away, though LiveKit hasn't given the voice up yet", () => {
  const { said, says } = follow();
  says(RoomEvent.SignalReconnecting);
  vi.advanceTimersByTime(SIGNAL_GRACE_MS);
  expect(said).toEqual(["away"]);
  says(RoomEvent.Reconnected);
  expect(said).toEqual(["away", "back"]);
});

it("tells them at once when the voice is gone too", () => {
  const { said, says } = follow();
  says(RoomEvent.SignalReconnecting);
  says(RoomEvent.Reconnecting);
  expect(said).toEqual(["away", "voice away"]);
  vi.advanceTimersByTime(60_000);
  expect(said).toEqual(["away", "voice away"]);
});

it("is quiet once the room is left", () => {
  const { said, says, stop } = follow();
  says(RoomEvent.SignalReconnecting);
  stop();
  vi.advanceTimersByTime(60_000);
  expect(said).toEqual([]);
});

import { describe, expect, it } from "vitest";
import needs from "../../../backend/core/src/hirevion_core/interviews/computer_requirements.json";
import { NETWORK_WARN, UPLOAD_MIN_MBPS, UPLOAD_RECOMMENDED_MBPS, VOICE_FAILS } from "./network";
import { CAMERA_MIN_FPS, CAMERA_MIN_HEIGHT, CAMERA_MIN_WIDTH } from "./thresholds";

/**
 * One definition of what a computer needs (Q17, ADR-0110). The invitation email and the portal
 * print that file; these are the desktop's copies of its numbers. The memory, disk, processor and
 * Windows copies are compared the same way in `crates/system-check/src/classify.rs`.
 */
describe("the computer requirements", () => {
  it("are the ones the invitation and the portal publish", () => {
    expect({ width: CAMERA_MIN_WIDTH, height: CAMERA_MIN_HEIGHT, fps: CAMERA_MIN_FPS }).toEqual({
      width: needs.camera.minimum_width,
      height: needs.camera.minimum_height,
      fps: needs.camera.minimum_fps,
    });
    expect([UPLOAD_MIN_MBPS, UPLOAD_RECOMMENDED_MBPS]).toEqual([
      needs.network.minimum_upload_mbps,
      needs.network.recommended_upload_mbps,
    ]);
    expect(NETWORK_WARN).toEqual({
      roundTripMs: needs.network.warn.round_trip_ms,
      jitterMs: needs.network.warn.jitter_ms,
      lossPercent: needs.network.warn.loss_percent,
    });
    expect(VOICE_FAILS).toEqual({
      uploadMbps: needs.network.voice_fails.upload_mbps,
      roundTripMs: needs.network.voice_fails.round_trip_ms,
      lossPercent: needs.network.voice_fails.loss_percent,
    });
  });
});

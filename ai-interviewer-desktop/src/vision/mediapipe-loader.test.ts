import { describe, expect, it, vi } from "vitest";
import { readyModuleFactory } from "./mediapipe-loader";

describe("MediaPipe's loader for a second task in one worker (2026-12-04)", () => {
  it("puts the factory back when the first task has taken it", async () => {
    const factory = () => undefined;
    const scope: { ModuleFactory?: unknown } = {};
    const load = vi.fn(async () => ({ default: factory }));
    await readyModuleFactory("/wasm/vision_wasm_module_internal.js", scope, load);
    expect(load).toHaveBeenCalledWith("/wasm/vision_wasm_module_internal.js");
    expect(scope.ModuleFactory).toBe(factory);
  });

  it("leaves a factory that is still there alone", async () => {
    const factory = () => undefined;
    const scope: { ModuleFactory?: unknown } = { ModuleFactory: factory };
    const load = vi.fn(async () => ({ default: () => "another" }));
    await readyModuleFactory("/wasm/loader.js", scope, load);
    expect(load).not.toHaveBeenCalled();
    expect(scope.ModuleFactory).toBe(factory);
  });
});

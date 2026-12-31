import { describe, expect, it, vi } from "vitest";
import { onlyOwnNetwork } from "./own-network";

const at = (href: string) => {
  const fetched = vi.fn(async (_: RequestInfo | URL, __?: RequestInit) => new Response("ours"));
  const scope = { fetch: fetched as typeof fetch, location: new URL(href) };
  onlyOwnNetwork(scope);
  return { scope, fetched };
};

describe("a worker that looks at the candidate's picture", () => {
  it("loads its models from where the app came from", async () => {
    const { scope, fetched } = at("http://tauri.localhost/assets/face-worker.js");
    await scope.fetch("/models/face_landmarker.task");
    await scope.fetch(new URL("http://tauri.localhost/mediapipe/wasm/vision.wasm"));
    await scope.fetch(new Request("http://tauri.localhost/models/a.tflite"), { method: "GET" });
    expect(fetched).toHaveBeenCalledTimes(3);
    expect(fetched).toHaveBeenLastCalledWith(expect.any(Request), { method: "GET" });
  });

  it("sends nothing anywhere else", async () => {
    const { scope, fetched } = at("https://jobs.acme.test/interview/assets/face-worker.js");
    for (const elsewhere of [
      "https://odml.pa.googleapis.com/v1/log",
      new URL("https://play.googleapis.com/log"),
      new Request("https://acme.test/"),
      "//jobs.acme.test:8443/log",
    ]) {
      await expect(scope.fetch(elsewhere, { method: "POST" })).rejects.toThrow(TypeError);
    }
    expect(fetched).not.toHaveBeenCalled();
  });
});

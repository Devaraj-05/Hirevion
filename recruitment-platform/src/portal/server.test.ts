import { describe, expect, it, vi } from "vitest";
import { portalAnswer, portalGet } from "./server";

vi.mock("next/headers", () => ({ cookies: vi.fn(), headers: vi.fn() }));

const answering = (status: number, body: unknown = {}) =>
  vi.fn(async () => Response.json(body, { status })) as unknown as typeof fetch;
const away = vi.fn(async () => {
  throw new TypeError("fetch failed");
}) as unknown as typeof fetch;

describe("what the portal reads from the API", () => {
  it("tells a page that isn't there from an API that is away", async () => {
    const ask = (fetcher: typeof fetch) =>
      portalAnswer("/portal/policies/x", undefined, {}, fetcher);
    expect(await ask(answering(200, { title: "Privacy" }))).toEqual({
      ok: true,
      data: { title: "Privacy" },
    });
    expect(await ask(answering(404))).toEqual({ ok: false, missing: true });
    expect(await ask(answering(422))).toEqual({ ok: false, missing: true });
    expect(await ask(answering(503))).toEqual({ ok: false, missing: false });
    expect(await ask(away)).toEqual({ ok: false, missing: false });
  });

  it("is null after any failure where a page only says 'not available'", async () => {
    expect(await portalGet("/portal/notices", undefined, {}, answering(500))).toBeNull();
    expect(await portalGet("/portal/notices", undefined, {}, away)).toBeNull();
  });

  it("sends the candidate's own cookie and nobody else's", async () => {
    const fetcher = answering(200);
    await portalGet("/portal/interviews", "abc", { HV_API_INTERNAL_URL: "http://api" }, fetcher);
    expect(fetcher).toHaveBeenCalledWith(
      "http://api/api/v1/portal/interviews",
      expect.objectContaining({
        headers: { accept: "application/json", cookie: "__Host-hv_candidate_session=abc" },
      }),
    );
  });
});

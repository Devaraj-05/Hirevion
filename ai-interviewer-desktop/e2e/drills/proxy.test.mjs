// The chaos drills' proxy (B5, ADR-0103): each mode does to the app what the drill claims.
import { createServer } from "node:http";
import { afterEach, describe, expect, it } from "vitest";
import { FaultProxy } from "./proxy.mjs";

const cleanup = [];

afterEach(async () => {
  while (cleanup.length) await cleanup.pop()();
});

/** A target that echoes the method, path, Host and body. */
async function echo() {
  const server = createServer((request, response) => {
    const chunks = [];
    request.on("data", (chunk) => chunks.push(chunk));
    request.on("end", () => {
      response.writeHead(200, { "content-type": "application/json" });
      response.end(
        JSON.stringify({
          method: request.method,
          path: request.url,
          host: request.headers.host,
          body: Buffer.concat(chunks).toString(),
        }),
      );
    });
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  cleanup.push(() => new Promise((resolve) => server.close(resolve)));
  return `http://127.0.0.1:${server.address().port}`;
}

async function proxyTo(target) {
  const proxy = new FaultProxy({ target: `${target}/api/v1` });
  await proxy.start();
  cleanup.push(() => proxy.stop());
  return proxy;
}

const call = (url, init = {}) => fetch(url, { ...init, signal: AbortSignal.timeout(2_000) });

describe("FaultProxy", () => {
  it("passes requests through unchanged, the app's Host and bodies included", async () => {
    const target = await echo();
    const proxy = await proxyTo(target);
    expect(proxy.url()).toBe(`http://127.0.0.1:${proxy.port}/api/v1`);
    const answer = await call(`${proxy.url()}/recordings?x=1`, { method: "POST", body: "hello" });
    // The API checks each DPoP proof's URL against the Host it was sent to: the proxy's.
    expect(await answer.json()).toEqual({
      method: "POST",
      path: "/api/v1/recordings?x=1",
      host: `127.0.0.1:${proxy.port}`,
      body: "hello",
    });
    expect(proxy.counts.passed).toBe(1);
  });

  it("drops: requests fail at once, until it passes again", async () => {
    const proxy = await proxyTo(await echo());
    proxy.set("drop");
    await expect(call(`${proxy.url()}/x`)).rejects.toThrow();
    proxy.set("pass");
    expect((await call(`${proxy.url()}/x`)).status).toBe(200);
    expect(proxy.counts.dropped).toBeGreaterThan(0);
  });

  it("stalls: a request is never answered, and its connection is reset when the stall ends", async () => {
    const proxy = await proxyTo(await echo());
    proxy.set("stall");
    const pending = fetch(`${proxy.url()}/x`, { signal: AbortSignal.timeout(5_000) });
    await new Promise((resolve) => setTimeout(resolve, 300));
    expect(proxy.held.size).toBe(1);
    proxy.set("pass");
    await expect(pending).rejects.toThrow();
    expect((await call(`${proxy.url()}/x`)).status).toBe(200);
  });

  it("fails uploads: PUTs answer 503 while everything else goes through", async () => {
    const proxy = await proxyTo(await echo());
    proxy.set("fail-uploads");
    expect((await call(`${proxy.url()}/blob`, { method: "PUT", body: "x" })).status).toBe(503);
    expect((await call(`${proxy.url()}/ack`, { method: "POST" })).status).toBe(200);
    expect(proxy.counts.failed).toBe(1);
  });

  it("refuses an unknown mode", async () => {
    const proxy = await proxyTo(await echo());
    expect(() => proxy.set("flaky")).toThrow("unknown mode");
  });
});

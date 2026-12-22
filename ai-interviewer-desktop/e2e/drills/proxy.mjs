// A fault-injecting HTTP proxy for the chaos drills (B5, ADR-0103). The app reaches the API and
// the blob store through one each, so a drill can take the network away or make the server stall
// without touching the computer's own network.
//
// Modes:
// - "pass": every request goes through to the target, bodies streamed both ways;
// - "drop": the network is gone: open connections are reset and new ones refused at once;
// - "stall": the server stops answering: requests are held, never answered, and their sockets
//   reset when the stall ends (as a timed-out request would be);
// - "fail-uploads": PUTs (blob uploads) answer 503; everything else goes through.
//
// The proxy is transparent: it keeps the Host the app sent. The API checks each DPoP proof's
// URL against that Host (127.0.0.1 passes its host check whatever the port), and blob storage's
// signatures don't cover the host.
import { createServer, request as forward } from "node:http";

export const MODES = ["pass", "drop", "stall", "fail-uploads"];

export class FaultProxy {
  /**
   * @param {{ port?: number, target: string, name?: string }} options `port` 0 picks a free one.
   */
  constructor({ port = 0, target, name = "proxy" }) {
    this.target = new URL(target);
    this.name = name;
    this.requestedPort = port;
    this.mode = "pass";
    this.sockets = new Set();
    this.held = new Set();
    this.counts = { passed: 0, dropped: 0, stalled: 0, failed: 0 };
    this.server = createServer((incoming, outgoing) => this.handle(incoming, outgoing));
    this.server.on("connection", (socket) => {
      if (this.mode === "drop") {
        this.counts.dropped += 1;
        socket.destroy();
        return;
      }
      this.sockets.add(socket);
      socket.on("close", () => this.sockets.delete(socket));
    });
  }

  /** Starts listening on 127.0.0.1; resolves with the port. */
  start() {
    return new Promise((resolve, reject) => {
      this.server.once("error", reject);
      this.server.listen(this.requestedPort, "127.0.0.1", () => {
        this.port = this.server.address().port;
        resolve(this.port);
      });
    });
  }

  /** The proxy's own address, with the target's path (an API root, a storage account). */
  url(path = this.target.pathname) {
    return `http://127.0.0.1:${this.port}${path === "/" ? "" : path}`;
  }

  set(mode) {
    if (!MODES.includes(mode)) throw new Error(`unknown mode ${mode}`);
    const leaving = this.mode;
    this.mode = mode;
    if (mode === "drop") {
      for (const socket of this.sockets) socket.destroy();
      this.sockets.clear();
    }
    if (leaving === "stall" && mode !== "stall") {
      // A stalled request never gets its answer: its connection is reset, as a timeout would.
      for (const { incoming } of this.held) incoming.socket?.destroy();
      this.held.clear();
    }
  }

  handle(incoming, outgoing) {
    if (this.mode === "drop") {
      this.counts.dropped += 1;
      incoming.socket?.destroy();
      return;
    }
    if (this.mode === "stall") {
      this.counts.stalled += 1;
      const entry = { incoming, outgoing };
      this.held.add(entry);
      incoming.on("close", () => this.held.delete(entry));
      return;
    }
    if (this.mode === "fail-uploads" && incoming.method === "PUT") {
      this.counts.failed += 1;
      incoming.resume();
      outgoing.writeHead(503, { "content-type": "text/plain", connection: "close" });
      outgoing.end("chaos drill: upload refused");
      return;
    }
    this.counts.passed += 1;
    const upstream = forward(
      {
        protocol: this.target.protocol,
        hostname: this.target.hostname,
        port: this.target.port,
        method: incoming.method,
        path: incoming.url,
        headers: incoming.headers,
      },
      (answer) => {
        outgoing.writeHead(answer.statusCode ?? 502, answer.headers);
        answer.pipe(outgoing);
      },
    );
    upstream.on("error", () => {
      if (!outgoing.headersSent) outgoing.writeHead(502, { "content-type": "text/plain" });
      outgoing.end("upstream unavailable");
    });
    incoming.pipe(upstream);
  }

  stop() {
    for (const socket of this.sockets) socket.destroy();
    for (const { incoming } of this.held) incoming.socket?.destroy();
    this.sockets.clear();
    this.held.clear();
    return new Promise((resolve) => this.server.close(() => resolve()));
  }
}

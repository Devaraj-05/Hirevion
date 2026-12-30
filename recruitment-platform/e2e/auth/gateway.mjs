// A stand-in for Caddy in the sign-in suite: one origin, with /api/* going to the API and
// everything else to the web app, so the session cookie is same-origin as in production.
import { readFileSync } from "node:fs";
import http from "node:http";

const port = Number(process.env.HV_GATEWAY_PORT ?? 3100);
const web = { host: "127.0.0.1", port: Number(process.env.HV_WEB_PORT ?? 3101) };
const apiUrl = new URL(process.env.HV_API_INTERNAL_URL ?? "http://127.0.0.1:8000");
const api = { host: apiUrl.hostname, port: Number(apiUrl.port || 80) };

/** The routes of an interview in a browser (ADR-0164), from the one place that names them. */
const caddyfile = new URL("../../../infrastructure/local/caddy/Caddyfile", import.meta.url);
const [, interview] = /@interview path_regexp (\S+)/.exec(readFileSync(caddyfile, "utf8")) ?? [];
if (!interview) throw new Error("The local Caddyfile has no routes for interviews in a browser.");
const interviewRoutes = new RegExp(interview);

http
  .createServer((request, response) => {
    // As Caddy does, the candidate portal's host reaches only the portal's API routes, the
    // interview's, the careers pages' and the signed "no more of these emails" links.
    const portal = (request.headers.host ?? "").startsWith("candidate.");
    if (
      portal &&
      request.url?.startsWith("/api/") &&
      !/^\/api\/v1\/(portal|careers|mail\/preferences)\//.test(request.url) &&
      !interviewRoutes.test(request.url.split("?")[0] ?? "")
    ) {
      response.writeHead(404);
      response.end();
      return;
    }
    const target = request.url?.startsWith("/api/") ? api : web;
    const upstream = http.request(
      {
        ...target,
        method: request.method,
        path: request.url,
        headers: request.headers,
        // A new connection each time: one kept open may be closed by the server at the very
        // moment it is used again, and the page got a 502 now and then.
        agent: false,
      },
      (reply) => {
        response.writeHead(reply.statusCode ?? 502, reply.headers);
        reply.pipe(response);
      },
    );
    upstream.on("error", () => {
      // An answer that broke off half-way can't become a 502 any more: writing its head a second
      // time would end this program, and with it every page of the suite.
      if (response.headersSent) return response.destroy();
      response.writeHead(502);
      response.end();
    });
    request.pipe(upstream);
  })
  .listen(port, "127.0.0.1");

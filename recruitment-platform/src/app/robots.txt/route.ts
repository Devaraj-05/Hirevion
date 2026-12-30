import { robotsText } from "@/careers/robots";
import { hostConfig, hostKind } from "@/hosts";

/** Its own route, as `proxy.ts` doesn't run for this path. */
export function GET(request: Request): Response {
  const kind = hostKind(request.headers.get("host"), hostConfig());
  return new Response(robotsText(kind), {
    headers: { "content-type": "text/plain; charset=utf-8" },
  });
}

import { createApiClient } from "@hirevion/api-client";
import { expect, it, vi } from "vitest";
import { createTemplate, sendMessage } from "./api";

const requests: Request[] = [];

vi.mock("@/data/api", () => ({
  apiClient: () =>
    createApiClient({
      baseUrl: "https://app.hirevion.localhost",
      csrfToken: () => "csrf-token",
      fetch: async (request: Request) => {
        requests.push(request);
        return Response.json({ id: "b-1" }, { status: 201 });
      },
    }),
}));

it("sends an email and saves a text with the key that keeps them from happening twice", async () => {
  const text = { subject: "Hello", body: "Hello {{first_name}}" };
  await sendMessage({ ...text, purpose: "general", application_ids: ["a-1"], again: false }, "k-1");
  await createTemplate({ ...text, purpose: "general", name: "Hello" }, "k-2");
  expect(requests.map((r) => [new URL(r.url).pathname, r.headers.get("Idempotency-Key")])).toEqual([
    ["/api/v1/messages", "k-1"],
    ["/api/v1/message-templates", "k-2"],
  ]);
});

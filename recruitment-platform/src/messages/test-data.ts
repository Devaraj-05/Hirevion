import { vi } from "vitest";
import * as api from "./api";

/** Made-up answers of the message API, for the tests of every screen that sends an email. */

export const TEMPLATES: api.TemplateList = {
  items: [
    {
      id: "t-1",
      purpose: "rejected",
      name: "Kind no",
      subject: "Your application for {{job}}",
      body: "Hello {{first_name}},\n\nNot this time.",
      version: 2,
      updated_at: "2026-12-20T10:00:00Z",
    },
  ],
  defaults: api.PURPOSES.map((purpose) => ({
    purpose,
    name: purpose,
    subject: `About {{job}}: ${purpose}`,
    body: `Hello {{first_name}}, ${purpose}.`,
  })),
  fields: ["name", "first_name", "job", "company", "sender", "support_email", "portal_link"],
};

type Person = Partial<api.MessagePreview["recipients"][number]> & { application_id: string };

/** The server's preview for these people, filled in for the one it is asked to show. */
export function previewOf(people: Person[]) {
  return async (body: Parameters<typeof api.previewMessage>[0]): Promise<api.MessagePreview> => {
    const recipients = body.application_ids.map((id) => {
      const known = people.find((person) => person.application_id === id);
      return {
        candidate_id: `c-${id}`,
        name: "Someone",
        email: `${id}@example.test`,
        job_title: "Backend Engineer",
        skip: null,
        sent_before: null,
        ...known,
        application_id: id,
      };
    });
    const shown =
      recipients.find((one) => one.application_id === body.show) ??
      recipients.find((one) => !one.skip) ??
      recipients[0];
    const fill = (text: string) =>
      text
        .replaceAll("{{first_name}}", shown?.name.split(" ")[0] ?? "")
        .replaceAll("{{name}}", shown?.name ?? "")
        .replaceAll("{{job}}", shown?.job_title ?? "");
    return {
      recipients,
      to: shown?.email ?? null,
      subject: fill(body.subject),
      text: fill(body.body),
    };
  };
}

export function batchOf(
  items: Partial<api.MessageItem>[],
  more: Partial<api.BatchDetail> = {},
): api.BatchDetail {
  const full = items.map((item, index) => ({
    id: `m-${index}`,
    application_id: `a-${index}`,
    candidate_id: `c-${index}`,
    name: "Someone",
    email: "someone@example.test",
    status: "waiting" as const,
    reason: null,
    detail: null,
    subject: "Hello",
    text: "Hello",
    send_at: null,
    sent_at: null,
    settled_at: null,
    ...item,
  }));
  const counts: api.BatchDetail["counts"] = {};
  for (const item of full) counts[item.status] = (counts[item.status] ?? 0) + 1;
  return {
    id: "b-1",
    purpose: "general",
    subject: "About {{job}}",
    template_name: null,
    send_at: null,
    created_at: "2026-12-23T04:30:00Z",
    created_by_name: "Priya",
    counts,
    body: "Hello {{first_name}}",
    items: full,
    ...more,
  };
}

/** What every one of these screens asks for by itself. */
export function answerMessages(people: Person[] = []) {
  vi.mocked(api.listTemplates).mockResolvedValue(TEMPLATES);
  vi.mocked(api.previewMessage).mockImplementation(previewOf(people));
}

import type { Briefing, IdentityAsked } from "../native/commands";

export const NOT_ASKED: IdentityAsked = {
  mode: "off",
  documents: [],
  taken: [],
  other_way: false,
};

/**
 * What is left to do once the candidate has answered (ADR-0162): no photos when they said no to
 * them, only their own when they said no to the ID. The briefing was read before the answer, so
 * what the interview offers is read from what it asks consent for.
 */
export function identityAfter(
  briefing: Pick<Briefing, "identity_check" | "notice">,
  refused: readonly string[],
): IdentityAsked {
  const asked = briefing.identity_check;
  const wants = (purpose: string) =>
    briefing.notice.items.some((item) => item.purpose === purpose) && !refused.includes(purpose);
  if (!asked || !wants("identity_photo")) return NOT_ASKED;
  const withId = wants("identity_document") && asked.documents.length > 0;
  return {
    ...asked,
    mode: withId ? "photo_and_id" : "photo",
    taken: asked.taken.filter((kind) => withId || kind !== "document"),
  };
}

/** The next photo to take; null once both are with the company. */
export function nextPhoto(asked: IdentityAsked): "face" | "document" | null {
  if (asked.mode === "off") return null;
  if (!asked.taken.includes("face")) return "face";
  return asked.mode === "photo_and_id" && !asked.taken.includes("document") ? "document" : null;
}

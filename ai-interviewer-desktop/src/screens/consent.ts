import type { Briefing, ConsentBody } from "../native/commands";

type Notice = Briefing["notice"];
type Item = Notice["items"][number];

export interface NeededPart {
  key: string;
  title: string;
  text: string;
  items: Item[];
}

/**
 * The notice as the candidate answers it (Q149, ADR-0128): one question for each purpose the
 * interview needs, and one for each item that is their own choice. A purpose that needs nothing
 * isn't asked about: its items are all choices.
 */
export function partsOf(notice: Notice): { needed: NeededPart[]; choices: Item[] } {
  const needed = notice.groups
    .map((group) => ({
      ...group,
      items: notice.items.filter((item) => item.required && item.group === group.key),
    }))
    .filter((group) => group.items.length > 0);
  return { needed, choices: notice.items.filter((item) => !item.required) };
}

/**
 * The answer to each item: what the interview needs follows the answer to its purpose, a choice
 * follows its own. Anything not ticked is a no.
 */
export function answersTo(
  notice: Notice,
  agreed: ReadonlySet<string>,
  chosen: ReadonlySet<string>,
): ConsentBody {
  return {
    notice_version: notice.version,
    items: notice.items.map((item) => ({
      purpose: item.purpose,
      accepted: item.required ? agreed.has(item.group) : chosen.has(item.purpose),
    })),
  };
}

/** The phone's step after the answer: none once they said no to it, and back when they said yes
 * after an earlier no (the briefing still says `off` then). */
export function phoneAfter(
  briefing: Pick<Briefing, "third_eye" | "notice">,
  refused: readonly string[],
): Briefing["third_eye"] {
  if (refused.includes("third_eye")) return "off";
  const offered = briefing.notice.items.some((item) => item.purpose === "third_eye");
  return offered && briefing.third_eye === "off" ? "optional" : briefing.third_eye;
}

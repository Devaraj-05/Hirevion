// Browsers still give a few zones by an old name; the same zone must not be listed twice.
const RENAMED: Record<string, string> = {
  "Asia/Calcutta": "Asia/Kolkata",
  "Asia/Katmandu": "Asia/Kathmandu",
  "Asia/Rangoon": "Asia/Yangon",
  "Asia/Saigon": "Asia/Ho_Chi_Minh",
  "Europe/Kiev": "Europe/Kyiv",
};
const current = (zone: string) => RENAMED[zone] ?? zone;

/** The time zones this browser knows, with `first` among them whatever it is. */
export function timeZones(first: string): string[] {
  const known =
    typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];
  return [...new Set([first, "UTC", ...known].map(current))].sort((a, b) => a.localeCompare(b));
}

/** Where the reader's computer is. */
export function ownTimeZone(): string {
  return current(new Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC");
}

/** `format.formatRange` with ordinary spaces: Node and the browsers put different thin ones around
 * the dash, and a page rendered on the server must read the same in both. */
export function rangeText(format: Intl.DateTimeFormat, from: Date, to: Date): string {
  return format.formatRange(from, to).replaceAll(/\s/g, " ");
}

/** "10:00 – 10:45 am"; without the two dates even when the time crosses midnight. */
export function clockRange(from: Date, to: Date, locale: string, timeZone?: string): string {
  const day = new Intl.DateTimeFormat("en-CA", { timeZone });
  const clock = new Intl.DateTimeFormat(locale, { timeStyle: "short", timeZone });
  return day.format(from) === day.format(to)
    ? rangeText(clock, from, to)
    : `${clock.format(from)} – ${clock.format(to)}`;
}

/** "Asia/Kolkata" as people read it: "Kolkata (Asia, GMT+5:30)". */
export function zoneLabel(zone: string, at: Date, locale: string): string {
  const [area = "", ...rest] = zone.split("/");
  const place = rest.join(", ").replaceAll("_", " ");
  const offset = new Intl.DateTimeFormat(locale, { timeZone: zone, timeZoneName: "shortOffset" })
    .formatToParts(at)
    .find((part) => part.type === "timeZoneName")?.value;
  return place ? `${place} (${area}, ${offset})` : `${zone} (${offset})`;
}

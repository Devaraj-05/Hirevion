"use client";

import { useLocale } from "next-intl";

/** The reader's time zone in words ("India Standard Time"), as it's called on a date: times are
 * typed and shown in it. */
export function useTimeZoneName() {
  const locale = useLocale();
  return (local: string) => {
    const date = new Date(local);
    const parts = new Intl.DateTimeFormat(locale, { timeZoneName: "long" }).formatToParts(
      Number.isNaN(date.getTime()) ? new Date() : date,
    );
    return parts.find((part) => part.type === "timeZoneName")?.value ?? "UTC";
  };
}

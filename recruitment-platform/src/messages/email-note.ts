"use client";

import { useFormatter, useTranslations } from "next-intl";
import type { EmailOutcome, EmailText } from "./api";

/** What became of the email that went with a decision, in a line for the message that says the
 * decision was made; null when none was asked for. */
export function useEmailNote() {
  const t = useTranslations("emails.note");
  const format = useFormatter();
  return (outcome: EmailOutcome | null | undefined, asked: EmailText | null): string | null => {
    if (!asked || !outcome) return null;
    if (outcome.recipients === 0) return t("nobody");
    if (asked.send_at) {
      return t("later", {
        count: outcome.recipients,
        time: format.dateTime(new Date(asked.send_at), { dateStyle: "medium", timeStyle: "short" }),
      });
    }
    return outcome.skipped > 0
      ? t("some", { count: outcome.recipients, skipped: outcome.skipped })
      : t("sent", { count: outcome.recipients });
  };
}

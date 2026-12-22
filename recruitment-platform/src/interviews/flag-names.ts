"use client";

import { useTranslations } from "next-intl";
import { useCallback } from "react";

/** An evaluation flag in words; `skill_not_assessed:Go` names the skill. One the catalogue
 * doesn't know reads as its own name. */
export function useFlagName(): (flag: string) => string {
  const t = useTranslations("interviews.evaluation.flagNames");
  return useCallback(
    (flag: string) => {
      const [name = flag, ...rest] = flag.split(":");
      const subject = rest.join(":");
      const key = name as "not_answered";
      const words = t.has(key) ? t(key) : name.replaceAll("_", " ");
      return subject ? `${words}: ${subject}` : words;
    },
    [t],
  );
}

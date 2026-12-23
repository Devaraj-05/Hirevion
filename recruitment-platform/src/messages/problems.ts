"use client";

import { isApiProblem } from "@hirevion/api-client";
import { toast } from "@hirevion/ui";
import { useTranslations } from "next-intl";
import { useCallback } from "react";
import { useAdminProblem } from "@/admin/problems";

/** The message API's refusals in the reader's language, where we know the code. */
export function useMessageProblem() {
  const t = useTranslations("emails.problems");
  const others = useAdminProblem();
  const message = useCallback(
    (error: unknown): string | null =>
      isApiProblem(error) && t.has(error.code as "daily-limit")
        ? t(error.code as "daily-limit")
        : others.message(error),
    [t, others.message],
  );
  const show = useCallback(
    (error: unknown) => {
      const known =
        isApiProblem(error) && t.has(error.code as "daily-limit")
          ? t(error.code as "daily-limit")
          : null;
      if (known) toast.error(known, {});
      else others.show(error);
    },
    [t, others.show],
  );
  return { message, show };
}

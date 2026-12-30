"use client";

import { useQuery } from "@tanstack/react-query";
import { CircleAlert } from "lucide-react";
import { useTranslations } from "next-intl";
import { getDomainProtection } from "./api";

/** Before an email to many: that it may land in spam, while the domain it comes from isn't
 * protected (ADR-0154). Nothing when it is, or when that isn't known. */
export function DomainWarning() {
  const t = useTranslations("emails.compose");
  const domain = useQuery({
    queryKey: ["mail", "domain-protection"],
    queryFn: getDomainProtection,
    staleTime: 10 * 60_000,
    retry: false,
  });
  if (domain.data?.protected !== false) return null;
  return (
    <p
      role="note"
      className="flex items-start gap-2 rounded-md bg-warning-subtle px-3 py-2 text-sm text-warning"
    >
      <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
      {t("unprotected", { domain: domain.data.domain })}
    </p>
  );
}

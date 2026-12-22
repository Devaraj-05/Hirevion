import { ExternalLink } from "lucide-react";
import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { viewHref } from "./api";

/** A link that opens a candidate's file beside the page, in a new tab. */
export function OpenFile({ documentId, children }: { documentId: string; children: ReactNode }) {
  const t = useTranslations("candidates");
  return (
    <a
      href={viewHref(documentId)}
      target="_blank"
      rel="noopener"
      className="inline-flex min-w-0 max-w-full items-center gap-1.5 text-accent hover:underline"
    >
      <span className="truncate">{children}</span>{" "}
      <ExternalLink className="size-3.5 shrink-0" aria-hidden />
      <span className="sr-only">{t("newTab")}</span>
    </a>
  );
}

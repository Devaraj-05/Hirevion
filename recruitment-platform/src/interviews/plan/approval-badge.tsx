"use client";

import { Badge } from "@hirevion/ui";
import Link from "next/link";
import { useTranslations } from "next-intl";
import type { InterviewSummary } from "../assigned-api";
import { questionsHref } from "./plan-api";

/** In a list: that an interview's questions wait for someone's approval, leading to them. */
export function ApprovalBadge({
  interview,
}: {
  interview: Pick<InterviewSummary, "id" | "questions_approval">;
}) {
  const t = useTranslations("interviews.plan.badge");
  const approval = interview.questions_approval;
  if (approval !== "waiting" && approval !== "changed") return null;
  return (
    <Link href={questionsHref(interview.id)} className="inline-flex min-h-6 items-center">
      <Badge tone="warning" className="hover:underline">
        {t(approval)}
      </Badge>
    </Link>
  );
}

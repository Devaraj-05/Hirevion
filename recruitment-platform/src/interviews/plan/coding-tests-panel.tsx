"use client";

import { Badge, type BadgeTone, Button, Skeleton } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { QueryFailed } from "@/data/query-failed";
import { CodingTestsDialog } from "./coding-tests-dialog";
import { type CodingTests, codingTestsKey, getCodingTests } from "./plan-api";

/** While they are being written or run, look again this often. */
const WORKING_MS = 5000;
const TONES: Record<CodingTests["status"], BadgeTone> = {
  none: "neutral",
  wanted: "neutral",
  checking: "neutral",
  ready: "success",
  needs_person: "warning",
};

/**
 * What a coding question is judged with (Q13, Q79), under the question: whether it can be used,
 * the approaches that solve it with their complexity, and the tests. The candidate sees only the
 * examples. Read when it is opened.
 */
export function CodingTestsPanel({ id, canEdit }: { id: string; canEdit: boolean }) {
  const t = useTranslations("interviews.plan.tests");
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const tests = useQuery({
    queryKey: codingTestsKey(id),
    queryFn: () => getCodingTests(id),
    enabled: open,
    refetchInterval: (query) =>
      ["wanted", "checking"].includes(query.state.data?.status ?? "") ? WORKING_MS : false,
  });
  const found = tests.data;
  return (
    <details className="text-sm" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="inline-flex min-h-6 w-fit cursor-pointer items-center text-accent text-xs hover:underline">
        {t("title")}
      </summary>
      <div className="grid gap-4 pt-2">
        {tests.isError ? (
          <QueryFailed error={tests.error} onRetry={() => void tests.refetch()} />
        ) : !found ? (
          <Skeleton className="h-24 w-full" />
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={TONES[found.status]}>{t(`status.${found.status}`)}</Badge>
              <span className="text-muted-foreground">{t(`statusHint.${found.status}`)}</span>
            </div>
            {found.problems.length > 0 ? (
              <ul className="grid list-disc gap-0.5 pl-5">
                {found.problems.map((problem) => (
                  <li key={problem}>{problem}</li>
                ))}
              </ul>
            ) : null}
            <Contents tests={found} />
            {canEdit && found.id && found.status !== "wanted" ? (
              <Button
                size="sm"
                variant="secondary"
                className="w-fit"
                onClick={() => setEditing(true)}
              >
                {t("change")}
              </Button>
            ) : null}
            {editing && found.id ? (
              <CodingTestsDialog
                interviewId={id}
                kitId={found.id}
                tests={found}
                onClose={() => setEditing(false)}
              />
            ) : null}
          </>
        )}
      </div>
    </details>
  );
}

function Contents({ tests }: { tests: CodingTests }) {
  const t = useTranslations("interviews.plan.tests");
  return (
    <>
      {tests.approaches.length > 0 ? (
        <section className="grid gap-2">
          <h4 className="font-medium text-xs">{t("approaches")}</h4>
          <ul className="grid gap-3">
            {tests.approaches.map((one) => (
              <li key={one.name} className="grid gap-0.5">
                <p className="flex flex-wrap items-center gap-x-2">
                  <span className="font-medium">{one.name}</span>
                  <span className="text-muted-foreground text-xs">
                    {t("complexity", { time: one.time, space: one.space })}
                  </span>
                </p>
                <p className="text-muted-foreground">{one.how}</p>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {tests.tests.length > 0 ? (
        <section className="grid gap-2">
          <h4 className="font-medium text-xs">{t("tests", { count: tests.tests.length })}</h4>
          <ul className="grid gap-2">
            {tests.tests.map((one) => (
              <li key={one.name} className="grid gap-0.5">
                <p>
                  {one.name}{" "}
                  <span className="text-muted-foreground text-xs">{t(`kinds.${one.kind}`)}</span>
                </p>
                <p className="text-xs">
                  <span className="text-muted-foreground">{t("gives")}</span>{" "}
                  <code className="break-all">{short(one.args)}</code>{" "}
                  <span className="text-muted-foreground">{t("wants")}</span>{" "}
                  {one.expected ? (
                    <code className="break-all">{short(one.expected ?? "")}</code>
                  ) : (
                    t("workedOut")
                  )}
                </p>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </>
  );
}

const short = (text: string) => (text.length > 160 ? `${text.slice(0, 160)}…` : text);

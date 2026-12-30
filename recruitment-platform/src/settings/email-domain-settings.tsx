"use client";

import { Badge, type BadgeTone, Button, IconButton, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, CircleCheck, CircleHelp, Copy } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { useAdminProblem } from "@/admin/problems";
import { checkEmailDomain, type DomainCheck, emailDomainKey } from "./email-domain-api";
import { SettingsPage } from "./settings-page";
import { SettingsSection } from "./settings-section";

type Finding = DomainCheck["findings"][number];

const TONES: Record<Finding["status"], BadgeTone> = {
  good: "success",
  warning: "warning",
  problem: "danger",
  unknown: "neutral",
};

/** Settings > Email domain (ADR-0154): what receiving servers find about the domain our emails
 * come from, and the records to add. What each finding says comes from the server, as `hv
 * domain-check` prints it too. */
export function EmailDomainSettings() {
  const t = useTranslations("settings.emailDomain");
  const queryClient = useQueryClient();
  const problems = useAdminProblem();
  const check = useQuery({ queryKey: emailDomainKey, queryFn: () => checkEmailDomain(false) });
  const again = useMutation({
    mutationFn: () => checkEmailDomain(true),
    onSuccess: (now) => queryClient.setQueryData(emailDomainKey, now),
    onError: problems.show,
  });
  return (
    <SettingsPage intro={t("intro")} query={check}>
      {(value) =>
        value.development ? (
          <p className="surface-card p-5 text-sm">{t("development", { domain: value.domain })}</p>
        ) : (
          <>
            <Verdict value={value} checking={again.isPending} onAgain={() => again.mutate()} />
            <SettingsSection title={t("checks")}>
              <ul className="grid divide-y divide-separator">
                {value.findings.map((finding, index) => (
                  // The return domain has an MX finding of its own beside the sender's.
                  // biome-ignore lint/suspicious/noArrayIndexKey: the order is the server's own
                  <FindingRow key={`${finding.part}-${index}`} finding={finding} />
                ))}
              </ul>
            </SettingsSection>
          </>
        )
      }
    </SettingsPage>
  );
}

function Verdict({
  value,
  checking,
  onAgain,
}: {
  value: DomainCheck;
  checking: boolean;
  onAgain: () => void;
}) {
  const t = useTranslations("settings.emailDomain");
  const format = useFormatter();
  const { domain } = value;
  const [Icon, colour, title] =
    value.protected === null
      ? [CircleHelp, "text-muted-foreground", t("unsure", { domain })]
      : value.protected
        ? [CircleCheck, "text-success", t("protected", { domain })]
        : [CircleAlert, "text-danger", t("unprotected", { domain })];
  return (
    <section className="surface-card flex flex-wrap items-start gap-4 p-5">
      <Icon aria-hidden className={`mt-0.5 size-6 shrink-0 ${colour}`} />
      <div className="grid min-w-0 flex-1 gap-1">
        <h2 role="status" className="break-words font-semibold text-[1.0625rem]">
          {title}
        </h2>
        {value.protected === null ? null : (
          <p className="text-muted-foreground text-sm">
            {value.protected ? t("protectedHint") : t("unprotectedHint")}
          </p>
        )}
        <p className="text-muted-foreground text-xs">
          {[
            value.provider ? t("through", { provider: value.provider }) : null,
            value.checked_at
              ? t("checkedAt", {
                  when: format.dateTime(new Date(value.checked_at), {
                    dateStyle: "medium",
                    timeStyle: "short",
                  }),
                })
              : null,
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
      </div>
      <Button variant="secondary" disabled={checking} onClick={onAgain}>
        {t("again")}
      </Button>
    </section>
  );
}

function FindingRow({ finding }: { finding: Finding }) {
  const t = useTranslations("settings.emailDomain");
  return (
    <li className="grid gap-2 py-4 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-medium text-sm">{t(`parts.${finding.part}`)}</h3>
        <Badge tone={TONES[finding.status]}>{t(`status.${finding.status}`)}</Badge>
      </div>
      <p className="max-w-prose break-words text-sm">{finding.says}</p>
      {finding.found.length > 0 ? (
        <div className="grid gap-1">
          <p className="text-muted-foreground text-xs">{t("now")}</p>
          {finding.found.map((record) => (
            <code
              key={record}
              className="block break-all rounded-md bg-surface-sunken px-3 py-2 text-xs"
            >
              {record}
            </code>
          ))}
        </div>
      ) : null}
      {finding.add.map((record) => (
        <RecordToAdd key={record.name + record.type} record={record} />
      ))}
    </li>
  );
}

function RecordToAdd({ record }: { record: Finding["add"][number] }) {
  const t = useTranslations("settings.emailDomain");
  async function copy() {
    try {
      await navigator.clipboard.writeText(record.value);
      toast.success(t("copied"), {});
    } catch {
      toast.error(t("copyFailed"), {});
    }
  }
  return (
    <div className="flex items-start gap-3 rounded-md border border-separator p-3">
      <dl className="grid min-w-0 flex-1 grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs">
        <dt className="col-span-2 font-medium">{t("add")}</dt>
        {(["name", "type", "value"] as const).map((part) => (
          <div key={part} className="contents">
            <dt className="text-muted-foreground">{t(part)}</dt>
            <dd className="break-all font-mono">{record[part]}</dd>
          </div>
        ))}
      </dl>
      <IconButton
        label={t("copy", { name: record.name })}
        icon={<Copy aria-hidden />}
        onClick={() => void copy()}
      />
    </div>
  );
}

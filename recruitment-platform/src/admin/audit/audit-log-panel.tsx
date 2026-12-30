"use client";

import {
  Badge,
  Button,
  Card,
  CardContent,
  EmptyState,
  Input,
  Label,
  NativeSelect,
  Skeleton,
  TableScroll,
} from "@hirevion/ui";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Download, ScrollText } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { listOrganizations } from "@/admin/api";
import { useAdminProblem } from "@/admin/problems";
import { dayStart } from "@/dashboard/dashboard-figures";
import { Pager } from "@/data/pager";
import { QueryFailed } from "@/data/query-failed";
import { useCursorPage } from "@/data/use-cursor-page";
import { PLATFORM_ORGANIZATION_ID } from "@/platform/organizations/organizations-panel";
import {
  type AuditEntry,
  type AuditQuery,
  type AuditScope,
  auditKeys,
  exportAuditLogs,
  listAuditLogs,
  saveBlob,
  verifyAuditLogs,
} from "./api";

type Draft = {
  action: string;
  actor: string;
  resourceType: string;
  resourceId: string;
  from: string;
  to: string;
};
const EMPTY: Draft = { action: "", actor: "", resourceType: "", resourceId: "", from: "", to: "" };
const PLATFORM = "platform";
const YEAR_MS = 366 * 24 * 3600 * 1000;

/** What's wrong with a window before it's sent: the end before the start, or (for an export)
 * more than a year. */
export function windowProblem(
  query: AuditQuery,
  forExport = false,
): "order" | "tooLong" | "needed" | null {
  const from = query.from ? Date.parse(query.from) : null;
  const to = query.to ? Date.parse(query.to) : null;
  if (from !== null && to !== null && from >= to) return "order";
  if (!forExport) return null;
  if (from === null || to === null) return "needed";
  return to - from > YEAR_MS ? "tooLong" : null;
}

/** The typed filters as the API takes them: days become the instants they start in the reader's
 * time zone, and the end day is included. */
export function toQuery(draft: Draft): AuditQuery {
  return {
    action: draft.action.trim() || undefined,
    actor: draft.actor.trim() || undefined,
    resourceType: draft.resourceType.trim() || undefined,
    resourceId: draft.resourceId.trim() || undefined,
    from: dayStart(draft.from),
    to: dayStart(draft.to, 1),
  };
}

/**
 * The audit-log viewer (D5-4a SP-22; PRD §97; ADR-0059): newest first, filtered by action,
 * actor, resource and days; each entry's details on demand; the chain checked from its first
 * entry; a year at most exported as CSV (audited). The platform picks whose log to read.
 */
export function AuditLogPanel({ platform = false }: { platform?: boolean }) {
  const t = useTranslations("admin.audit");
  const id = useId();
  const problems = useAdminProblem();
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [query, setQuery] = useState<AuditQuery>({});
  const [invalid, setInvalid] = useState(false);
  const [organization, setOrganization] = useState(PLATFORM);
  const scope: AuditScope = !platform
    ? { kind: "organization" }
    : organization === PLATFORM
      ? { kind: "platform" }
      : { kind: "platform", organization };
  const page = useCursorPage(auditKeys.list(scope, query), (cursor) =>
    listAuditLogs(scope, query, cursor),
  );

  const download = useMutation({
    mutationFn: () => exportAuditLogs(scope, query),
    onSuccess: (blob) => saveBlob(blob, "audit-log.csv"),
    onError: problems.show,
  });

  function apply(event: FormEvent) {
    event.preventDefault();
    const next = toQuery(draft);
    const wrong = windowProblem(next) !== null;
    setInvalid(wrong);
    if (!wrong) setQuery(next);
  }

  const field = (name: keyof Draft, type: "text" | "date" = "text") => (
    <div className="grid gap-1">
      <Label htmlFor={`${id}-${name}`}>{t(`filters.${name}`)}</Label>
      <Input
        id={`${id}-${name}`}
        type={type}
        value={draft[name]}
        aria-invalid={type === "date" && invalid ? true : undefined}
        aria-describedby={type === "date" && invalid ? `${id}-order` : undefined}
        onChange={(event) => setDraft({ ...draft, [name]: event.target.value })}
      />
    </div>
  );
  const exportProblem = windowProblem(query, true);

  return (
    <div className="grid gap-6">
      {platform ? <OrganizationPicker value={organization} onChange={setOrganization} /> : null}
      <Card>
        <CardContent className="grid gap-4 pt-6">
          <form method="post" className="grid gap-3 sm:grid-cols-3" onSubmit={apply}>
            {field("action")}
            {field("actor")}
            {field("resourceType")}
            {field("resourceId")}
            {field("from", "date")}
            {field("to", "date")}
            {invalid ? (
              <p id={`${id}-order`} role="alert" className="text-danger text-sm sm:col-span-3">
                {t("orderProblem")}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-2 sm:col-span-3">
              <Button type="submit">{t("apply")}</Button>
              <Button
                type="button"
                variant="ghost"
                onClick={() => {
                  setDraft(EMPTY);
                  setQuery({});
                }}
              >
                {t("clear")}
              </Button>
              <span className="grow" />
              {exportProblem === null ? (
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => download.mutate()}
                  disabled={download.isPending}
                >
                  <Download aria-hidden className="size-4" />
                  {t("export")}
                </Button>
              ) : (
                <span className="text-muted-foreground text-xs">
                  {exportProblem === "tooLong" ? t("exportTooLong") : t("exportHint")}
                </span>
              )}
            </div>
          </form>
        </CardContent>
      </Card>
      {/* A new key per log: a check of one log is never shown under another. */}
      <ChainCheck key={JSON.stringify(scope)} scope={scope} />
      {page.error ? (
        <QueryFailed onRetry={page.refetch} />
      ) : page.isLoading ? (
        <Skeleton className="h-64 w-full" />
      ) : page.rows.length === 0 ? (
        <EmptyState icon={<ScrollText />} title={t("emptyTitle")} description={t("emptyHint")} />
      ) : (
        <EntriesTable entries={page.rows} />
      )}
      <Pager
        hasPrevious={page.hasPrevious}
        hasNext={page.hasNext}
        onPrevious={page.previousPage}
        onNext={page.nextPage}
      />
    </div>
  );
}

function OrganizationPicker({
  value,
  onChange,
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  const t = useTranslations("admin.audit");
  const id = useId();
  // Searched on the server, so every organisation can be reached however many there are.
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const [chosen, setChosen] = useState<{ value: string; label: string } | null>(null);
  const organizations = useQuery({
    queryKey: ["platform", "organizations", "audit-picker", q],
    queryFn: () => listOrganizations({ ...(q ? { q } : {}), limit: 100 }),
  });
  const found = (organizations.data?.items ?? [])
    .filter((organization) => organization.id !== PLATFORM_ORGANIZATION_ID)
    .map((organization) => ({ value: organization.id, label: organization.name }));
  const options = [
    { value: PLATFORM, label: t("platformLog") },
    ...(chosen && !found.some((option) => option.value === chosen.value) ? [chosen] : []),
    ...found,
  ];
  return (
    <div className="flex flex-wrap items-end gap-3">
      <form
        method="post"
        className="grid min-w-56 gap-1"
        onSubmit={(event) => {
          event.preventDefault();
          setQ(search.trim());
        }}
      >
        <Label htmlFor={`${id}-search`}>{t("findOrganization")}</Label>
        <Input
          id={`${id}-search`}
          type="search"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
      </form>
      <div className="grid min-w-56 gap-1">
        <Label htmlFor={`${id}-organization`}>{t("whose")}</Label>
        <NativeSelect
          id={`${id}-organization`}
          value={value}
          onChange={(event) => {
            setChosen(options.find((option) => option.value === event.target.value) ?? null);
            onChange(event.target.value);
          }}
          options={options}
        />
      </div>
    </div>
  );
}

function ChainCheck({ scope }: { scope: AuditScope }) {
  const t = useTranslations("admin.audit");
  const format = useFormatter();
  const problems = useAdminProblem();
  const check = useMutation({ mutationFn: () => verifyAuditLogs(scope), onError: problems.show });
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button variant="secondary" onClick={() => check.mutate()} disabled={check.isPending}>
        {t("verify")}
      </Button>
      <p role="status" className="text-sm">
        {check.data === undefined ? null : check.data.ok ? (
          <Badge tone="success">{t("intact", { count: format.number(check.data.checked) })}</Badge>
        ) : (
          <Badge tone="danger">
            {t("broken", { seq: format.number(check.data.first_bad_seq ?? 0) })}
          </Badge>
        )}
      </p>
    </div>
  );
}

function EntriesTable({ entries }: { entries: readonly AuditEntry[] }) {
  const t = useTranslations("admin.audit");
  const format = useFormatter();
  const who = (entry: AuditEntry) => {
    if (entry.via_platform) return t("actors.platform");
    if (entry.actor_name) return entry.actor_name;
    switch (entry.actor_type) {
      case "candidate":
      case "system":
      case "agent":
      case "scim":
        return t(`actors.${entry.actor_type}`);
      default:
        return t("actors.unknown");
    }
  };
  return (
    <TableScroll label={t("caption")}>
      <table className="w-full text-sm">
        <caption className="sr-only">{t("caption")}</caption>
        <thead>
          <tr className="text-left text-muted-foreground">
            {(["when", "who", "action", "resource", "details"] as const).map((column) => (
              <th key={column} scope="col" className="py-2 pr-3 font-medium">
                {t(`columns.${column}`)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {entries.map((entry) => (
            <tr key={entry.id} className="border-border/60 border-t align-top">
              <td className="whitespace-nowrap py-2 pr-3 tabular-nums">
                {format.dateTime(new Date(entry.occurred_at), {
                  dateStyle: "medium",
                  timeStyle: "medium",
                })}
              </td>
              <td className="py-2 pr-3">
                <span className="block">{who(entry)}</span>
                {entry.ip ? (
                  <span className="block font-mono text-muted-foreground text-xs">{entry.ip}</span>
                ) : null}
              </td>
              <th scope="row" className="py-2 pr-3 text-left font-mono font-normal text-xs">
                {entry.action}
              </th>
              <td className="py-2 pr-3 font-mono text-xs">
                {entry.resource_id
                  ? t("resource", { type: entry.resource_type, id: entry.resource_id })
                  : entry.resource_type}
              </td>
              <td className="py-2">
                <details>
                  <summary className="cursor-pointer text-accent text-xs">
                    {t("show", { seq: entry.seq })}
                  </summary>
                  <pre className="mt-2 max-w-md overflow-x-auto whitespace-pre-wrap break-all rounded-md bg-surface-sunken p-2 text-xs">
                    {JSON.stringify(entry.details, null, 2)}
                  </pre>
                </details>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  );
}

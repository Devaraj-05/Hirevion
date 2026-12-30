"use client";

import { isApiProblem } from "@hirevion/api-client";
import {
  Badge,
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  EmptyState,
  IconButton,
  Input,
  Label,
  NativeSelect,
  Sheet,
  SheetContent,
  Skeleton,
  toast,
} from "@hirevion/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Ellipsis, UserPlus, Users } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import { type FormEvent, useId, useRef, useState } from "react";
import { inviteUser, listRoles } from "@/admin/api";
import { useAdminProblem } from "@/admin/problems";
import { keys as adminKeys } from "@/admin/queries";
import { useStepUp } from "@/admin/step-up";
import { fieldErrors } from "@/data/problems";
import { QueryFailed } from "@/data/query-failed";
import { useListPage, useUrlPageAddress } from "@/data/use-list-page";
import { useUrlTableState } from "@/data/use-url-table-state";
import { resolveLocale } from "@/i18n/locales";
import { Figures } from "@/ui/figures";
import { type GroupedColumn, GroupedTable } from "@/ui/grouped-table";
import { PageControls } from "@/ui/page-controls";
import { actionsFor, STATUS_TONES, useRecruiterActions } from "./actions";
import {
  listRecruiters,
  type Me,
  RECRUITER_STATUSES,
  type Recruiter,
  type RecruiterSort,
  type RecruiterStatus,
  recruiterKeys,
} from "./api";

const FILTERS = ["status", "q"] as const;
const ANY = "";
/** The headings that sort, by column, with the order each asks the API for. */
const SORTS: Record<string, { sort: RecruiterSort; desc: boolean }> = {
  recruiter: { sort: "name", desc: false },
  awaiting: { sort: "awaiting_decision", desc: true },
  active: { sort: "last_active", desc: true },
};
const INVITE = "invite";

/** The invite sheet is in the address (`?invite=1`), so the header's button opens it. */
function useInviteSheet() {
  const search = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();
  function go(open: boolean) {
    const params = new URLSearchParams(search.toString());
    if (open) params.set(INVITE, "1");
    else params.delete(INVITE);
    const query = params.toString();
    router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false });
  }
  return { isOpen: search.get(INVITE) === "1", open: () => go(true), close: () => go(false) };
}

export function InviteRecruiterButton() {
  const t = useTranslations("recruiters.invite");
  const sheet = useInviteSheet();
  return (
    <Button onClick={sheet.open}>
      <UserPlus className="size-4" aria-hidden />
      {t("action")}
    </Button>
  );
}

/** When a recruiter last used the web app, or "Never". */
export function LastActive({ at }: { at: string | null }) {
  const t = useTranslations("recruiters");
  const format = useFormatter();
  return at ? (
    <time dateTime={at}>{format.dateTime(new Date(at), { dateStyle: "medium" })}</time>
  ) : (
    <span className="text-muted-foreground">{t("never")}</span>
  );
}

/** How many decisions wait on a recruiter's jobs: marked while somebody waits. */
function AwaitingDecision({ count }: { count: number }) {
  const format = useFormatter();
  return count > 0 ? (
    <Badge tone="warning" data-testid="awaiting-decision" className="tabular-nums">
      {format.number(count)}
    </Badge>
  ) : (
    <span data-testid="awaiting-decision" className="px-2 text-muted-foreground tabular-nums">
      {format.number(count)}
    </span>
  );
}

/**
 * The admin's Recruiters page (C8-28): the organisation's figures, then every recruiter with
 * their status, the work on the jobs they own and when they were last active. Whoever needs the
 * admin comes first (C9-12): active recruiters, most decisions waiting first; three headings
 * sort another way. A row opens the recruiter; its menu resends an invitation, hands the jobs to
 * someone else, deactivates or reactivates. The search, the status and the order are in the
 * address. `me` is the reader if they may manage jobs, null otherwise.
 */
export function RecruitersOverview({ me }: { me: Me | null }) {
  const t = useTranslations("recruiters");
  const format = useFormatter();
  const { filters, sorting, setFilters, setSorting } = useUrlTableState(FILTERS);
  const [search, setSearch] = useState(filters.q ?? "");
  const actions = useRecruiterActions(me);
  // An order the page doesn't know is its own order.
  const [sorted] = Object.entries(SORTS).find(([, one]) => one.sort === sorting[0]?.id) ?? [];
  const query = {
    status: (filters.status || undefined) as RecruiterStatus | undefined,
    q: filters.q || undefined,
    sort: (sorted && SORTS[sorted]?.sort) || ("attention" as const),
  };
  const page = useListPage(
    [...recruiterKeys.list, query],
    (cursor, limit) => listRecruiters({ ...query, cursor, limit }),
    { address: useUrlPageAddress() },
  );
  const totals = page.page?.totals;
  const filtered = Boolean(query.status || query.q);

  function submitSearch(event: FormEvent) {
    event.preventDefault();
    setFilters({ ...filters, q: search.trim() });
  }

  /** Sorts by the heading, or back to the page's own order if it already is. */
  function sortBy(id: string) {
    const next = SORTS[id];
    setSorting(next && id !== sorted ? [{ id: next.sort, desc: next.desc }] : []);
  }

  const columns: GroupedColumn<Recruiter>[] = [
    {
      id: "recruiter",
      header: t("table.recruiter"),
      sort: "asc",
      // The names take whatever the other columns leave, so they are the last to be cut.
      className: "w-full",
      cell: (row) => (
        <div className="grid min-w-36 gap-0.5">
          <Link
            href={`/recruiters/${encodeURIComponent(row.id)}`}
            className="truncate font-medium hover:underline focus-visible:underline"
            title={row.name}
          >
            {row.name}
          </Link>
          <span className="truncate text-muted-foreground text-xs" title={row.email}>
            {row.email}
          </span>
        </div>
      ),
    },
    {
      id: "status",
      header: t("table.status"),
      className: "w-28",
      cell: (row) => <Badge tone={STATUS_TONES[row.status]}>{t(`statuses.${row.status}`)}</Badge>,
    },
    {
      id: "jobs",
      header: t("table.jobs"),
      className: "whitespace-nowrap tabular-nums",
      cell: (row) => t("table.openOf", { open: row.open_jobs, total: row.jobs }),
    },
    {
      id: "resumes",
      header: t("table.resumes"),
      align: "end",
      // The figures above carry the totals, and a recruiter's page has theirs: narrower windows
      // keep the names, what waits and the row's menu.
      className: "hidden tabular-nums 2xl:table-cell",
      cell: (row) => format.number(row.resumes),
    },
    {
      id: "ranked",
      header: t("table.ranked"),
      align: "end",
      className: "hidden tabular-nums 2xl:table-cell",
      cell: (row) => format.number(row.ranked),
    },
    {
      id: "interviews",
      header: t("table.interviews"),
      className: "hidden whitespace-nowrap tabular-nums xl:table-cell",
      cell: (row) => t("table.heldOf", { held: row.completed, total: row.interviews }),
    },
    {
      id: "awaiting",
      header: t("table.awaiting"),
      sort: "desc",
      className: "whitespace-nowrap",
      cell: (row) => <AwaitingDecision count={row.awaiting_decision} />,
    },
    {
      id: "results",
      header: t("table.results"),
      className: "hidden whitespace-nowrap tabular-nums xl:table-cell",
      cell: (row) => t("table.resultsCell", { selected: row.selected, rejected: row.rejected }),
    },
    {
      id: "active",
      header: t("table.lastActive"),
      sort: "desc",
      className: "whitespace-nowrap",
      cell: (row) => <LastActive at={row.last_active_at} />,
    },
    {
      id: "menu",
      header: <span className="sr-only">{t("table.actions")}</span>,
      align: "end",
      className: "w-12",
      cell: (row) => (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <IconButton
              label={t("table.actionsFor", { name: row.name })}
              icon={<Ellipsis aria-hidden />}
            />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            {actionsFor(row, me).map((action) => (
              <DropdownMenuItem key={action} onSelect={() => actions.run(action, row)}>
                {t(`actions.${action}`)}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      ),
    },
  ];

  return (
    <div className="grid gap-6">
      {totals ? (
        <Figures
          label={t("figures.label")}
          items={[
            { key: "recruiters", label: t("figures.recruiters"), value: totals.recruiters },
            { key: "open", label: t("figures.openJobs"), value: totals.open_jobs },
            { key: "resumes", label: t("figures.resumes"), value: totals.resumes },
            { key: "held", label: t("figures.held"), value: totals.completed },
            {
              key: "awaiting",
              label: t("figures.awaiting"),
              value: totals.awaiting_decision,
            },
            { key: "selected", label: t("figures.selected"), value: totals.selected },
          ]}
        />
      ) : page.isLoading ? (
        <Skeleton className="h-[4.5rem] w-full rounded-2xl" />
      ) : null}
      <div className="grid gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <form method="post" onSubmit={submitSearch} className="min-w-56 max-w-md flex-1">
            <Input
              type="search"
              aria-label={t("search")}
              placeholder={t("search")}
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </form>
          <NativeSelect
            aria-label={t("table.status")}
            className="w-44"
            value={filters.status ?? ANY}
            onChange={(event) => setFilters({ ...filters, status: event.target.value })}
            options={[
              { value: ANY, label: t("anyStatus") },
              ...RECRUITER_STATUSES.map((status) => ({
                value: status,
                label: t(`statuses.${status}`),
              })),
            ]}
          />
          {sorted ? null : <p className="text-muted-foreground text-sm sm:ms-auto">{t("order")}</p>}
        </div>
        {page.error && page.rows.length === 0 ? (
          <QueryFailed onRetry={page.refetch} />
        ) : (
          <GroupedTable
            caption={t("table.caption")}
            columns={columns}
            rows={page.rows}
            getRowId={(row) => row.id}
            loading={page.isLoading}
            sorted={sorted}
            onSort={sortBy}
            empty={
              <EmptyState
                className="border-0 py-6"
                icon={<Users />}
                title={filtered ? t("noMatchTitle") : t("emptyTitle")}
                description={filtered ? t("noMatchHint") : t("emptyHint")}
              />
            }
            footer={<PageControls {...page.controls} />}
          />
        )}
      </div>
      {actions.dialog}
      <InviteSheet />
    </div>
  );
}

/** Invites a recruiter: a name and a work email; the role is Recruiter, so they see only
 * their own jobs (C8-23). The email carries the link that sets their password. */
function InviteSheet() {
  const t = useTranslations("recruiters.invite");
  // They read the emails in the admin's language until they choose their own.
  const locale = resolveLocale(useLocale());
  const sheet = useInviteSheet();
  const withStepUp = useStepUp();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const nameId = useId();
  const emailId = useId();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [errors, setErrors] = useState<{ name?: string; email?: string }>({});
  const [sending, setSending] = useState(false);
  // One key per invitation, reused if it's retried (ADR-0010 idempotency).
  const key = useRef(crypto.randomUUID());
  const roles = useQuery({ queryKey: adminKeys.roles, queryFn: listRoles, enabled: sheet.isOpen });
  const recruiterRole = roles.data?.find((role) => role.key === "recruiter");

  function close() {
    setName("");
    setEmail("");
    setErrors({});
    key.current = crypto.randomUUID();
    sheet.close();
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const given = { name: name.trim(), email: email.trim() };
    const missing = {
      ...(given.name ? {} : { name: t("nameRequired") }),
      ...(given.email ? {} : { email: t("emailRequired") }),
    };
    setErrors(missing);
    if (Object.keys(missing).length > 0 || !recruiterRole) return;
    setSending(true);
    try {
      await withStepUp(() =>
        inviteUser({ ...given, locale, role_ids: [recruiterRole.id] }, key.current),
      );
    } catch (error) {
      // A refusal about a field (an address already in use, say) goes under that field.
      const fields = isApiProblem(error) ? fieldErrors(error) : {};
      const message = problems.message(error);
      if (fields.name || fields.email) {
        setErrors({
          ...(fields.name ? { name: message ?? fields.name } : {}),
          ...(fields.email ? { email: message ?? fields.email } : {}),
        });
      } else {
        problems.show(error);
      }
      return;
    } finally {
      setSending(false);
    }
    toast.success(t("sent", { email: given.email }), {});
    void queryClient.invalidateQueries({ queryKey: recruiterKeys.all });
    close();
  }

  return (
    <Sheet open={sheet.isOpen} onOpenChange={(open) => (open ? undefined : close())}>
      <SheetContent title={t("title")} description={t("description")} closeLabel={t("close")}>
        <form method="post" noValidate onSubmit={submit} className="grid gap-4">
          <div className="grid gap-1.5">
            <Label htmlFor={nameId}>{t("name")}</Label>
            <Input
              id={nameId}
              autoComplete="off"
              value={name}
              aria-invalid={errors.name ? true : undefined}
              aria-describedby={errors.name ? `${nameId}-error` : undefined}
              onChange={(event) => setName(event.target.value)}
            />
            {errors.name ? (
              <p id={`${nameId}-error`} className="text-danger text-sm">
                {errors.name}
              </p>
            ) : null}
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={emailId}>{t("email")}</Label>
            <Input
              id={emailId}
              type="email"
              autoComplete="off"
              value={email}
              aria-invalid={errors.email ? true : undefined}
              aria-describedby={errors.email ? `${emailId}-error` : undefined}
              onChange={(event) => setEmail(event.target.value)}
            />
            {errors.email ? (
              <p id={`${emailId}-error`} className="text-danger text-sm">
                {errors.email}
              </p>
            ) : null}
          </div>
          <p className="text-muted-foreground text-sm">{t("scope")}</p>
          {roles.isError ? (
            <p role="alert" className="text-danger text-sm">
              {t("rolesFailed")}
            </p>
          ) : null}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={close}>
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={sending || !recruiterRole}>
              {t("send")}
            </Button>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  );
}

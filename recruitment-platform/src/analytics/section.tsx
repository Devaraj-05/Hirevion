"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@hirevion/ui";
import { Download } from "lucide-react";
import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { type ExportTable, exportHref } from "./api";

/** A card of the Analytics page: its title, what it says and, for who may export, its CSV. */
export function Section({
  title,
  lead,
  table,
  query,
  children,
  className,
}: {
  title: string;
  lead?: ReactNode;
  table?: ExportTable;
  query: Record<string, string | undefined> | null;
  children: ReactNode;
  className?: string;
}) {
  const t = useTranslations("analytics");
  return (
    <Card className={className}>
      <CardHeader className="grid-cols-[1fr_auto] items-start gap-3">
        <div className="grid gap-1">
          <CardTitle>{title}</CardTitle>
          {lead ? <p className="text-muted-foreground text-sm">{lead}</p> : null}
        </div>
        {table && query ? (
          <a
            href={exportHref(table, query)}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1.5 font-medium text-accent text-sm hover:bg-accent-subtle focus-visible:outline-2 focus-visible:outline-ring"
            download
          >
            <Download aria-hidden className="size-4" />
            {t("export")}
            <span className="sr-only">{t("exportOf", { name: title })}</span>
          </a>
        ) : null}
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}

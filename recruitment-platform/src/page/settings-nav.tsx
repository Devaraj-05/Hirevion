"use client";

import { cn } from "@hirevion/ui";
import { ChevronDown } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useId } from "react";
import { useMayLeave } from "@/settings/leave-guard";

export interface SettingsNavGroup {
  key: string;
  label: string;
  pages: { path: string; title: string }[];
}

/** The settings' pages by part: a list beside the page, or one menu where there's no room. */
export function SettingsNav({
  label,
  groups,
  current,
}: {
  label: string;
  groups: readonly SettingsNavGroup[];
  current: string;
}) {
  const router = useRouter();
  const mayLeave = useMayLeave();
  const id = useId();
  return (
    <nav aria-label={label} className="min-w-0">
      <div className="relative lg:hidden">
        <select
          aria-label={label}
          value={current}
          onChange={(event) => {
            const to = event.target.value;
            mayLeave(() => router.push(to));
          }}
          className="h-9 w-full appearance-none rounded-md border border-input bg-surface pr-8 pl-3 text-foreground text-sm"
        >
          {groups.map((group) => (
            <optgroup key={group.key} label={group.label}>
              {group.pages.map((page) => (
                <option key={page.path} value={page.path}>
                  {page.title}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
        <ChevronDown
          className="pointer-events-none absolute top-1/2 right-2.5 size-4 -translate-y-1/2 opacity-60"
          aria-hidden
        />
      </div>
      <div className="hidden gap-5 lg:grid">
        {groups.map((group) => (
          <div key={group.key} className="grid gap-1">
            <p id={`${id}-${group.key}`} className="px-3 text-muted-foreground text-xs">
              {group.label}
            </p>
            <ul aria-labelledby={`${id}-${group.key}`} className="grid gap-0.5">
              {group.pages.map((page) => (
                <li key={page.path}>
                  <Link
                    href={page.path}
                    aria-current={page.path === current ? "page" : undefined}
                    className={cn(
                      "flex h-9 items-center rounded-md px-3 text-sm transition-colors",
                      page.path === current
                        ? "bg-surface-sunken font-medium"
                        : "text-foreground/80 hover:bg-surface-sunken/60 hover:text-foreground",
                    )}
                  >
                    {page.title}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </nav>
  );
}

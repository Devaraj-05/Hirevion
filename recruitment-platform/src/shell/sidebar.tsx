"use client";

import { cn } from "@hirevion/ui";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTranslations } from "next-intl";
import type { Session } from "@/auth/permissions";
import { SECTION_ICONS } from "./icons";
import { isActive, navRoutes } from "./nav";

interface SidebarProps {
  session: Session;
  onNavigate?: () => void;
}

/** The app's pages, as a Mac sidebar lists them: an accent icon, the name, a soft selection. */
export function Sidebar({ session, onNavigate }: SidebarProps) {
  const pathname = usePathname();
  const t = useTranslations("shell");
  const titles = useTranslations("routes");
  return (
    <nav aria-label={t("navigation")}>
      <ul className="flex flex-col gap-0.5">
        {navRoutes(session).map((route) => {
          const Icon = SECTION_ICONS[route.section];
          const active = isActive(pathname, route.path);
          return (
            <li key={route.path}>
              <Link
                href={route.path}
                aria-current={active ? "page" : undefined}
                {...(onNavigate ? { onClick: onNavigate } : {})}
                className={cn(
                  "flex h-9 items-center gap-2.5 rounded-lg px-2.5 text-[0.9375rem] text-foreground transition-colors duration-150 hover:bg-sidebar-selected",
                  active && "bg-sidebar-selected font-medium",
                )}
              >
                <Icon
                  className="size-[1.125rem] shrink-0 text-accent"
                  strokeWidth={1.75}
                  aria-hidden
                />
                <span className="truncate">{titles(route.titleKey)}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

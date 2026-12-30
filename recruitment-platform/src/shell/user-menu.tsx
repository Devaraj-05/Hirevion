"use client";

import {
  Avatar,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  type ThemePreference,
  useTheme,
} from "@hirevion/ui";
import { ChevronsUpDown, CircleUser, Keyboard, LogOut } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { useId, useTransition } from "react";
import { signOutOfApi } from "@/auth/api";
import { signInAsDevRole, signOut } from "@/auth/dev-actions";
import { can, isRole, ROLES, type Session } from "@/auth/permissions";
import { LOCALES } from "@/i18n/locales";
import { useSetLocale } from "@/i18n/use-set-locale";

const THEMES: readonly ThemePreference[] = ["light", "dark", "system"];

interface UserMenuProps {
  session: Session;
  /** Offer the development role switcher (HV_WEB_DEV_TOOLS). */
  devTools: boolean;
  /** Shows the list of keyboard shortcuts. */
  onShortcuts: () => void;
}

export function UserMenu({ session, devTools, onShortcuts }: UserMenuProps) {
  const t = useTranslations("shell.account");
  const languages = useTranslations("shell.languages");
  const roles = useTranslations("roles");
  const locale = useLocale();
  const setLocale = useSetLocale();
  const { preference, setPreference } = useTheme();
  const pathname = usePathname();
  const [, startTransition] = useTransition();
  const ids = { theme: useId(), language: useId(), role: useId() };

  function switchRole(role: string) {
    if (!isRole(role)) return;
    const form = new FormData();
    form.set("role", role);
    form.set("next", pathname);
    startTransition(async () => {
      await signInAsDevRole(form);
    });
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className="flex w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-left transition-colors duration-150 hover:bg-sidebar-selected data-[state=open]:bg-sidebar-selected"
        >
          <span className="sr-only">{t("menu")}</span>
          <Avatar name={session.user.name} className="size-7" />
          <span className="grid min-w-0 flex-1 leading-tight">
            <span className="truncate font-medium text-sm">{session.user.name}</span>
            <span className="truncate text-muted-foreground text-xs">
              {session.organization?.name ?? t("allOrganizations")}
            </span>
          </span>
          <ChevronsUpDown className="size-4 shrink-0 text-muted-foreground" aria-hidden />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent side="top" align="start" className="w-64">
        <DropdownMenuLabel className="flex flex-col gap-0.5 font-normal text-sm">
          <span className="font-medium text-foreground">{session.user.name}</span>
          <span>{session.user.email}</span>
          <span>{session.organization?.name ?? t("allOrganizations")}</span>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuLabel id={ids.theme}>{t("theme")}</DropdownMenuLabel>
        <DropdownMenuRadioGroup
          aria-labelledby={ids.theme}
          value={preference}
          onValueChange={(value) => {
            const choice = THEMES.find((theme) => theme === value);
            if (choice) setPreference(choice);
          }}
        >
          {THEMES.map((theme) => (
            <DropdownMenuRadioItem key={theme} value={theme}>
              {t(theme)}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
        <DropdownMenuSeparator />
        <DropdownMenuLabel id={ids.language}>{t("language")}</DropdownMenuLabel>
        <DropdownMenuRadioGroup
          aria-labelledby={ids.language}
          value={locale}
          onValueChange={setLocale}
        >
          {LOCALES.map((option) => (
            <DropdownMenuRadioItem key={option} value={option} lang={option}>
              {languages(option)}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
        {devTools ? (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuLabel id={ids.role}>{t("switchRole")}</DropdownMenuLabel>
            <DropdownMenuRadioGroup
              aria-labelledby={ids.role}
              value={session.roles[0] ?? ""}
              onValueChange={switchRole}
            >
              {ROLES.map((role) => (
                <DropdownMenuRadioItem key={role} value={role}>
                  {roles(role)}
                </DropdownMenuRadioItem>
              ))}
            </DropdownMenuRadioGroup>
          </>
        ) : null}
        <DropdownMenuSeparator />
        {can(session, "account.manage") ? (
          <DropdownMenuItem asChild>
            <Link href="/account">
              <CircleUser aria-hidden />
              {t("accountPage")}
            </Link>
          </DropdownMenuItem>
        ) : null}
        <DropdownMenuItem onSelect={onShortcuts}>
          <Keyboard aria-hidden />
          {t("shortcuts")}
        </DropdownMenuItem>
        <DropdownMenuItem
          onSelect={() =>
            startTransition(async () => {
              // A real session ends at the API; the development role is cleared either way.
              if (session.source === "api") await signOutOfApi();
              await signOut();
            })
          }
        >
          <LogOut aria-hidden />
          {t("signOut")}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

import type { ReactNode } from "react";
import { requireSession } from "@/auth/server";
import { devToolsEnabled } from "@/config/environment";
import { AppShell } from "./app-shell";

/** The signed-in frame: the session's navigation around the page. */
export async function ShellFrame({ children }: { children: ReactNode }) {
  const session = await requireSession();
  return (
    <AppShell session={session} devTools={devToolsEnabled()}>
      {children}
    </AppShell>
  );
}

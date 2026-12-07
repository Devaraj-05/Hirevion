import type { ReactNode } from "react";
import { StepUpProvider } from "@/admin/step-up";
import { getSession } from "@/auth/server";
import { ShellFrame } from "@/shell/shell-frame";

export default async function ShellLayout({ children }: { children: ReactNode }) {
  // The frame redirects when nobody is signed in; the session is cached for the request.
  const session = await getSession();
  return (
    <ShellFrame>
      <StepUpProvider methods={session?.signIn}>{children}</StepUpProvider>
    </ShellFrame>
  );
}

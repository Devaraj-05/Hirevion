import { getCurrentWindow } from "@tauri-apps/api/window";
import { Component, type ErrorInfo, type ReactNode } from "react";
import { commands } from "../native/commands";
import { describeError } from "../native/crash";
import { Button, Panel } from "./kit";

/**
 * The app's last line (2026-11-26): a screen that throws while rendering used to leave a blank
 * window. This shows a way out instead, reports the error like any other, and never depends on
 * the app's state or translations (it sits above them; both locales are English).
 */
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  override state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  override componentDidCatch(error: unknown, info: ErrorInfo) {
    const report = describeError("error", error);
    const stack = [report.stack, info.componentStack].filter(Boolean).join("\n");
    commands.crashReport({ ...report, stack: stack || null }).catch(() => undefined);
  }

  override render() {
    if (!this.state.failed) return this.props.children;
    return (
      <main className="grid min-h-dvh place-items-center bg-background p-6">
        <Panel className="grid max-w-md gap-4 p-7" role="alert">
          <h1 className="font-semibold text-[1.35rem] leading-tight">
            This screen stopped working
          </h1>
          <p className="text-muted-foreground">
            Reload to carry on where you were. If you were in your interview, you can rejoin it once
            within two minutes.
          </p>
          <div className="flex gap-3">
            <Button onClick={() => window.location.reload()}>Reload</Button>
            <Button variant="secondary" onClick={() => void getCurrentWindow().destroy()}>
              Close app
            </Button>
          </div>
        </Panel>
      </main>
    );
  }
}

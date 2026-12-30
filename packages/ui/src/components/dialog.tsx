"use client";

import { X } from "lucide-react";
import { Dialog as DialogPrimitive } from "radix-ui";
import { type ComponentProps, type ReactNode, useState } from "react";
import { cn } from "../lib/cn";

export const Dialog = DialogPrimitive.Root;
export const DialogTrigger = DialogPrimitive.Trigger;
export const DialogClose = DialogPrimitive.Close;

interface PanelProps extends Omit<ComponentProps<typeof DialogPrimitive.Content>, "title"> {
  title: string;
  description?: string;
  /** The close button's accessible name. */
  closeLabel: string;
  footer?: ReactNode;
}

function Header({ title, description }: { title: string; description?: string | undefined }) {
  return (
    <div className="grid gap-1">
      <DialogPrimitive.Title className="text-base font-semibold text-foreground">
        {title}
      </DialogPrimitive.Title>
      {description ? (
        <DialogPrimitive.Description className="text-sm text-muted-foreground">
          {description}
        </DialogPrimitive.Description>
      ) : null}
    </div>
  );
}

function CloseButton({ label }: { label: string }) {
  return (
    <DialogPrimitive.Close
      aria-label={label}
      className="absolute top-3 right-3 rounded-sm p-1 text-muted-foreground hover:text-foreground"
    >
      <X className="size-4" aria-hidden />
    </DialogPrimitive.Close>
  );
}

/** What had the keyboard's focus when a dialog opened: for a menu's item, which is gone by the
 * time the dialog closes, the button that opened the menu. */
function whatOpenedIt(): HTMLElement | null {
  if (typeof document === "undefined") return null;
  const active = document.activeElement;
  const menu = active?.closest('[role="menu"]')?.getAttribute("aria-labelledby");
  const opener = menu ? document.getElementById(menu) : active;
  return opener instanceof HTMLElement && opener !== document.body ? opener : null;
}

/** Radix's panel, which also gives the focus back when no `DialogTrigger` opened it (most dialogs
 * here open from a button's own state): to what had it before, or to the page's content when that
 * is gone, as after deleting a row (WCAG 2.4.3). */
function Panel({ onCloseAutoFocus, ...props }: ComponentProps<typeof DialogPrimitive.Content>) {
  // Read while the panel renders for the first time, before anything in it takes the focus.
  const [opener] = useState(whatOpenedIt);
  return (
    <DialogPrimitive.Content
      onCloseAutoFocus={(event) => {
        onCloseAutoFocus?.(event);
        if (event.defaultPrevented) return;
        const next = opener?.isConnected
          ? opener
          : document.querySelector<HTMLElement>("main[tabindex]");
        if (!next) return;
        event.preventDefault();
        next.focus({ preventScroll: next !== opener });
      }}
      {...props}
    />
  );
}

const overlay = "fixed inset-0 z-40 bg-overlay";

/** A centred modal; it always has a title (and usually a description) for screen readers. */
export function DialogContent({
  title,
  description,
  closeLabel,
  footer,
  className,
  children,
  ...props
}: PanelProps) {
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay className={overlay} />
      <Panel
        className={cn(
          // A dialog taller than the window scrolls inside it, so its actions stay reachable.
          "fixed top-1/2 left-1/2 z-50 grid max-h-[calc(100dvh-2rem)] w-[min(32rem,calc(100vw-2rem))] -translate-x-1/2 -translate-y-1/2 gap-4 overflow-y-auto overscroll-contain rounded-lg border border-border bg-surface p-6 shadow-md",
          className,
        )}
        {...(description ? {} : { "aria-describedby": undefined })}
        {...props}
      >
        <Header title={title} description={description} />
        {children}
        {footer ? <div className="flex justify-end gap-2">{footer}</div> : null}
        <CloseButton label={closeLabel} />
      </Panel>
    </DialogPrimitive.Portal>
  );
}

export const Sheet = DialogPrimitive.Root;
export const SheetTrigger = DialogPrimitive.Trigger;

/** A panel that slides over the page from the right (e.g. notifications). */
export function SheetContent({
  title,
  description,
  closeLabel,
  footer,
  className,
  children,
  ...props
}: PanelProps) {
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay className={overlay} />
      <Panel
        className={cn(
          "fixed inset-y-0 right-0 z-50 flex w-[min(24rem,100vw)] flex-col gap-4 border-l border-border bg-surface p-6 shadow-md",
          className,
        )}
        {...(description ? {} : { "aria-describedby": undefined })}
        {...props}
      >
        <Header title={title} description={description} />
        <div className="flex-1 overflow-y-auto">{children}</div>
        {footer ? <div className="flex justify-end gap-2">{footer}</div> : null}
        <CloseButton label={closeLabel} />
      </Panel>
    </DialogPrimitive.Portal>
  );
}

import { cn, Button as KitButton } from "@hirevion/ui";
import type { ComponentProps, ReactNode } from "react";
import { Icon, type IconName } from "./icons";

/**
 * The candidate app's shared pieces (ADR-0104): the design system's components with this app's
 * shape. Flat, hairline edges, 4 px corners on what can be pressed and 6 px on panels.
 */

type Tone = "success" | "warning" | "danger" | "accent";

const SIZES = {
  sm: "h-8 px-3 text-[0.9rem]",
  md: "h-10 px-4 text-[0.95rem]",
  lg: "h-11 px-6 text-base",
} as const;
const VARIANTS = {
  primary: "",
  secondary: "border-input",
  quiet: "text-accent hover:bg-accent-subtle",
  danger: "",
  /** Ends something, but isn't the last word on it: the solid red is in the confirmation. */
  "danger-outline":
    "border border-danger/60 bg-surface text-danger hover:border-danger hover:bg-danger-subtle",
} as const;

/** Plainly grey, not a washed-out version of itself: a pale blue button still looks pressable. */
const DISABLED =
  "disabled:border-transparent disabled:bg-surface-sunken disabled:text-muted-foreground disabled:opacity-100";

export function Button({
  variant = "primary",
  size = "md",
  className,
  ...props
}: Omit<ComponentProps<typeof KitButton>, "variant" | "size"> & {
  variant?: keyof typeof VARIANTS;
  size?: keyof typeof SIZES;
}) {
  const kit = variant === "quiet" || variant === "danger-outline" ? "ghost" : variant;
  return (
    <KitButton
      variant={kit}
      className={cn("rounded-[4px]", DISABLED, SIZES[size], VARIANTS[variant], className)}
      {...props}
    />
  );
}

/** Text that acts, inside a sentence or under a field. */
export function TextButton({ className, ...props }: ComponentProps<"button">) {
  return (
    <button
      type="button"
      className={cn(
        "w-fit rounded-[2px] text-left text-[0.93rem] text-accent underline decoration-accent/40 underline-offset-[3px] hover:decoration-accent",
        className,
      )}
      {...props}
    />
  );
}

/** A surface that groups one task. */
export function Panel({ className, ...props }: ComponentProps<"div">) {
  return (
    <div className={cn("rounded-[6px] border border-border bg-surface", className)} {...props} />
  );
}

/** A screen's heading and its one line of guidance. */
export function ScreenTitle({
  id,
  title,
  lead,
  className,
}: {
  id?: string;
  title: ReactNode;
  lead?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("grid gap-1.5", className)}>
      <h1 id={id} className="font-semibold text-[1.6rem] leading-tight tracking-[-0.01em]">
        {title}
      </h1>
      {lead ? <p className="max-w-[62ch] text-muted-foreground">{lead}</p> : null}
    </div>
  );
}

const TONES: Record<Tone, string> = {
  success: "border-success/30 bg-success-subtle text-success",
  warning: "border-warning/30 bg-warning-subtle text-warning",
  danger: "border-danger/30 bg-danger-subtle text-danger",
  accent: "border-accent/25 bg-accent-subtle text-accent-subtle-foreground",
};
const TONE_ICONS: Record<Tone, IconName> = {
  success: "CheckCircle",
  warning: "Warning",
  danger: "ErrorCircle",
  accent: "Info",
};

/** Something the candidate should know or do, said once and plainly. */
export function Notice({
  tone = "warning",
  role = "status",
  className,
  action,
  children,
}: {
  tone?: Tone;
  role?: "status" | "alert";
  className?: string;
  /** A button at the end of the line. */
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div
      role={role}
      className={cn(
        "fade-in flex items-start gap-2.5 rounded-[4px] border px-3.5 py-2.5 text-[0.93rem] leading-snug",
        TONES[tone],
        className,
      )}
    >
      <Icon name={TONE_ICONS[tone]} className="mt-px size-[1.15rem]" />
      <span className="min-w-0 flex-1 text-foreground">{children}</span>
      {action}
    </div>
  );
}

/** Wait: a plain ring, for the few moments the app itself needs. */
export function Spinner() {
  return (
    <span
      aria-hidden
      className="size-5 animate-spin rounded-full border-2 border-surface-sunken border-t-accent motion-reduce:animate-none"
    />
  );
}

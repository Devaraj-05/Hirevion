import { cn } from "@hirevion/ui";

/**
 * Hirevion's mark in the app (ADR-0104): the "H" of the app's own icon, flat, on the app's blue.
 * It replaced a waveform on a gradient tile, which looked like every AI product's.
 */
export function Mark({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      aria-hidden
      focusable="false"
      className={cn("size-7 shrink-0", className)}
    >
      <rect width="24" height="24" rx="3" fill="var(--accent)" />
      <path d="M6.5 5.5h3v5h5v-5h3v13h-3v-5.25h-5v5.25h-3z" fill="var(--accent-foreground)" />
    </svg>
  );
}

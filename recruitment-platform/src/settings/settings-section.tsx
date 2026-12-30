import type { ReactNode } from "react";
import { useId } from "react";

/** One group of settings: its name, a line about it, and its fields. */
export function SettingsSection({
  title,
  hint,
  children,
}: {
  title: string;
  hint?: string;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="surface-card grid grid-cols-1 gap-5 p-5">
      <div className="grid gap-1">
        <h2 id={id} className="font-semibold text-[1.0625rem]">
          {title}
        </h2>
        {hint ? <p className="text-muted-foreground text-sm">{hint}</p> : null}
      </div>
      {children}
    </section>
  );
}

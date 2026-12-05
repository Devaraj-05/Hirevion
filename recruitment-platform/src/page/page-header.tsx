import type { ReactNode } from "react";

/** The page's one h1, as a Mac app's large title, with an optional summary and actions. */
export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description?: string;
  actions?: ReactNode;
}) {
  return (
    <div className="mb-7 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h1 className="text-balance font-semibold text-[1.875rem] leading-tight">{title}</h1>
        {description ? (
          <p className="mt-1 text-[0.9375rem] text-muted-foreground">{description}</p>
        ) : null}
      </div>
      {actions ? <div className="flex flex-wrap gap-2">{actions}</div> : null}
    </div>
  );
}

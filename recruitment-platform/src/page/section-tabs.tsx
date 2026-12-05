import { cn } from "@hirevion/ui";
import Link from "next/link";

export interface SectionTab {
  href: string;
  label: string;
  active: boolean;
}

/** A section's views as a segmented control. They navigate (each is a URL), so they're links,
 * not an ARIA tab list. */
export function SectionTabs({ label, tabs }: { label: string; tabs: readonly SectionTab[] }) {
  return (
    <nav aria-label={label} className="mb-6 max-w-full overflow-x-auto">
      <ul className="inline-flex gap-0.5 rounded-[0.625rem] bg-surface-sunken p-0.5">
        {tabs.map((tab) => (
          <li key={tab.href}>
            <Link
              href={tab.href}
              aria-current={tab.active ? "page" : undefined}
              className={cn(
                "inline-flex h-8 items-center whitespace-nowrap rounded-lg px-3.5 font-medium text-[0.8125rem] transition-[background-color,box-shadow,color] duration-200",
                tab.active
                  ? "bg-surface text-foreground shadow-[var(--shadow-sm)] ring-1 ring-black/[0.04] dark:ring-white/[0.06]"
                  : "text-foreground/80 hover:text-foreground",
              )}
            >
              {tab.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

import type { Session } from "@/auth/permissions";

/**
 * The shell's mark (D5-4b, ADR-0060): the organisation's logo and the name it chose when it has
 * a logo, otherwise Hirevion's own mark and name.
 */
export function OrganizationMark({
  session,
  collapsed,
  fallback,
}: {
  session: Session;
  collapsed: boolean;
  fallback: string;
}) {
  const organization = session.organization;
  const name = organization?.displayName ?? organization?.name;
  if (organization?.logoUrl && name) {
    return (
      <>
        {/* biome-ignore lint/performance/noImgElement: the organisation's own logo from the API, content-addressed and cached; not an asset Next.js could optimise */}
        <img
          src={organization.logoUrl}
          alt=""
          className="h-8 max-w-[7.5rem] shrink-0 object-contain"
        />
        <span className={collapsed ? "sr-only" : "truncate"}>{name}</span>
      </>
    );
  }
  return (
    <>
      <BrandMark />
      <span className={collapsed ? "sr-only" : undefined}>{fallback}</span>
    </>
  );
}

/** Hirevion's mark and name, at the top of the pages nobody is signed in to yet. */
export function ProductMark({ name }: { name: string }) {
  return (
    <span className="flex items-center gap-2.5 font-semibold">
      <BrandMark />
      {name}
    </span>
  );
}

/**
 * Hirevion's mark: the candidate app's waveform emblem (five bars, the middle one dotted as the
 * "i" of AI) on a blue-to-violet tile, so both apps carry the same sign.
 */
export function BrandMark({ className }: { className?: string }) {
  return (
    <span
      aria-hidden
      className={`grid size-8 shrink-0 place-items-center rounded-[10px] bg-[linear-gradient(135deg,var(--brand-from),var(--brand-to))] shadow-[var(--shadow-sm)] ${className ?? ""}`}
    >
      <svg viewBox="0 0 24 24" className="size-5" fill="#ffffff" role="presentation">
        <rect x={3} y={11} width={2.4} height={6} rx={1.2} />
        <rect x={6.9} y={8.5} width={2.4} height={11} rx={1.2} />
        <rect x={10.8} y={8} width={2.4} height={12} rx={1.2} />
        <circle cx={12} cy={4.8} r={1.6} />
        <rect x={14.7} y={8.5} width={2.4} height={11} rx={1.2} />
        <rect x={18.6} y={11} width={2.4} height={6} rx={1.2} />
      </svg>
    </span>
  );
}

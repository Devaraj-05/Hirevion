import type { PortalSession } from "./server";

type Brand = PortalSession["organization"]["brand"];

/** The portal's header mark (D5-4b, ADR-0060): the organisation's logo and the name candidates
 * see once signed in; Hirevion's name before that. */
export function PortalBrand({ brand, fallback }: { brand: Brand | null; fallback: string }) {
  if (!brand) return <span className="font-semibold">{fallback}</span>;
  return (
    <span className="flex min-w-0 items-center gap-2 font-semibold">
      {brand.logo_url ? (
        // biome-ignore lint/performance/noImgElement: the organisation's own logo from the API, content-addressed; not an asset Next.js could optimise
        <img src={brand.logo_url} alt="" className="h-7 max-w-[7.5rem] object-contain" />
      ) : null}
      <span className="truncate">{brand.name}</span>
    </span>
  );
}

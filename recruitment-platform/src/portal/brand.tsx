import { ProductMark } from "@/shell/brand-mark";
import type { PortalSession } from "./server";

type Brand = PortalSession["organization"]["brand"];

const LOGO = /^\/api\/v1\/branding\/logos\/[0-9a-f]{64}$/;
const ACCENT = /^#[0-9a-fA-F]{6}$/;

/** The brand's logo path and accent, only in the shapes the API gives (ADR-0060). */
export function brandLook(brand: Brand | null | undefined): {
  logo: string | null;
  accent: string | null;
} {
  return {
    logo: brand?.logo_url && LOGO.test(brand.logo_url) ? brand.logo_url : null,
    accent: brand?.accent_color && ACCENT.test(brand.accent_color) ? brand.accent_color : null,
  };
}

/** The portal's header mark (D5-4b, ADR-0060): the organisation's logo and the name candidates
 * see once signed in; Hirevion's own mark and name before that. */
export function PortalBrand({ brand, fallback }: { brand: Brand | null; fallback: string }) {
  if (!brand) return <ProductMark name={fallback} />;
  const { logo } = brandLook(brand);
  return (
    <span className="flex min-w-0 items-center gap-2 font-semibold">
      {logo ? (
        // biome-ignore lint/performance/noImgElement: the organisation's own logo from the API, content-addressed; not an asset Next.js could optimise
        <img src={logo} alt="" className="h-7 max-w-[7.5rem] object-contain" />
      ) : null}
      <span className="truncate">{brand.name}</span>
    </span>
  );
}

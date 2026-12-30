import Link from "next/link";
import { getTranslations } from "next-intl/server";
import { getPortalProtectedDetails } from "./server";

/** Where the page for protected details is offered: a quiet line under the rest, only when the
 * company asks (ADR-0143). */
export async function ProtectedDetailsLink() {
  const details = await getPortalProtectedDetails();
  if (details === null) return null;
  const t = await getTranslations("portal.protectedDetails");
  return (
    <section className="mt-8 grid gap-1 border-border border-t pt-4 text-sm">
      <h2 className="font-semibold">{t("offerTitle")}</h2>
      <p className="max-w-prose text-muted-foreground">{t("offer")}</p>
      <Link href="/protected-details" className="w-fit font-medium text-primary underline">
        {t("offerLink")}
      </Link>
    </section>
  );
}

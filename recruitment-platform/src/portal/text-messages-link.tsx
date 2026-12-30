import Link from "next/link";
import { getTranslations } from "next-intl/server";
import { getPortalTexts } from "./server";

/** Where texts are offered: a quiet line under the rest, only when the company sends them. */
export async function TextMessagesLink() {
  const channels = await getPortalTexts();
  if (channels.length === 0) return null;
  const t = await getTranslations("portal.texts");
  const agreed = channels.some((channel) => channel.agreed);
  return (
    <section className="mt-8 grid gap-1 border-border border-t pt-4 text-sm">
      <h2 className="font-semibold">{t("offerTitle")}</h2>
      <p className="max-w-prose text-muted-foreground">{agreed ? t("offerAgreed") : t("offer")}</p>
      <Link href="/text-messages" className="w-fit font-medium text-primary underline">
        {agreed ? t("offerChange") : t("offerLink")}
      </Link>
    </section>
  );
}

import { buttonVariants } from "@hirevion/ui";
import Link from "next/link";
import { useTranslations } from "next-intl";

/** Shown once, after a candidate has chosen their password: what is left to do, in order; first of
 * all their time, when that is theirs to choose. `browser`: an interview of theirs may be taken in
 * a browser too (ADR-0164), so nobody with a Mac is sent off with a Windows download only. */
export function Welcome({
  email,
  choose = false,
  browser = false,
}: {
  email: string;
  choose?: boolean;
  browser?: boolean;
}) {
  const t = useTranslations("portal.welcome");
  return (
    <section
      aria-labelledby="portal-welcome"
      className="mb-6 grid gap-3 rounded-xl border border-border bg-surface p-5 text-sm"
    >
      <h2 id="portal-welcome" role="status" className="font-semibold text-base">
        {t("title")}
      </h2>
      <ol className="grid list-decimal gap-1.5 pl-5">
        {choose ? <li>{t("choose")}</li> : null}
        <li>{t(browser ? "appOrBrowser" : "app")}</li>
        <li>{t("signIn", { email })}</li>
        <li>{t(choose ? "startAtTime" : "start")}</li>
      </ol>
      <Link href="/download" className={buttonVariants({ className: "w-fit" })}>
        {t("download")}
      </Link>
    </section>
  );
}

import { buttonVariants } from "@hirevion/ui";
import type { Metadata } from "next";
import { headers } from "next/headers";
import Link from "next/link";
import { notFound } from "next/navigation";
import { getLocale, getTranslations } from "next-intl/server";
import { ApplicationForm } from "@/careers/application-form";
import { problemOf } from "@/careers/apply";
import { JobFacts } from "@/careers/facts";
import { CareersFrame, CareersNotice } from "@/careers/frame";
import { jobPosting, scriptJson } from "@/careers/job-posting";
import { one, type SearchParams } from "@/careers/query";
import { careersOrigin, getCareersJob } from "@/careers/server";

interface CareersJobPageProps {
  params: Promise<{ slug: string; id: string }>;
  searchParams: Promise<SearchParams>;
}

async function load({ params }: CareersJobPageProps) {
  const { slug, id } = await params;
  return getCareersJob(slug, id, await getLocale());
}

export async function generateMetadata(props: CareersJobPageProps): Promise<Metadata> {
  const answer = await load(props);
  const t = await getTranslations("careers");
  if (!answer.ok) return { title: t(`${answer.reason}Title`), robots: { index: false } };
  const { organization, job, is_open, description } = answer.data;
  const company = organization.brand.name;
  const canonical = `${await careersOrigin()}/careers/${organization.slug}/jobs/${job.id}`;
  const title = `${job.title} · ${company}`;
  const summary =
    description.replace(/\s+/g, " ").trim().slice(0, 160) || t("describe", { company });
  return {
    title: { absolute: title },
    description: summary,
    alternates: { canonical },
    robots: { index: is_open, follow: true },
    openGraph: { type: "website", title, description: summary, url: canonical },
  };
}

/** One job and the form to apply for it. Once it closes, the page says so and has no form. */
export default async function CareersJobDetailPage(props: CareersJobPageProps) {
  const answer = await load(props);
  if (!answer.ok) {
    if (answer.reason === "missing") notFound();
    return <CareersNotice kind="failed" />;
  }
  const t = await getTranslations("careers");
  const search = await props.searchParams;
  const nonce = (await headers()).get("x-nonce") ?? undefined;
  const page = answer.data;
  const { organization, job, form } = page;
  const company = organization.brand.name;
  const code = one(search, "problem");
  const titles = {
    responsibilities: t("job.responsibilities"),
    qualifications: t("job.qualifications"),
  };
  return (
    <CareersFrame organization={organization}>
      {page.is_open ? (
        <script
          type="application/ld+json"
          nonce={nonce}
          // biome-ignore lint/security/noDangerouslySetInnerHtml: JSON for search engines; scriptJson leaves no "<" that could end the element
          dangerouslySetInnerHTML={{
            // nosemgrep: typescript.react.security.audit.react-dangerouslysetinnerhtml.react-dangerouslysetinnerhtml
            __html: scriptJson(jobPosting(page, await careersOrigin(), titles)),
          }}
        />
      ) : null}
      <p className="text-sm">
        <Link
          href={`/careers/${organization.slug}`}
          className="inline-flex min-h-6 items-center text-primary underline"
        >
          {t("home", { company })}
        </Link>
      </p>
      <div className="mt-2 flex flex-wrap items-start justify-between gap-4">
        <h1 className="text-balance font-semibold text-[1.875rem] leading-tight tracking-tight">
          {job.title}
        </h1>
        {form ? (
          <a href="#apply" className={buttonVariants()}>
            {t("job.apply")}
          </a>
        ) : null}
      </div>
      <div className="mt-6 grid gap-8">
        {form ? null : (
          <div role="status" className="rounded-lg bg-warning-subtle p-4 text-warning">
            <p className="font-semibold">{t("job.closedTitle")}</p>
            <p className="text-sm">{t("job.closedText")}</p>
          </div>
        )}
        <JobFacts page={page} />
        {page.description.trim() ? (
          <section aria-labelledby="description" className="grid gap-2">
            <h2 id="description" className="font-semibold text-[1.0625rem]">
              {t("job.description")}
            </h2>
            <p className="max-w-[72ch] whitespace-pre-line leading-relaxed">{page.description}</p>
          </section>
        ) : null}
        <Points
          id="responsibilities"
          title={titles.responsibilities}
          items={page.responsibilities}
        />
        <Points id="qualifications" title={titles.qualifications} items={page.qualifications} />
        {form ? (
          <section
            id="apply"
            aria-labelledby="apply-title"
            className="surface-card scroll-mt-4 grid gap-5 p-5 sm:p-6"
          >
            <div className="grid gap-1">
              <h2 id="apply-title" className="font-semibold text-xl tracking-tight">
                {t("form.title")}
              </h2>
              <p className="max-w-[72ch] text-muted-foreground text-sm">{t("form.lead")}</p>
            </div>
            <ApplicationForm
              slug={organization.slug}
              jobId={job.id}
              company={company}
              form={form}
              problem={code ? problemOf(code, one(search, "field")) : null}
            />
          </section>
        ) : null}
      </div>
    </CareersFrame>
  );
}

function Points({ id, title, items }: { id: string; title: string; items: readonly string[] }) {
  if (items.length === 0) return null;
  return (
    <section aria-labelledby={id} className="grid gap-2">
      <h2 id={id} className="font-semibold text-[1.0625rem]">
        {title}
      </h2>
      <ul className="grid max-w-[72ch] list-disc gap-1.5 pl-6 leading-relaxed">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </section>
  );
}

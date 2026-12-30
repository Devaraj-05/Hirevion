import type { CareersJob } from "./server";

/** schema.org's names for the kinds of job. */
const EMPLOYMENT: Record<CareersJob["job"]["employment_type"], string> = {
  full_time: "FULL_TIME",
  part_time: "PART_TIME",
  contract: "CONTRACTOR",
  internship: "INTERN",
  temporary: "TEMPORARY",
};

const ESCAPES: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" };

function escaped(text: string): string {
  return text.replace(/[&<>"]/g, (character) => ESCAPES[character] ?? "");
}

function list(title: string, items: readonly string[]): string {
  if (items.length === 0) return "";
  const rows = items.map((item) => `<li>${escaped(item)}</li>`).join("");
  return `<p><strong>${escaped(title)}</strong></p><ul>${rows}</ul>`;
}

/**
 * The job as search engines read it (schema.org JobPosting). It says what the page says: the
 * pay is left out here, as the job doesn't say whether it is for a month or a year, and search
 * engines need to know.
 */
export function jobPosting(
  page: CareersJob,
  origin: string,
  titles: { responsibilities: string; qualifications: string },
): Record<string, unknown> {
  const { job, organization } = page;
  const description = [
    ...page.description
      .split(/\n{2,}/)
      .map((text) => text.trim())
      .filter(Boolean)
      .map((text) => `<p>${escaped(text).replaceAll("\n", "<br>")}</p>`),
    list(titles.responsibilities, page.responsibilities),
    list(titles.qualifications, page.qualifications),
  ].join("");
  const country = { "@type": "Country", name: organization.country };
  const logo = organization.brand.logo_url;
  return {
    "@context": "https://schema.org",
    "@type": "JobPosting",
    title: job.title,
    description: description || `<p>${escaped(job.title)}</p>`,
    identifier: { "@type": "PropertyValue", name: organization.brand.name, value: job.id },
    datePosted: job.posted_at,
    ...(job.closes_on ? { validThrough: `${job.closes_on}T23:59:59` } : {}),
    employmentType: EMPLOYMENT[job.employment_type],
    hiringOrganization: {
      "@type": "Organization",
      name: organization.brand.name,
      ...(organization.website ? { sameAs: organization.website } : {}),
      ...(logo ? { logo: `${origin}${logo}` } : {}),
    },
    ...(job.work_model === "remote"
      ? { jobLocationType: "TELECOMMUTE", applicantLocationRequirements: country }
      : {}),
    ...(job.location
      ? {
          jobLocation: {
            "@type": "Place",
            address: {
              "@type": "PostalAddress",
              addressLocality: job.location,
              addressCountry: organization.country,
            },
          },
        }
      : {}),
    directApply: true,
    url: `${origin}/careers/${organization.slug}/jobs/${job.id}`,
  };
}

/** JSON that can stand inside a script element: no text in it can end the element. */
export function scriptJson(value: unknown): string {
  return JSON.stringify(value).replaceAll("<", "\\u003c");
}

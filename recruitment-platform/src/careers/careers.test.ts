import { webcrypto } from "node:crypto";
import { afterEach, describe, expect, it, vi } from "vitest";
import { problemOf } from "./apply";
import { jobPosting, scriptJson } from "./job-posting";
import { filterQuery, one } from "./query";
import { robotsText } from "./robots";
import type { CareersJob } from "./server";
import { careersGet, originOf } from "./server";
import { sitemapXml } from "./sitemap";
import { leadingZeroBits, solve } from "./work";

const TITLES = { responsibilities: "What you will do", qualifications: "What we look for" };
const ORIGIN = "https://candidate.hirevion.localhost";

function job(change: Partial<CareersJob["job"]> = {}, page: Partial<CareersJob> = {}): CareersJob {
  return {
    organization: {
      slug: "acme",
      brand: { name: "Acme", logo_url: `/api/v1/branding/logos/${"a".repeat(64)}` },
      website: "https://acme.example",
      country: "IN",
      timezone: "Asia/Kolkata",
      intro: "",
      privacy_url: null,
      support_email: "help@acme.example",
    } as CareersJob["organization"],
    job: {
      id: "0190-1",
      title: "Backend Engineer",
      location: "Pune",
      work_model: "hybrid",
      employment_type: "full_time",
      department: null,
      posted_at: "2026-12-20T08:00:00Z",
      closes_on: "2026-12-31",
      ...change,
    },
    is_open: true,
    description: "Look after <our> services.\n\nWith care.",
    responsibilities: ["Run it & fix it"],
    qualifications: [],
    experience_min: null,
    experience_max: null,
    salary: { minimum: 10, maximum: 20, currency: "INR" },
    form: null,
    ...page,
  };
}

describe("the job for search engines", () => {
  it("says what the page says, as schema.org writes it", () => {
    expect(jobPosting(job(), ORIGIN, TITLES)).toMatchObject({
      "@type": "JobPosting",
      title: "Backend Engineer",
      datePosted: "2026-12-20T08:00:00Z",
      validThrough: "2026-12-31T23:59:59",
      employmentType: "FULL_TIME",
      hiringOrganization: { name: "Acme", sameAs: "https://acme.example" },
      jobLocation: { address: { addressLocality: "Pune", addressCountry: "IN" } },
      directApply: true,
      url: `${ORIGIN}/careers/acme/jobs/0190-1`,
      description:
        "<p>Look after &lt;our&gt; services.</p><p>With care.</p>" +
        "<p><strong>What you will do</strong></p><ul><li>Run it &amp; fix it</li></ul>",
    });
  });

  it("calls a remote job one, and leaves the pay out: its period isn't known", () => {
    const remote = jobPosting(job({ work_model: "remote", location: null }), ORIGIN, TITLES);
    expect(remote).toMatchObject({ jobLocationType: "TELECOMMUTE" });
    expect(remote).not.toHaveProperty("jobLocation");
    expect(remote).not.toHaveProperty("baseSalary");
  });

  it("can't end the script element it stands in", () => {
    const text = scriptJson({ title: "</script><script>alert(1)</script>" });
    expect(text).not.toContain("<");
    expect(JSON.parse(text).title).toContain("</script>");
  });
});

describe("the list's address", () => {
  it("keeps the filters that say something and drops the rest", () => {
    const params = { q: " sql ", location: ["Pune", "Delhi"], department: "", evil: "1" };
    expect(filterQuery(params)).toBe("q=sql&location=Pune");
    expect(filterQuery(params, "abc")).toBe("q=sql&location=Pune&cursor=abc");
    expect(one({}, "q")).toBe("");
  });
});

describe("sitemap and robots", () => {
  it("lists the page and its open jobs", () => {
    const xml = sitemapXml(ORIGIN, "acme", {
      jobs: [{ id: "0190-1", updated_at: "2026-12-20T08:00:00Z" }],
    });
    expect(xml).toContain(`<loc>${ORIGIN}/careers/acme</loc>`);
    expect(xml).toContain(
      `<loc>${ORIGIN}/careers/acme/jobs/0190-1</loc><lastmod>2026-12-20T08:00:00Z</lastmod>`,
    );
  });

  it("opens only the careers pages, and only on the candidates' host", () => {
    expect(robotsText("portal")).toMatch(/Allow: \/careers\/\n[\s\S]*Disallow: \/\n/);
    expect(robotsText("portal")).toContain("Disallow: /careers/confirm/");
    expect(robotsText("recruiter")).toBe("User-agent: *\nDisallow: /\n");
  });
});

describe("the sum before sending", () => {
  it("counts leading zero bits", () => {
    expect(leadingZeroBits(new Uint8Array([0, 0, 255]))).toBe(16);
    expect(leadingZeroBits(new Uint8Array([0, 1]))).toBe(15);
    expect(leadingZeroBits(new Uint8Array([128]))).toBe(0);
  });

  it("finds a number whose hash has them", async () => {
    vi.stubGlobal("crypto", webcrypto);
    const solution = await solve("ticket", 8);
    expect(solution).toMatch(/^\d+$/);
    const hash = await webcrypto.subtle.digest(
      "SHA-256",
      new TextEncoder().encode(`ticket:${solution}`),
    );
    expect(new Uint8Array(hash)[0]).toBe(0);
  });

  it("gives none where the browser can't", async () => {
    vi.stubGlobal("crypto", {});
    expect(await solve("ticket", 8)).toBe("");
  });
});

describe("asking the API", () => {
  it("passes the visitor's address on and no cookie", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
    await careersGet("acme", "203.0.113.9", {}, fetcher);
    const [url, init] = fetcher.mock.calls[0] ?? [];
    expect(url).toBe("http://127.0.0.1:8000/api/v1/careers/acme");
    expect(init.headers).toEqual({
      accept: "application/json",
      "x-forwarded-for": "203.0.113.9",
    });
  });

  it("tells what doesn't exist from what can't be asked", async () => {
    const answer = (status: number) =>
      careersGet("acme", null, {}, vi.fn().mockResolvedValue(new Response("{}", { status })));
    expect(await answer(404)).toEqual({ ok: false, reason: "missing" });
    expect(await answer(503)).toEqual({ ok: false, reason: "failed" });
  });

  it("writes whole addresses only for a host it serves", () => {
    expect(originOf("candidate.hirevion.localhost:3000", "http")).toBe(
      "http://candidate.hirevion.localhost:3000",
    );
    expect(originOf("evil.example", null)).toBe(ORIGIN);
  });
});

describe("a refusal", () => {
  it("is one the page has words for", () => {
    expect(problemOf("email-invalid", "email")).toEqual({ code: "email-invalid", field: "email" });
    expect(problemOf("resume-archive-bomb", "resume").code).toBe("resume-unreadable");
    expect(problemOf("<script>", null)).toEqual({ code: "unknown", field: null });
  });
});

afterEach(() => vi.unstubAllGlobals());

import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { renderAdmin } from "@/test/render";
import type { ScoreComparison, ScoreValidity } from "./api";
import { ScoreResultsView } from "./score-results";

function comparison(overrides: Partial<ScoreComparison>): ScoreComparison {
  return {
    kind: "interview",
    people: 0,
    jobs: 0,
    verdict: "too_few",
    correlation: null,
    bands: [],
    score_known: null,
    score_unknown: null,
    left_out: 0,
    cautions: [],
    definition: "What is counted.",
    ...overrides,
  };
}

const FOUND: ScoreValidity = {
  screened: 200,
  least_people: 30,
  least_each: 10,
  definition: "How it is worked out in full.",
  comparisons: [
    comparison({
      people: 64,
      jobs: 3,
      verdict: "goes_along",
      correlation: { value: 0.42, low: 0.19, high: 0.61, people: 64, jobs: 3 },
      score_known: 81.4,
      score_unknown: 52,
      cautions: ["who_is_known", "both_by_ai"],
      bands: [
        {
          category: "strong",
          screened: 20,
          known: 18,
          hits: null,
          average: 7.4,
          low: null,
          high: null,
        },
        {
          category: "limited",
          screened: 90,
          known: 0,
          hits: null,
          average: null,
          low: null,
          high: null,
        },
      ],
    }),
    comparison({
      kind: "decision",
      people: 40,
      jobs: 1,
      verdict: "no_link",
      correlation: { value: 0.05, low: -0.27, high: 0.36, people: 40, jobs: 1 },
      left_out: 12,
      cautions: ["saw_the_score"],
      bands: [
        {
          category: "good",
          screened: 60,
          known: 40,
          hits: 22,
          average: null,
          low: 0.3983,
          high: 0.6929,
        },
      ],
    }),
    comparison({
      kind: "work",
      people: 3,
      jobs: 1,
      bands: [
        { category: "good", screened: 60, known: 3, hits: 2, average: null, low: null, high: null },
      ],
    }),
  ],
};

describe("the resume scores beside what happened later", () => {
  it("gives a link with its range, the people and what bends it", () => {
    renderAdmin(<ScoreResultsView data={FOUND} />);
    const part = screen.getByRole("region", { name: "The interview's score" });
    expect(part).toHaveTextContent("Higher scores did better");
    expect(part).toHaveTextContent(
      "Rank correlation 0.42, 95% between 0.19 and 0.61: 64 people in 3 jobs.",
    );
    expect(part).toHaveTextContent("Their average resume score is 81; the others' is 52");
    expect(part).toHaveTextContent("Both scores come from an AI");
    const table = within(part).getByRole("table");
    expect(within(table).getByRole("row", { name: "Strong 20 18 7.4" })).toBeInTheDocument();
    expect(within(table).getByRole("row", { name: "Limited 90 0 —" })).toBeInTheDocument();
  });

  it("says when no link was found, and who was left out", () => {
    renderAdmin(<ScoreResultsView data={FOUND} />);
    const part = screen.getByRole("region", { name: "The decision after the interview" });
    expect(part).toHaveTextContent("No link found");
    expect(part).toHaveTextContent("12 people were turned away without an interview");
    expect(part).toHaveTextContent("22 of 40");
    expect(part).toHaveTextContent("40% to 69%");
  });

  it("refuses to conclude from a few people, and shows no range", () => {
    renderAdmin(<ScoreResultsView data={FOUND} />);
    const part = screen.getByRole("region", { name: "How the job went" });
    expect(part).toHaveTextContent("Too few people to say");
    expect(part).toHaveTextContent(
      "3 people have this result. It takes at least 30, with 10 or more who did well and 10 or more who didn't, at least five to a job.",
    );
    expect(part).toHaveTextContent("2 of 3");
    expect(part).not.toHaveTextContent("%");
  });
});

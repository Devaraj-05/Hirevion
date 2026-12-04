"use client";

import { useQuery } from "@tanstack/react-query";
import { evaluationKeys, getEvaluation, listMyScores } from "./evaluation-api";

/**
 * Whether the AI's numbers may be shown to this reviewer. ADR-0031 held them back until the
 * reviewer had scored every question; the product owner chose to show them at once (C8-19,
 * 2026-12-04: admins and recruiters check the analytics straight away), labelled as the AI's,
 * and a reviewer's own scores still override them. The scoring progress is still reported. The
 * queries are the evaluation card's own, shared through the cache.
 */
export function useEvaluationGate(id: string) {
  const evaluation = useQuery({
    queryKey: evaluationKeys.detail(id),
    queryFn: () => getEvaluation(id),
  });
  const mine = useQuery({ queryKey: evaluationKeys.mine(id), queryFn: () => listMyScores(id) });
  const questions = evaluation.data?.evaluation?.questions ?? [];
  const scored = new Set((mine.data ?? []).map((row) => row.question_id));
  const progress = {
    saved: questions.filter((question) => scored.has(question.question_id)).length,
    total: questions.length,
  };
  return {
    /** The evaluation has loaded: its scores may be shown. */
    revealed: evaluation.isSuccess,
    /** The evaluation and the reviewer's scores have loaded (or failed to). */
    loaded: !evaluation.isPending && !mine.isPending,
    failed: mine.isError,
    progress,
  };
}

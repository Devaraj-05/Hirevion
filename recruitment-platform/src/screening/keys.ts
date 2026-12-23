/** The query keys of a job's screening: its summary, ranked list, unranked resumes, one
 * candidate's screening, their notes, and the job's scoring settings. */
export const keys = {
  summary: (jobId: string) => ["jobs", "detail", jobId, "screening-summary"] as const,
  results: (jobId: string) => ["jobs", "detail", jobId, "screening-results"] as const,
  application: (id: string) => ["applications", id, "screening"] as const,
  unranked: (jobId: string) => ["jobs", "detail", jobId, "unranked"] as const,
  notes: (candidateId: string) => ["candidates", candidateId, "notes"] as const,
  config: (jobId: string | null) =>
    jobId
      ? (["jobs", "detail", jobId, "screening-config"] as const)
      : (["organization", "screening-config"] as const),
};

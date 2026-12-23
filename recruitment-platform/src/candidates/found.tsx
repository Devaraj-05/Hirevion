"use client";

import { Fragment } from "react";
import type { FoundCandidate } from "./api";

/** Where a found candidate opens: their evaluation for the job they applied for last, which holds
 * the resume, the round and the notes. None for someone who applied for no job in reach. */
export function candidateHref(found: FoundCandidate): string | null {
  const latest = found.applications[0];
  return latest ? applicationHref(latest) : null;
}

export function applicationHref(application: FoundCandidate["applications"][number]): string {
  return `/jobs/${application.job_id}?tab=ranking&candidate=${application.id}`;
}

/** The place in the resume where the words are, with the words marked. */
export function Excerpt({ pieces }: { pieces: NonNullable<FoundCandidate["excerpt"]> }) {
  return (
    <>
      {pieces.map((piece, index) => (
        // The pieces of one text never reorder.
        // biome-ignore lint/suspicious/noArrayIndexKey: see above
        <Fragment key={index}>
          {piece.hit ? (
            <mark className="rounded-xs bg-accent-subtle px-0.5 font-medium text-foreground">
              {piece.text}
            </mark>
          ) : (
            piece.text
          )}
        </Fragment>
      ))}
    </>
  );
}

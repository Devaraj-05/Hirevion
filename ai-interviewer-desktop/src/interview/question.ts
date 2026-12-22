/** The question the stage pins: its id and its words. */
export interface PinnedText {
  id: string;
  text: string;
}

/**
 * The question to keep on screen (ADR-0104): the open one, and after it closes the same one
 * until the next is asked, so the candidate can always read it in full.
 */
export function pinned<Q extends PinnedText>(previous: Q | null, open: Q | null | undefined) {
  return open?.text.trim() ? open : previous;
}

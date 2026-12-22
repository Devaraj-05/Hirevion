import { useEffect } from "react";
import { commands, type InterviewState } from "../native/commands";

declare global {
  interface Window {
    /** Debug builds only: answers the current question, for the end-to-end tests. */
    hvTestAnswer?: (text: string) => Promise<void>;
  }
}

/**
 * How the end-to-end tests and the chaos drills answer (B5): their interviews run without an
 * interviewer to speak to, and the candidate has no box to type in (owner, 2026-12-22). Debug
 * builds only, and nothing shows it.
 */
export function useTestAnswers(
  interviewId: string,
  questionId: string | undefined,
  adopt: (state: InterviewState) => void,
): void {
  useEffect(() => {
    let live = true;
    void commands
      .appInfo()
      .then((info) => {
        if (!live || !info.debug || !questionId) return;
        window.hvTestAnswer = async (text) => {
          adopt((await commands.answer(interviewId, questionId, text)).state);
        };
      })
      .catch(() => undefined);
    return () => {
      live = false;
      delete window.hvTestAnswer;
    };
  }, [interviewId, questionId, adopt]);
}

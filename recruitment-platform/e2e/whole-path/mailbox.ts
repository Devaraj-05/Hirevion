import { expect } from "@playwright/test";
import { MAILPIT } from "./run";
import { patience } from "./speed";

export interface Letter {
  subject: string;
  text: string;
}

const ask = async <T>(path: string): Promise<T> => {
  const response = await fetch(`${MAILPIT}/api/v1/${path}`);
  if (!response.ok) throw new Error(`the mailbox answered ${response.status}`);
  return (await response.json()) as T;
};

/** The newest email to `to` whose subject fits, once it has arrived. */
export async function letter(to: string, subject: RegExp, seconds = 60): Promise<Letter> {
  let found: Letter | null = null;
  let subjects: string[] = [];
  await expect
    .poll(
      async () => {
        const query = encodeURIComponent(`to:"${to}"`);
        const { messages } = await ask<{ messages: { ID: string; Subject: string }[] }>(
          `search?query=${query}`,
        );
        subjects = messages.map((one) => one.Subject);
        const one = messages.find((message) => subject.test(message.Subject));
        if (one) {
          const { Text } = await ask<{ Text: string }>(`message/${one.ID}`);
          found = { subject: one.Subject, text: Text };
        }
        return found !== null;
      },
      {
        message: `an email to ${to} about ${subject}; there is ${JSON.stringify(subjects)}`,
        timeout: patience(seconds),
        intervals: [500],
      },
    )
    .toBe(true);
  return found as unknown as Letter;
}

/** The first link in the email whose address fits. */
export function linkIn({ subject, text }: Letter, address: RegExp): string {
  const link = (text.match(/https?:\/\/[^\s<>")\]]+/g) ?? []).find((one) => address.test(one));
  if (!link) throw new Error(`no link like ${address} in "${subject}": ${text}`);
  return link;
}

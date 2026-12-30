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

interface Found {
  messages: { ID: string; Subject: string }[];
}

/** The newest email to `to` whose subject fits, once it has arrived. */
export async function letter(to: string, subject: RegExp, seconds = 60): Promise<Letter> {
  const until = Date.now() + patience(seconds);
  for (;;) {
    const { messages } = await ask<Found>(`search?query=${encodeURIComponent(`to:"${to}"`)}`);
    const one = messages.find((message) => subject.test(message.Subject));
    if (one) {
      const { Text } = await ask<{ Text: string }>(`message/${one.ID}`);
      return { subject: one.Subject, text: Text };
    }
    if (Date.now() > until) {
      const there = messages.map((message) => message.Subject);
      throw new Error(`no email to ${to} about ${subject}; there is ${JSON.stringify(there)}`);
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
}

/** The first link in the email whose address fits. */
export function linkIn({ subject, text }: Letter, address: RegExp): string {
  const link = (text.match(/https?:\/\/[^\s<>")\]]+/g) ?? []).find((one) => address.test(one));
  if (!link) throw new Error(`no link like ${address} in "${subject}": ${text}`);
  return link;
}

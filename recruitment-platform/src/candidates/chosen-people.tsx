"use client";

import { X } from "lucide-react";
import { useTranslations } from "next-intl";
import { useId, useRef, useState } from "react";

export interface ChosenPerson {
  id: string;
  name: string;
}

/** Who a bulk step is about to act on, by name, so a wrong choice made pages ago is seen and
 * taken out here. The last one stays: cancelling is how to act on nobody. */
export function ChosenPeople({
  label,
  people,
  onRemove,
}: {
  label: string;
  people: readonly ChosenPerson[];
  onRemove: (id: string) => void;
}) {
  const t = useTranslations("candidates.chosen");
  const id = useId();
  const list = useRef<HTMLUListElement>(null);
  const [said, setSaid] = useState("");
  function remove(person: ChosenPerson) {
    const at = people.indexOf(person);
    // The button pressed goes away: focus moves to its neighbour, or to the list.
    const buttons = [...(list.current?.querySelectorAll("button") ?? [])];
    const next = people.length > 2 ? (buttons[at + 1] ?? buttons[at - 1]) : null;
    (next ?? list.current)?.focus();
    setSaid(t("removed", { name: person.name, count: people.length - 1 }));
    onRemove(person.id);
  }
  return (
    <div className="grid gap-1.5">
      <p id={id} className="font-medium text-sm">
        {label}
      </p>
      <ul
        ref={list}
        aria-labelledby={id}
        tabIndex={-1}
        className="flex max-h-32 flex-wrap gap-1.5 overflow-y-auto"
      >
        {people.map((person) => (
          <li
            key={person.id}
            className="inline-flex min-h-7 max-w-full items-center gap-1 rounded-full bg-surface-sunken px-2.5 text-xs"
          >
            <span className="break-words">{person.name}</span>
            {people.length > 1 ? (
              <button
                type="button"
                aria-label={t("remove", { name: person.name })}
                onClick={() => remove(person)}
                className="-mr-1.5 inline-flex size-6 shrink-0 items-center justify-center rounded-full text-muted-foreground hover:text-foreground"
              >
                <X className="size-3.5" aria-hidden />
              </button>
            ) : null}
          </li>
        ))}
      </ul>
      <p role="status" className="sr-only">
        {said}
      </p>
    </div>
  );
}

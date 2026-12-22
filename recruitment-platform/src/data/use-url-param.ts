"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

/** One thing the page shows (an open sheet), kept in the URL so a reload or a link shows it too.
 * A change replaces the history entry, so Back still leaves the page. */
export function useUrlParam(key: string) {
  const search = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();
  const url = search.get(key) || null;
  const [value, setValue] = useState(url);
  const [read, setRead] = useState(url);
  if (read !== url) {
    setRead(url);
    setValue(url);
  }
  function change(next: string | null) {
    setValue(next);
    const query = new URLSearchParams(search.toString());
    if (next) query.set(key, next);
    else query.delete(key);
    const text = query.toString();
    router.replace(text ? `${pathname}?${text}` : pathname, { scroll: false });
  }
  return [value, change] as const;
}

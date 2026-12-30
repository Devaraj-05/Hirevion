import { type ComponentProps, type RefObject, useEffect, useRef, useState } from "react";

/** Whether an element's content is higher than the element, now and after every change. */
export function useScrolls(place: RefObject<HTMLElement | null>): boolean {
  const [scrolls, setScrolls] = useState(false);
  useEffect(() => {
    const element = place.current;
    if (!element) return;
    const measure = () => setScrolls(element.scrollHeight > element.clientHeight + 1);
    const sizes = new ResizeObserver(measure);
    const watch = () => {
      sizes.observe(element);
      for (const child of element.children) sizes.observe(child);
      measure();
    };
    const parts = new MutationObserver(watch);
    parts.observe(element, { childList: true });
    watch();
    return () => {
      sizes.disconnect();
      parts.disconnect();
    };
  }, [place]);
  return scrolls;
}

/**
 * Words that scroll when they don't fit their place, and can then be reached and scrolled with the
 * keyboard (WCAG 2.1.1). Words that fit are plain text: no needless stop for the Tab key.
 */
export function ScrollText({
  label,
  ...props
}: ComponentProps<"p"> & {
  /** What a screen reader calls the scrolling place. */
  label: string;
}) {
  const text = useRef<HTMLParagraphElement>(null);
  const scrolls = useScrolls(text);
  return (
    <p
      ref={text}
      {...props}
      {...(scrolls
        ? { "data-scrolls": true, role: "region", "aria-label": label, tabIndex: 0 }
        : {})}
    />
  );
}

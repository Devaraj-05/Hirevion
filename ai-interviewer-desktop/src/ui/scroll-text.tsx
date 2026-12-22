import { type ComponentProps, useEffect, useRef, useState } from "react";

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
  const [scrolls, setScrolls] = useState(false);
  useEffect(() => {
    const element = text.current;
    if (!element) return;
    const measure = () => setScrolls(element.scrollHeight > element.clientHeight + 1);
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    measure();
    return () => observer.disconnect();
  }, []);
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

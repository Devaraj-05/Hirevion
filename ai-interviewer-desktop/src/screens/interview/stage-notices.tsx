import { useEffect, useRef, useState } from "react";
import {
  arrange,
  type NoticeKind,
  noticeRole,
  type StageNotice,
  shownNotices,
} from "../../interview/notices";
import { Button, Notice } from "../../ui/kit";

/**
 * What needs the candidate's attention, under the top bar in every layout (C8-42): a coding
 * question used to hide it with the interviewer's card. The space opens and closes gently, so
 * the question below glides instead of jumping.
 */
export function StageNotices({ notices }: { notices: StageNotice[] }) {
  const order = useRef<NoticeKind[]>([]);
  order.current = arrange(
    order.current,
    notices.map((notice) => notice.kind),
  );
  const shown = shownNotices(notices, order.current);

  const list = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState(0);
  useEffect(() => {
    if (!list.current) return;
    const observer = new ResizeObserver(([entry]) =>
      setHeight(entry?.borderBoxSize[0]?.blockSize ?? 0),
    );
    observer.observe(list.current);
    return () => observer.disconnect();
  }, []);

  return (
    <div className="notices" style={{ height }}>
      <div ref={list}>
        {shown.map(({ kind, text, action }) => (
          <Notice
            key={kind}
            role={noticeRole(kind)}
            tone={kind === "waiting" || kind === "answer" ? "accent" : "warning"}
            className="min-h-[2.9rem] items-center rounded-none border-x-0 border-t-0 px-5 py-2"
            action={
              action ? (
                <Button size="sm" onClick={action.run}>
                  {action.label}
                </Button>
              ) : undefined
            }
          >
            {text}
          </Notice>
        ))}
      </div>
    </div>
  );
}

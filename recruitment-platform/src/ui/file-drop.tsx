"use client";

import { cn } from "@hirevion/ui";
import { Upload } from "lucide-react";
import { useTranslations } from "next-intl";
import { type DragEvent, useId, useState } from "react";

/**
 * A drop zone with a "Choose files" button: drag files onto it, or pick them. The input is the
 * real control (labelled, keyboard reachable); the zone only adds dropping.
 */
export function FileDrop({
  label,
  hint,
  accept,
  onFiles,
  multiple = true,
  disabled = false,
  className,
}: {
  /** The zone's name, for screen readers and as its heading. */
  label: string;
  /** What it takes, in words ("PDF, Word, RTF … up to 10 MB"). */
  hint: string;
  accept: string;
  onFiles: (files: File[]) => void;
  multiple?: boolean;
  disabled?: boolean;
  className?: string;
}) {
  const t = useTranslations("ui.fileDrop");
  const id = useId();
  const [dragging, setDragging] = useState(false);

  function onDrop(event: DragEvent<HTMLElement>) {
    event.preventDefault();
    setDragging(false);
    const files = [...(event.dataTransfer?.files ?? [])];
    if (!disabled && files.length > 0) onFiles(multiple ? files : files.slice(0, 1));
  }

  return (
    <section
      aria-label={label}
      onDragOver={(event) => {
        event.preventDefault();
        if (!disabled) setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={onDrop}
      className={cn(
        "grid justify-items-center gap-3 rounded-[0.875rem] border border-dashed px-6 py-8 text-center transition-colors duration-200",
        dragging ? "border-accent bg-accent-subtle" : "border-input bg-surface-muted",
        disabled && "opacity-60",
        className,
      )}
    >
      <span className="flex size-10 items-center justify-center rounded-full bg-accent-subtle text-accent">
        <Upload className="size-5" aria-hidden />
      </span>
      <div className="grid gap-1">
        <p className="font-medium text-[0.9375rem]">{t("drop")}</p>
        {hint ? <p className="text-muted-foreground text-xs">{hint}</p> : null}
      </div>
      <input
        id={id}
        type="file"
        multiple={multiple}
        accept={accept}
        disabled={disabled}
        className="peer sr-only"
        onChange={(event) => {
          const files = [...(event.target.files ?? [])];
          event.target.value = "";
          if (files.length > 0) onFiles(files);
        }}
      />
      <label
        htmlFor={id}
        className={cn(
          "inline-flex h-9 cursor-pointer items-center rounded-lg bg-accent px-4 font-medium text-accent-foreground text-sm transition-colors hover:bg-accent-hover",
          "peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-ring",
          "peer-disabled:cursor-not-allowed peer-disabled:hover:bg-accent",
        )}
      >
        {t("choose")}
      </label>
    </section>
  );
}

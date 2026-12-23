"use client";

import { Checkbox, Input, Label, Switch } from "@hirevion/ui";
import { type ReactNode, useId } from "react";

/** The small inputs the settings pages share: each ties its hint and its error to the field. */

export function NumberField({
  label,
  value,
  onChange,
  min,
  max,
  step,
  hint,
  error,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  min: number;
  max: number;
  step?: number;
  hint?: string;
  error?: string | undefined;
}) {
  const id = useId();
  return (
    <div className="grid content-start gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Input
        id={id}
        type="number"
        inputMode="numeric"
        min={min}
        max={max}
        step={step ?? 1}
        className="w-28"
        value={value}
        aria-invalid={error ? true : undefined}
        aria-describedby={error || hint ? `${id}-note` : undefined}
        onChange={(event) => onChange(event.target.value)}
      />
      {error || hint ? (
        <p
          id={`${id}-note`}
          className={error ? "text-danger text-xs" : "text-muted-foreground text-xs"}
        >
          {error ?? hint}
        </p>
      ) : null}
    </div>
  );
}

export function SwitchField({
  label,
  hint,
  checked,
  onChange,
  disabled = false,
}: {
  label: string;
  hint?: string | undefined;
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
}) {
  const id = useId();
  return (
    <div className="flex items-start gap-3">
      <Switch
        id={id}
        checked={checked}
        disabled={disabled}
        aria-describedby={hint ? `${id}-hint` : undefined}
        onCheckedChange={onChange}
        className="mt-0.5"
      />
      <div className="grid gap-0.5">
        <Label htmlFor={id}>{label}</Label>
        {hint ? (
          <p id={`${id}-hint`} className="text-muted-foreground text-xs">
            {hint}
          </p>
        ) : null}
      </div>
    </div>
  );
}

export function CheckboxSet<T extends string>({
  legend,
  options,
  value,
  onChange,
  hint,
  error,
}: {
  legend: string;
  options: readonly { value: T; label: string }[];
  value: readonly T[];
  onChange: (value: T[]) => void;
  hint?: string;
  error?: string | undefined;
}) {
  const id = useId();
  return (
    <FieldGroup legend={legend} id={id} error={error} {...(hint ? { hint } : {})}>
      <div className="flex flex-wrap gap-x-5 gap-y-2">
        {options.map((option) => (
          <div key={option.value} className="flex min-h-6 items-center gap-2">
            <Checkbox
              id={`${id}-${option.value}`}
              checked={value.includes(option.value)}
              onCheckedChange={(checked) =>
                onChange(
                  options
                    .map((one) => one.value)
                    .filter((one) =>
                      one === option.value ? checked === true : value.includes(one),
                    ),
                )
              }
            />
            <Label htmlFor={`${id}-${option.value}`} className="font-normal">
              {option.label}
            </Label>
          </div>
        ))}
      </div>
    </FieldGroup>
  );
}

/** Fields that belong together, with one hint or error for all of them. */
export function FieldGroup({
  legend,
  id,
  hint,
  error,
  children,
}: {
  legend: string;
  id: string;
  hint?: string;
  error?: string | undefined;
  children: ReactNode;
}) {
  return (
    <fieldset
      className="grid gap-2"
      aria-describedby={error || hint ? `${id}-group-note` : undefined}
    >
      <legend className="mb-2 font-medium text-sm">{legend}</legend>
      {children}
      {error || hint ? (
        <p
          id={`${id}-group-note`}
          className={error ? "text-danger text-xs" : "text-muted-foreground text-xs"}
        >
          {error ?? hint}
        </p>
      ) : null}
    </fieldset>
  );
}

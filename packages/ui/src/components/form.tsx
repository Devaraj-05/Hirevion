"use client";

import { type ReactNode, useId, useSyncExternalStore } from "react";
import {
  type Control,
  Controller,
  type ControllerRenderProps,
  type FieldPath,
  type FieldValues,
  FormProvider,
  type SubmitHandler,
  type UseFormReturn,
} from "react-hook-form";
import { cn } from "../lib/cn";
import { Button, type ButtonProps } from "./button";
import { Label } from "./input";

export interface FormProps<T extends FieldValues> {
  form: UseFormReturn<T>;
  onSubmit: SubmitHandler<T>;
  children: ReactNode;
  className?: string;
}

/**
 * A form wired to react-hook-form; the browser's own validation bubbles are turned off.
 * `method="post"` is for the moments before React hydrates, when a submit is the browser's own:
 * the default, GET, would put every field (a password too) in the address (ADR-0105).
 */
export function Form<T extends FieldValues>({ form, onSubmit, children, className }: FormProps<T>) {
  return (
    <FormProvider {...form}>
      <form
        method="post"
        noValidate
        onSubmit={form.handleSubmit(onSubmit)}
        className={cn("grid gap-4", className)}
      >
        {children}
      </form>
    </FormProvider>
  );
}

const subscribeToNothing = () => () => {};

/** False in the server's markup and until React has hydrated it, then true. */
function useHydrated(): boolean {
  return useSyncExternalStore(
    subscribeToNothing,
    () => true,
    () => false,
  );
}

/**
 * The submit button of a form in the page's first markup: it waits for hydration, so neither a
 * click nor Enter (which needs the default button enabled) submits before React can handle it.
 */
export function SubmitButton({ disabled, ...props }: Omit<ButtonProps, "type" | "asChild">) {
  const hydrated = useHydrated();
  return <Button type="submit" disabled={disabled || !hydrated} {...props} />;
}

export type FieldControlProps<
  T extends FieldValues,
  N extends FieldPath<T>,
> = ControllerRenderProps<T, N> & {
  id: string;
  "aria-invalid": boolean;
  "aria-describedby"?: string;
};

export interface FormFieldProps<T extends FieldValues, N extends FieldPath<T>> {
  control: Control<T>;
  name: N;
  label: string;
  description?: string;
  /** Render the control with the props that connect it to its label, description and error. */
  render: (field: FieldControlProps<T, N>) => ReactNode;
  className?: string;
}

export function FormField<T extends FieldValues, N extends FieldPath<T>>({
  control,
  name,
  label,
  description,
  render,
  className,
}: FormFieldProps<T, N>) {
  const id = useId();
  const descriptionId = `${id}-description`;
  const errorId = `${id}-error`;
  return (
    <Controller
      control={control}
      name={name}
      render={({ field, fieldState }) => {
        const message = fieldState.error?.message;
        const describedBy = [description ? descriptionId : null, message ? errorId : null]
          .filter(Boolean)
          .join(" ");
        return (
          <div className={cn("grid gap-1.5", className)}>
            <Label htmlFor={id}>{label}</Label>
            {render({
              ...field,
              id,
              "aria-invalid": Boolean(message),
              ...(describedBy ? { "aria-describedby": describedBy } : {}),
            })}
            {description ? (
              <p id={descriptionId} className="text-sm text-muted-foreground">
                {description}
              </p>
            ) : null}
            {message ? (
              <p id={errorId} role="alert" className="text-sm text-danger">
                {message}
              </p>
            ) : null}
          </div>
        );
      }}
    />
  );
}

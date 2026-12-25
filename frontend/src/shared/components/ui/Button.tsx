import { forwardRef } from "react";

export type ButtonVariant = "primary" | "secondary" | "danger";

const BASE =
  "inline-flex min-h-10 items-center justify-center gap-2 rounded-lg border px-4 py-2 text-sm font-semibold transition-colors duration-150 sm:min-h-9 " +
  "disabled:cursor-not-allowed disabled:opacity-60 aria-disabled:cursor-not-allowed aria-disabled:opacity-60";

const VARIANTS: Record<ButtonVariant, string> = {
  primary:
    "border-transparent bg-[var(--primary)] text-white hover:bg-[var(--primary-hover)]",
  secondary:
    "border-[var(--control-border)] bg-[var(--surface)] text-[var(--foreground)] hover:bg-[var(--surface-subtle)]",
  // For an action that deletes data.
  danger:
    "border-transparent bg-[var(--danger)] text-white hover:bg-[var(--danger-text)]",
};

export const Button = forwardRef<
  HTMLButtonElement,
  React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant }
>(function Button(
  { variant = "secondary", className = "", ...props },
  ref,
): React.JSX.Element {
  return (
    <button
      ref={ref}
      {...props}
      className={`${BASE} ${VARIANTS[variant]} ${className}`}
    />
  );
});

/** A link that looks like a button, for places the browser navigates to. */
export function ButtonLink({
  variant = "primary",
  className = "",
  ...props
}: React.AnchorHTMLAttributes<HTMLAnchorElement> & {
  variant?: ButtonVariant;
}): React.JSX.Element {
  return (
    <a {...props} className={`${BASE} ${VARIANTS[variant]} ${className}`} />
  );
}

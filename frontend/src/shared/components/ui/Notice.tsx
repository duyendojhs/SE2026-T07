import { forwardRef } from "react";

export type NoticeTone = "info" | "success" | "warning" | "danger";

const TONES: Record<NoticeTone, string> = {
  info: "border-[var(--border)] bg-[var(--primary-soft)] text-[var(--foreground)]",
  success:
    "border-[var(--success)] bg-[var(--success-soft)] text-[var(--success-text)]",
  warning:
    "border-[var(--warning)] bg-[var(--warning-soft)] text-[var(--warning-text)]",
  danger:
    "border-[var(--danger)] bg-[var(--danger-soft)] text-[var(--danger-text)]",
};

/** A boxed message. The caller gives the role, if it needs to be announced. */
export const Notice = forwardRef<
  HTMLDivElement,
  React.HTMLAttributes<HTMLDivElement> & { tone?: NoticeTone }
>(function Notice(
  { tone = "info", className = "", ...props },
  ref,
): React.JSX.Element {
  return (
    <div
      ref={ref}
      {...props}
      className={`rounded-lg border p-4 text-sm ${TONES[tone]} ${className}`}
    />
  );
});

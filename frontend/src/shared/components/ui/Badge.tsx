export type BadgeTone = "neutral" | "info" | "success" | "warning" | "danger";

const TONES: Record<BadgeTone, string> = {
  neutral: "bg-[var(--surface-subtle)] text-[var(--foreground)]",
  info: "bg-[var(--primary-soft)] text-[var(--primary)]",
  success: "bg-[var(--success-soft)] text-[var(--success-text)]",
  warning: "bg-[var(--warning-soft)] text-[var(--warning-text)]",
  danger: "bg-[var(--danger-soft)] text-[var(--danger-text)]",
};

export function Badge({
  tone = "neutral",
  className = "",
  ...props
}: React.HTMLAttributes<HTMLSpanElement> & {
  tone?: BadgeTone;
}): React.JSX.Element {
  return (
    <span
      {...props}
      className={`inline-block rounded-md px-2 py-0.5 text-xs font-semibold ${TONES[tone]} ${className}`}
    />
  );
}

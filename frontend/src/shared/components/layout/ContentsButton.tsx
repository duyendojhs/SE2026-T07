import { PanelRight } from "lucide-react";

/** Shows or hides a contents list beside a long page, on wide screens only. */
export function ContentsButton({
  open,
  onClick,
  className = "",
}: {
  open: boolean;
  onClick: () => void;
  className?: string;
}): React.JSX.Element {
  return (
    <button
      type="button"
      aria-label="Contents list"
      aria-pressed={open}
      onClick={onClick}
      className={`hidden size-9 items-center justify-center rounded-lg border border-[var(--control-border)] bg-[var(--surface)] hover:bg-[var(--surface-subtle)] aria-pressed:text-[var(--primary)] xl:flex ${className}`}
    >
      <PanelRight aria-hidden="true" size={18} />
    </button>
  );
}

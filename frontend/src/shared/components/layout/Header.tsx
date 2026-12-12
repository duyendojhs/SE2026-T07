import { Menu } from "lucide-react";
import type { RefObject } from "react";
export function Header({
  open,
  onOpen,
  menuButtonRef,
}: {
  open: boolean;
  onOpen: () => void;
  menuButtonRef: RefObject<HTMLButtonElement>;
}): React.JSX.Element {
  return (
    <header className="surface shell-border flex items-center gap-4 border-b px-6 py-4">
      <button
        ref={menuButtonRef}
        type="button"
        aria-label="Open navigation"
        aria-expanded={open}
        aria-controls="mobile-navigation"
        onClick={onOpen}
        className="rounded p-2 lg:hidden"
      >
        <Menu aria-hidden="true" />
      </button>
      <span className="text-sm font-semibold">GitHub Project Coach</span>
    </header>
  );
}

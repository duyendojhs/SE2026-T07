import { Menu } from "lucide-react";
import type { RefObject } from "react";
import { Account } from "./Account";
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
    <header className="surface shell-border flex min-h-14 flex-wrap items-center gap-x-3 gap-y-2 border-b px-4 py-2 sm:gap-x-4 sm:px-6">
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
      <span className="min-w-20 flex-1 text-sm font-semibold lg:hidden">
        GitHub Project Coach
      </span>
      <Account />
    </header>
  );
}

import { Menu } from "lucide-react";
import type { RefObject } from "react";
import { AccountSlot } from "./AccountSlot";
import { ProductMark } from "@/shared/components/ui/ProductMark";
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
    <header className="surface shell-border flex min-h-14 items-center gap-3 border-b px-4 py-2 lg:hidden">
      <button
        ref={menuButtonRef}
        type="button"
        aria-label="Open navigation"
        aria-expanded={open}
        aria-controls="mobile-navigation"
        onClick={onOpen}
        className="flex size-10 shrink-0 items-center justify-center rounded-lg border border-[var(--control-border)] hover:bg-[var(--surface-subtle)]"
      >
        <Menu aria-hidden="true" size={20} />
      </button>
      <span className="flex flex-1 items-center gap-2 whitespace-nowrap font-semibold">
        <ProductMark className="size-7" />
        {/* The account gives way first; with no room left, the name does too. */}
        <span className="max-[319px]:sr-only">Project Coach</span>
      </span>
      <AccountSlot />
    </header>
  );
}

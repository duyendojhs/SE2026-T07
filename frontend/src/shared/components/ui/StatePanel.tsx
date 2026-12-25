import type { LucideIcon } from "lucide-react";
import { Card } from "./Card";

/** A page or panel that has nothing to show but what happened and what next. */
export function StatePanel({
  icon: Icon,
  children,
}: {
  icon?: LucideIcon;
  children: React.ReactNode;
}): React.JSX.Element {
  return (
    <Card>
      <div className="mx-auto flex max-w-prose flex-col items-center py-6 text-center">
        {Icon ? (
          <span className="mb-4 flex size-11 items-center justify-center rounded-full bg-[var(--primary-soft)] text-[var(--primary)]">
            <Icon aria-hidden="true" className="size-5" />
          </span>
        ) : null}
        {children}
      </div>
    </Card>
  );
}

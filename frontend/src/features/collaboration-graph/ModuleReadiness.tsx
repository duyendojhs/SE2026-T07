import type { ReadinessModuleRow } from "@/shared/api/types";
import { Badge } from "@/shared/components/ui/Badge";
import { ButtonLink } from "@/shared/components/ui/Button";
import { Panel } from "@/shared/components/ui/Panel";
import { isSingleTouchModule } from "./model";

const counted = (count: number, one: string, many: string): string =>
  `${count} ${count === 1 ? one : many}`;

/** Modules at risk first, each group in the order given. */
export function ModuleReadiness({
  modules,
  headingRef,
}: {
  modules: ReadinessModuleRow[];
  headingRef: React.Ref<HTMLHeadingElement>;
}): React.JSX.Element {
  const ordered = [
    ...modules.filter(isSingleTouchModule),
    ...modules.filter((row) => !isSingleTouchModule(row)),
  ];
  return (
    <Panel>
      <h2 ref={headingRef} tabIndex={-1} className="text-base font-semibold">
        Module readiness
      </h2>
      <p className="muted mt-1 text-xs">
        Modules with one author and no reviews come first. Counts cover pull
        requests by people, not bots.
      </p>
      <ul className="mt-3 space-y-2 text-sm">
        {ordered.map((row) => {
          const atRisk = isSingleTouchModule(row);
          return (
            <li
              key={row.module}
              className={`flex flex-wrap items-center justify-between gap-2 rounded-lg border p-3 ${
                atRisk
                  ? "border-[var(--warning)]"
                  : "border-[var(--border)] bg-[var(--surface-subtle)]"
              }`}
            >
              <div className="min-w-0">
                <p className="flex flex-wrap items-center gap-2">
                  <span className="break-all font-mono text-xs font-semibold">
                    {row.module}
                  </span>
                  {atRisk ? (
                    <Badge tone="warning">Single-touch risk</Badge>
                  ) : null}
                </p>
                <p className="muted mt-1 text-xs tabular-nums">
                  {counted(row.author_count, "author", "authors")} ·{" "}
                  {counted(row.review_count, "review", "reviews")} ·{" "}
                  {counted(row.pr_count, "pull request", "pull requests")}
                </p>
              </div>
              {atRisk ? (
                <ButtonLink href="/coaching">
                  Plan intervention
                  <span className="sr-only"> for {row.module}</span>
                </ButtonLink>
              ) : (
                <span className="text-xs text-[var(--success-text)]">
                  Shared / reviewed
                </span>
              )}
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}

"use client";

import { useApi } from "@/shared/api/useApi";
import type { WeeklySummaryPayload } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";

const STATUS_LABEL: Record<WeeklySummaryPayload["status"], string> = {
  llm: "LLM",
  template: "Template",
  refusal: "Refusal",
};

const STATUS_CLASS: Record<WeeklySummaryPayload["status"], string> = {
  llm: "bg-emerald-100 text-emerald-900",
  template: "bg-blue-100 text-blue-900",
  refusal: "bg-slate-200 text-slate-900",
};

function WeeklySummaryContent({ slug }: { slug: string }): React.JSX.Element {
  const { data, error, loading, reload } = useApi<WeeklySummaryPayload>(
    `/api/v1/tenants/${slug}/weekly-summary`,
  );

  if (loading) return <p role="status">Loading weekly summary…</p>;
  if (error) {
    return (
      <Panel>
        <p>{error}</p>
        <button
          type="button"
          onClick={reload}
          className="mt-4 rounded border border-[var(--border)] px-4 py-2"
        >
          Retry
        </button>
      </Panel>
    );
  }
  if (!data) return <Panel>No summary available.</Panel>;

  return (
    <div className="space-y-6">
      <Panel>
        <div className="flex flex-wrap items-center gap-3">
          <span
            className={`rounded px-2 py-1 text-xs font-semibold ${STATUS_CLASS[data.status]}`}
            data-testid="summary-status"
          >
            {STATUS_LABEL[data.status]}
          </span>
          <span className="muted text-sm">Provider: {data.provider}</span>
        </div>
        <p className="mt-4 leading-relaxed" data-testid="summary-text">
          {data.text}
        </p>
      </Panel>
      <Panel>
        <h2 className="text-xl font-semibold">Citations</h2>
        {data.citations.length === 0 ? (
          <p className="muted mt-3">No facts were cited in this summary.</p>
        ) : (
          <ul className="mt-3 space-y-2">
            {data.citations.map((citation) => (
              <li key={citation.fact_id} className="text-sm">
                <span className="font-semibold">[{citation.fact_id}]</span>{" "}
                {citation.text}
              </li>
            ))}
          </ul>
        )}
        <p className="muted mt-4 text-sm">
          The summary only interprets code-computed facts. It never names a
          person and falls back to a deterministic template when the model is
          unavailable or invalid.
        </p>
      </Panel>
    </div>
  );
}

export function WeeklySummaryView(): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug }) => <WeeklySummaryContent slug={slug} />}
    </RequireTenant>
  );
}

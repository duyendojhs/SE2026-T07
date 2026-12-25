"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useApi } from "@/shared/api/useApi";
import type {
  CollaborationGraphPayload,
  CollaborationNode,
  ReadinessMapPayload,
} from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";
import { CollaborationGraphSvg } from "./CollaborationGraphSvg";
import {
  edgeCountText,
  edgeKindLabel,
  edgeSummaryText,
  isSingleTouchModule,
  REVIEW_KIND_LABEL,
  summarizeCollaborationGraph,
  type CollaborationSummary,
} from "./model";
import { Button } from "@/shared/components/ui/Button";
import { Badge } from "@/shared/components/ui/Badge";

function resolveNodeLabel(
  nodesById: ReadonlyMap<string, CollaborationNode>,
  id: string,
): string {
  return nodesById.get(id)?.label ?? id;
}

function GuardrailBanner({
  summary,
}: {
  summary: CollaborationSummary;
}): React.JSX.Element {
  if (summary.teamSizeBand === "empty") {
    return (
      <Panel>
        <div
          role="note"
          aria-label="No visible consented members notice"
          className="space-y-1 text-sm"
        >
          <p className="inline-block rounded bg-[var(--warning-soft)] px-2 py-1 text-xs font-semibold text-[var(--warning-text)]">
            No visible consented members
          </p>
          <p className="muted leading-relaxed">
            Module metadata is shown without individual attribution. Absence of
            a member may reflect missing contribution-map consent rather than
            zero activity. Total tenant membership is not reported by this API.
            Centrality and rankings are hidden below 6 members and are not
            computed.
          </p>
        </div>
      </Panel>
    );
  }
  if (summary.teamSizeBand === "illustrative") {
    return (
      <Panel>
        <div
          role="note"
          aria-label="Small-team illustrative notice"
          className="space-y-1 text-sm"
        >
          <p className="inline-block rounded bg-[var(--warning-soft)] px-2 py-1 text-xs font-semibold text-[var(--warning-text)]">
            Illustrative only (3–5 visible consented members)
          </p>
          <p className="muted leading-relaxed">
            Showing {summary.visibleMemberCount} visible consented members.
            Total tenant membership is not reported by this API. Use this view
            for team discussion only. Absence of a member may reflect missing
            contribution-map consent rather than zero activity. Centrality and
            rankings are hidden below 6 members and are not computed.
          </p>
        </div>
      </Panel>
    );
  }
  if (summary.teamSizeBand === "limited") {
    return (
      <Panel>
        <div
          role="note"
          aria-label="Limited sample notice"
          className="space-y-1 text-sm"
        >
          <p className="inline-block rounded bg-[var(--warning-soft)] px-2 py-1 text-xs font-semibold text-[var(--warning-text)]">
            Limited sample ({summary.visibleMemberCount} visible consented{" "}
            {summary.visibleMemberCount === 1 ? "member" : "members"})
          </p>
          <p className="muted leading-relaxed">
            Fewer than 3 visible consented members are shown. Total tenant
            membership is not reported by this API. Absence of a member may
            reflect missing contribution-map consent rather than zero activity.
            Centrality and rankings are hidden below 6 members and are not
            computed.
          </p>
        </div>
      </Panel>
    );
  }
  return (
    <p className="muted text-sm leading-relaxed">
      Showing {summary.visibleMemberCount} visible consented members. Total
      tenant membership is not reported by this API. Centrality and individual
      rankings are not computed or displayed. Absence of a member may reflect
      missing contribution-map consent rather than zero activity.
    </p>
  );
}

function CollaborationGraphContent({
  slug,
}: {
  slug: string;
}): React.JSX.Element {
  const graphApi = useApi<CollaborationGraphPayload>(
    `/api/v1/tenants/${slug}/collaboration-graph`,
  );
  const readinessApi = useApi<ReadinessMapPayload>(
    `/api/v1/tenants/${slug}/readiness-map`,
  );
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const detailsRef = useRef<HTMLDivElement>(null);
  const pendingFocusRef = useRef<"graph" | "readiness" | null>(null);
  const graphRetryRef = useRef<HTMLButtonElement>(null);
  const readinessRetryRef = useRef<HTMLButtonElement>(null);
  const networkHeadingRef = useRef<HTMLHeadingElement>(null);
  const readinessHeadingRef = useRef<HTMLHeadingElement>(null);
  const emptyStateRef = useRef<HTMLParagraphElement>(null);

  // A retry button disappears while loading; put focus back when it ends.
  useEffect(() => {
    const pending = pendingFocusRef.current;
    if (!pending || graphApi.loading) return;
    if (pending === "readiness" && readinessApi.loading) return;
    pendingFocusRef.current = null;
    // Do not pull focus back if the user moved on while it was loading.
    if (document.activeElement !== document.body) return;
    const loaded = networkHeadingRef.current ?? emptyStateRef.current;
    const target =
      pending === "graph"
        ? (graphRetryRef.current ?? loaded)
        : (readinessRetryRef.current ?? readinessHeadingRef.current ?? loaded);
    target?.focus();
  }, [graphApi.loading, readinessApi.loading]);

  const retryReadiness = (): void => {
    pendingFocusRef.current = "readiness";
    readinessApi.reload();
  };

  // The details stick to the bottom of the viewport, so keep focus above them.
  useLayoutEffect(() => {
    const panel = detailsRef.current;
    if (!selectedNodeId || !panel) return;
    const root = document.documentElement;
    // The panel height follows the viewport and text wrapping, so keep measuring.
    const updatePadding = (): void => {
      root.style.scrollPaddingBottom = `${panel.offsetHeight + 8}px`;
    };
    updatePadding();
    window.addEventListener("resize", updatePadding);
    const observer =
      typeof ResizeObserver === "function"
        ? new ResizeObserver(updatePadding)
        : null;
    observer?.observe(panel);
    const active = document.activeElement;
    if (
      active &&
      !panel.contains(active) &&
      active.getBoundingClientRect().bottom > panel.getBoundingClientRect().top
    ) {
      active.scrollIntoView?.({ block: "nearest" });
    }
    return () => {
      window.removeEventListener("resize", updatePadding);
      observer?.disconnect();
      root.style.scrollPaddingBottom = "";
    };
  }, [selectedNodeId]);

  if (graphApi.loading) {
    return <p role="status">Loading collaboration graph…</p>;
  }

  if (graphApi.error) {
    return (
      <Panel>
        <p role="alert">{graphApi.error}</p>
        <Button
          ref={graphRetryRef}
          type="button"
          onClick={() => {
            pendingFocusRef.current = "graph";
            graphApi.reload();
            readinessApi.reload();
          }}
          className="mt-4"
        >
          Retry
        </Button>
      </Panel>
    );
  }

  if (!graphApi.data) {
    return <Panel>No collaboration graph data.</Panel>;
  }

  const summary = summarizeCollaborationGraph(graphApi.data, readinessApi.data);
  const nodesById = new Map<string, CollaborationNode>();
  for (const node of [...summary.memberNodes, ...summary.moduleNodes]) {
    nodesById.set(node.id, node);
  }
  const activeSelectedId =
    selectedNodeId && nodesById.has(selectedNodeId) ? selectedNodeId : null;
  const selectedNode = activeSelectedId
    ? (nodesById.get(activeSelectedId) ?? null)
    : null;

  const toggleNode = (nodeId: string): void => {
    setSelectedNodeId((prev) => (prev === nodeId ? null : nodeId));
  };

  const selectedEdges = activeSelectedId
    ? summary.edges.filter(
        (edge) =>
          edge.source === activeSelectedId || edge.target === activeSelectedId,
      )
    : [];

  if (summary.memberNodes.length === 0 && summary.moduleNodes.length === 0) {
    return (
      <div className="space-y-6">
        <Panel>
          <p ref={emptyStateRef} tabIndex={-1} className="muted">
            No collaboration graph data is available yet. Members appear after
            they opt in to contribution-map consent and repository metadata is
            synced.
          </p>
          <a
            href="/settings/consents"
            className="mt-3 inline-block font-semibold underline"
          >
            Open consent settings
          </a>
        </Panel>
        {readinessApi.error && (
          <Panel>
            <p role="alert" className="text-sm">
              Module readiness unavailable: {readinessApi.error}
            </p>
            <Button
              ref={readinessRetryRef}
              type="button"
              onClick={retryReadiness}
              className="mt-3"
            >
              Retry readiness
            </Button>
          </Panel>
        )}
      </div>
    );
  }

  const allNodes = [...summary.memberNodes, ...summary.moduleNodes];

  return (
    <div className="space-y-6">
      <GuardrailBanner summary={summary} />

      {readinessApi.loading && (
        <p role="status" className="muted text-sm">
          Loading module readiness data…
        </p>
      )}
      {readinessApi.error && (
        <Panel>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p role="alert" className="text-sm">
              Module readiness could not be loaded ({readinessApi.error}).
              Single-touch highlighting is unavailable until readiness loads.
            </p>
            <Button
              ref={readinessRetryRef}
              type="button"
              onClick={retryReadiness}
            >
              Retry readiness
            </Button>
          </div>
        </Panel>
      )}
      {!readinessApi.loading &&
        !readinessApi.error &&
        readinessApi.data &&
        !readinessApi.data.enabled && (
          <Panel>
            <p className="muted text-sm">
              Module readiness is disabled because changed-file path metadata is
              unavailable. Review relationships remain shown without fabricated
              module nodes.
            </p>
          </Panel>
        )}
      {!readinessApi.loading &&
        !readinessApi.error &&
        readinessApi.data?.enabled &&
        summary.sortedReadinessModules.length === 0 && (
          <Panel>
            <p className="muted text-sm">
              No human-authored module metadata is available for readiness
              highlighting. Single-touch risk cannot be evaluated from bot-only
              or unattributed files.
            </p>
          </Panel>
        )}

      <Panel>
        <div className="space-y-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2
              ref={networkHeadingRef}
              tabIndex={-1}
              className="text-base font-semibold"
            >
              Network view
            </h2>
            <span className="muted text-xs">
              {summary.visibleMemberCount} visible consented{" "}
              {summary.visibleMemberCount === 1 ? "member" : "members"} ·{" "}
              {summary.moduleNodes.length}{" "}
              {summary.moduleNodes.length === 1 ? "module" : "modules"} ·{" "}
              {summary.edges.length}{" "}
              {summary.edges.length === 1 ? "relationship" : "relationships"}
            </span>
          </div>

          <CollaborationGraphSvg
            summary={summary}
            selectedNodeId={activeSelectedId}
            onSelectNode={toggleNode}
            onClearSelection={() => setSelectedNodeId(null)}
          />

          <div className="space-y-2 pt-2">
            <p className="muted text-xs">
              Select a member or module to inspect connected relationships
              (useful on keyboard or small screens):
            </p>
            <div className="flex flex-wrap gap-2">
              {allNodes.map((node) => {
                const isSelected = activeSelectedId === node.id;
                const isRisk =
                  node.kind === "module" &&
                  summary.singleTouchModules.has(node.label);
                return (
                  <button
                    key={node.id}
                    type="button"
                    aria-pressed={isSelected}
                    onClick={() => toggleNode(node.id)}
                    onKeyDown={(e) => {
                      if (e.key === "Escape") {
                        e.preventDefault();
                        setSelectedNodeId(null);
                      }
                    }}
                    className={`max-w-full break-all rounded border px-3 py-2 text-left text-xs font-medium sm:py-1.5 ${
                      isSelected
                        ? "border-[var(--primary)] bg-[var(--primary)] text-white"
                        : isRisk
                          ? "border-[var(--warning)] bg-[var(--warning-soft)] text-[var(--warning-text)]"
                          : "border-[var(--border)] bg-[var(--surface)] text-[var(--foreground)]"
                    }`}
                  >
                    {node.kind === "module"
                      ? `Module: ${node.label}`
                      : node.label}
                    {isRisk ? " (single-touch)" : ""}
                  </button>
                );
              })}
              {activeSelectedId && (
                <Button
                  type="button"
                  onClick={(event) => {
                    // This button unmounts, so hand focus to the node's button.
                    event.currentTarget.parentElement
                      ?.querySelector<HTMLButtonElement>(
                        '[aria-pressed="true"]',
                      )
                      ?.focus();
                    setSelectedNodeId(null);
                  }}
                >
                  Clear selection
                </Button>
              )}
            </div>
          </div>

          <div
            ref={detailsRef}
            role="status"
            aria-live="polite"
            className={selectedNode ? "sticky bottom-0 z-10" : undefined}
          >
            {selectedNode ? (
              <div
                role="region"
                aria-label="Selection details"
                tabIndex={0}
                className="max-h-[40vh] overflow-y-auto rounded-lg border border-[var(--border)] bg-[var(--primary-soft)] p-4 text-sm shadow-lg focus-visible:outline-offset-[-3px]"
              >
                <p className="flex flex-wrap items-center gap-2 break-words font-semibold">
                  <span>
                    {selectedNode.kind === "module" ? "Module" : "Member"}:{" "}
                    {selectedNode.label}
                  </span>
                  {selectedNode.kind === "module" &&
                    summary.singleTouchModules.has(selectedNode.label) && (
                      <Badge tone="warning">Single-touch risk</Badge>
                    )}
                </p>
                {selectedEdges.length === 0 ? (
                  <p className="muted mt-1">
                    No recorded relationships for this node yet.
                  </p>
                ) : (
                  <ul className="mt-2 list-disc space-y-1 pl-5">
                    {selectedEdges.map((edge) => (
                      <li
                        key={`${edge.kind}:${edge.source}->${edge.target}`}
                        className="break-words"
                      >
                        {edge.kind !== "review" && (
                          <span className="font-medium">
                            {edgeKindLabel(edge.kind)}:{" "}
                          </span>
                        )}
                        {edgeSummaryText(
                          edge.kind,
                          resolveNodeLabel(nodesById, edge.source),
                          resolveNodeLabel(nodesById, edge.target),
                          edge.count,
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ) : (
              <span className="sr-only">No node selected.</span>
            )}
          </div>

          <p className="muted text-xs leading-relaxed">
            Node sizes are uniform and positions are sorted alphabetically.
            Authored-in-module counts represent changed-file rows, not distinct
            PRs. Co-change counts reflect distinct PRs touching both modules.
          </p>
        </div>
      </Panel>

      <Panel>
        <h2 className="mb-3 text-base font-semibold">Relationships</h2>
        {summary.edges.length === 0 ? (
          <p className="muted text-sm">
            No collaboration relationships recorded yet.
          </p>
        ) : (
          <>
            <ul className="space-y-2 text-sm sm:hidden">
              {summary.edges.map((edge) => (
                <li
                  key={`card-${edge.kind}:${edge.source}->${edge.target}`}
                  className="rounded-lg border border-[var(--border)] p-3"
                >
                  <p className="font-medium">{edgeKindLabel(edge.kind)}</p>
                  {edge.kind === "review" ? (
                    <p className="mt-0.5 break-words text-[var(--foreground)]">
                      {edgeSummaryText(
                        edge.kind,
                        resolveNodeLabel(nodesById, edge.source),
                        resolveNodeLabel(nodesById, edge.target),
                        edge.count,
                      )}
                    </p>
                  ) : (
                    <>
                      <p className="mt-0.5 break-words text-[var(--foreground)]">
                        {resolveNodeLabel(nodesById, edge.source)} →{" "}
                        {resolveNodeLabel(nodesById, edge.target)}
                      </p>
                      <p className="muted mt-0.5 text-xs">
                        {edgeCountText(edge.kind, edge.count)}
                      </p>
                    </>
                  )}
                </li>
              ))}
            </ul>
            <div className="hidden overflow-x-auto sm:block">
              <table className="w-full text-left text-sm">
                <caption className="sr-only">
                  Accessible list of collaboration graph relationships
                </caption>
                <thead>
                  <tr className="border-b border-[var(--border)]">
                    <th className="py-2 pr-4">Relationship</th>
                    <th className="py-2 pr-4">From</th>
                    <th className="py-2 pr-4">To</th>
                    <th className="py-2">Count</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.edges.map((edge) => (
                    <tr
                      key={`row-${edge.kind}:${edge.source}->${edge.target}`}
                      className="border-b border-[var(--border)]"
                    >
                      <td className="py-2 pr-4">
                        {edge.kind === "review"
                          ? REVIEW_KIND_LABEL
                          : edgeKindLabel(edge.kind)}
                      </td>
                      <td className="break-words py-2 pr-4">
                        {resolveNodeLabel(nodesById, edge.source)}
                      </td>
                      <td className="break-words py-2 pr-4">
                        {resolveNodeLabel(nodesById, edge.target)}
                      </td>
                      <td className="whitespace-nowrap py-2">
                        {edgeCountText(edge.kind, edge.count)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </Panel>

      {summary.sortedReadinessModules.length > 0 && (
        <Panel>
          <div className="mb-3 space-y-1">
            <h2
              ref={readinessHeadingRef}
              tabIndex={-1}
              className="text-base font-semibold"
            >
              Module readiness
            </h2>
            <p className="muted text-xs">
              Aggregate non-bot counts across PR files. Modules with 1 author
              and 0 reviews are highlighted as single-touch risk.
            </p>
          </div>
          <>
            <ul className="space-y-2 text-sm sm:hidden">
              {summary.sortedReadinessModules.map((row) => {
                const singleTouch = isSingleTouchModule(row);
                return (
                  <li
                    key={`card-mod-${row.module}`}
                    className="space-y-1.5 rounded-lg border border-[var(--border)] p-3"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="break-words font-medium">
                        {row.module}
                      </span>
                      {singleTouch ? (
                        <Badge tone="warning">Single-touch risk</Badge>
                      ) : (
                        <span className="muted text-xs">Shared / reviewed</span>
                      )}
                    </div>
                    <p className="muted text-xs">
                      Authors: {row.author_count} · Reviews: {row.review_count}{" "}
                      · PRs: {row.pr_count}
                    </p>
                  </li>
                );
              })}
            </ul>
            <div className="hidden overflow-x-auto sm:block">
              <table className="w-full text-left text-sm">
                <caption className="sr-only">
                  Module readiness counts and single-touch status
                </caption>
                <thead>
                  <tr className="border-b border-[var(--border)]">
                    <th className="py-2 pr-4">Module</th>
                    <th className="py-2 pr-4">Authors</th>
                    <th className="py-2 pr-4">Reviews</th>
                    <th className="py-2 pr-4">PRs</th>
                    <th className="py-2">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.sortedReadinessModules.map((row) => {
                    const singleTouch = isSingleTouchModule(row);
                    return (
                      <tr
                        key={row.module}
                        className="border-b border-[var(--border)]"
                      >
                        <td className="break-words py-2 pr-4 font-medium">
                          {row.module}
                        </td>
                        <td className="py-2 pr-4">{row.author_count}</td>
                        <td className="py-2 pr-4">{row.review_count}</td>
                        <td className="py-2 pr-4">{row.pr_count}</td>
                        <td className="whitespace-nowrap py-2">
                          {singleTouch ? (
                            <Badge tone="warning">Single-touch risk</Badge>
                          ) : (
                            <span className="muted text-xs">
                              Shared / reviewed
                            </span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </>
        </Panel>
      )}
    </div>
  );
}

export function CollaborationGraphView(): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug }) => <CollaborationGraphContent key={slug} slug={slug} />}
    </RequireTenant>
  );
}

"use client";

import Link from "next/link";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { CardShape, Loading, Shape } from "@/shared/components/ui/Loading";
import { useApi } from "@/shared/api/useApi";
import type {
  CollaborationGraphPayload,
  CollaborationNode,
  ReadinessMapPayload,
} from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";
import { Notice } from "@/shared/components/ui/Notice";
import { CollaborationGraphSvg } from "./CollaborationGraphSvg";
import { ModuleReadiness } from "./ModuleReadiness";
import { needsFullWidth, ReviewTable } from "./ReviewTable";
import {
  edgeCountText,
  edgeKindLabel,
  edgeSummaryText,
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

const ABSENCE =
  "No one is ranked or scored. A member who is missing may not have agreed to the contribution map; it does not mean they did nothing.";

function GuardrailBanner({
  summary,
}: {
  summary: CollaborationSummary;
}): React.JSX.Element {
  const count = summary.visibleMemberCount;
  const members = `${count} ${count === 1 ? "member" : "members"}`;
  if (summary.teamSizeBand === "standard") {
    return (
      <p className="muted text-sm">
        Showing {members}. {ABSENCE}
      </p>
    );
  }
  const [label, title, detail] = {
    empty: [
      "No members to show notice",
      "No members to show",
      "Modules are shown without individual attribution. ",
    ],
    limited: ["Limited sample notice", `Limited sample (${members})`, ""],
    illustrative: [
      "Small-team illustrative notice",
      `Illustrative only (${members})`,
      "",
    ],
  }[summary.teamSizeBand];
  return (
    <Panel>
      <div
        role="note"
        aria-label={label}
        className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm"
      >
        <Badge tone="warning">{title}</Badge>
        <p className="muted min-w-0">
          {detail}
          {ABSENCE}
        </p>
      </div>
    </Panel>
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
  const [networkOpen, setNetworkOpen] = useState(false);
  const detailsRef = useRef<HTMLDivElement>(null);
  const chipsRef = useRef<HTMLDivElement>(null);
  const pendingFocusRef = useRef<"graph" | "readiness" | null>(null);
  const graphRetryRef = useRef<HTMLButtonElement>(null);
  const readinessRetryRef = useRef<HTMLButtonElement>(null);
  const reviewRef = useRef<HTMLDivElement>(null);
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
    // The top of what has loaded.
    const loaded =
      reviewRef.current?.querySelector("h2") ?? emptyStateRef.current;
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

  // The review table stays in view beside the longer module list, unless its
  // card is taller than the window: what stuck out below could never be read.
  const [reviewStays, setReviewStays] = useState(false);
  useLayoutEffect(() => {
    const card = reviewRef.current;
    if (!card || typeof ResizeObserver === "undefined") return;
    // 24 px is the `top-6` it sticks at.
    const measure = (): void =>
      setReviewStays(card.offsetHeight + 24 <= window.innerHeight);
    measure();
    window.addEventListener("resize", measure);
    const observer = new ResizeObserver(measure);
    observer.observe(card);
    return () => {
      window.removeEventListener("resize", measure);
      observer.disconnect();
    };
  }, [graphApi.loading]);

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
    return (
      <Loading label="Loading collaboration graph…">
        <Shape className="h-10 max-w-xl" />
        <div className="grid gap-6 xl:grid-cols-2">
          <CardShape body="h-72" />
          <CardShape body="h-72" />
        </div>
      </Loading>
    );
  }

  if (graphApi.error) {
    return (
      <Panel>
        <Notice tone="danger">
          <p role="alert">{graphApi.error}</p>
        </Notice>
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
          <Link
            href="/settings/consents"
            className="mt-3 inline-flex min-h-6 items-center font-semibold text-[var(--primary)] underline"
          >
            Open consent settings
          </Link>
        </Panel>
        {readinessApi.error && (
          <Panel>
            <Notice tone="danger">
              <p role="alert" className="text-sm">
                Module readiness unavailable: {readinessApi.error}
              </p>
            </Notice>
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

  // Clearing from outside the list unmounts what has focus, so hand it to the
  // selected member's or module's button first.
  const clearToButton = (): void => {
    chipsRef.current
      ?.querySelector<HTMLButtonElement>('[aria-pressed="true"]')
      ?.focus();
    setSelectedNodeId(null);
  };

  return (
    <div className="space-y-6">
      <GuardrailBanner summary={summary} />

      {/* One column when the review table needs the whole width. */}
      <div
        className={`grid grid-cols-1 items-start gap-6 ${needsFullWidth(summary.memberNodes) ? "" : "xl:grid-cols-2"}`}
      >
        <div
          ref={reviewRef}
          className={`min-w-0 ${reviewStays ? "xl:sticky xl:top-6" : ""}`}
        >
          <ReviewTable members={summary.memberNodes} edges={summary.edges} />
        </div>
        <div className="min-w-0 space-y-6">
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
                  Single-touch highlighting is unavailable until readiness
                  loads.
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
                  Module readiness is disabled because changed-file path
                  metadata is unavailable. Review relationships remain shown
                  without fabricated module nodes.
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
                  highlighting. Single-touch risk cannot be evaluated from
                  bot-only or unattributed files.
                </p>
              </Panel>
            )}

          {summary.sortedReadinessModules.length > 0 && (
            <ModuleReadiness
              modules={summary.sortedReadinessModules}
              headingRef={readinessHeadingRef}
            />
          )}
        </div>
      </div>

      <Panel>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <h2
              ref={networkHeadingRef}
              tabIndex={-1}
              className="text-base font-semibold"
            >
              Network view
            </h2>
            <p className="muted text-xs">
              Select a member or module to highlight its connections.
            </p>
          </div>
          <Button
            type="button"
            aria-expanded={networkOpen}
            aria-controls="network-view"
            onClick={() => {
              setNetworkOpen(!networkOpen);
              setSelectedNodeId(null);
            }}
          >
            {networkOpen ? "Hide network graph" : "Show network graph"}
          </Button>
        </div>

        <div id="network-view">
          {networkOpen ? (
            <div className="mt-4 space-y-4">
              <p>
                <span className="muted text-xs">
                  {summary.visibleMemberCount}{" "}
                  {summary.visibleMemberCount === 1 ? "member" : "members"} ·{" "}
                  {summary.moduleNodes.length}{" "}
                  {summary.moduleNodes.length === 1 ? "module" : "modules"} ·{" "}
                  {summary.edges.length}{" "}
                  {summary.edges.length === 1
                    ? "relationship"
                    : "relationships"}
                </span>
              </p>

              <CollaborationGraphSvg
                summary={summary}
                selectedNodeId={activeSelectedId}
                onSelectNode={toggleNode}
                onClearSelection={() => setSelectedNodeId(null)}
              />

              <div className="space-y-2 pt-2">
                <p className="muted text-xs">
                  Select a member or module to see its relationships (useful on
                  keyboard or small screens):
                </p>
                <div ref={chipsRef} className="flex flex-wrap gap-2">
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
                              : "border-[var(--control-border)] bg-[var(--surface)] text-[var(--foreground)]"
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
                    <Button type="button" onClick={clearToButton}>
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
                    onKeyDown={(event) => {
                      if (event.key !== "Escape") return;
                      event.preventDefault();
                      clearToButton();
                    }}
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
                        No recorded relationships here yet.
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
                  <span className="sr-only">Nothing selected.</span>
                )}
              </div>

              <p className="muted text-xs leading-relaxed">
                All circles and squares are the same size, listed A to Z.
                “Authored in module” counts changed files, so one pull request
                can count more than once. “Co-change” counts the pull requests
                that changed both modules.
              </p>
              <div>
                <h3 className="mb-3 text-sm font-semibold">Relationships</h3>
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
                          <p className="font-medium">
                            {edgeKindLabel(edge.kind)}
                          </p>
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
                    <div
                      role="region"
                      aria-label="Relationships"
                      tabIndex={0}
                      className="relative hidden overflow-x-auto rounded focus-visible:outline-offset-2 sm:block"
                    >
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
              </div>
            </div>
          ) : null}
        </div>
      </Panel>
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

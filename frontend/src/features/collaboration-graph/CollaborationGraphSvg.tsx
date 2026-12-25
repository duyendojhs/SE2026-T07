"use client";

import { useId } from "react";
import type { KeyboardEvent } from "react";
import { ScrollableTableRegion } from "@/shared/components/ui/ScrollableTableRegion";
import type { CollaborationEdgeKind } from "@/shared/api/types";
import {
  buildBipartiteLayout,
  edgeSummaryText,
  getEdgeBadgeRect,
  resolveVisibleBadges,
  REVIEW_KIND_LABEL,
  type CollaborationSummary,
  type PositionedNode,
} from "./model";

interface EdgeStyle {
  stroke: string;
  strokeDasharray?: string;
  markerEnd?: string;
}

export function CollaborationGraphSvg({
  summary,
  selectedNodeId,
  onSelectNode,
  onClearSelection,
}: {
  summary: CollaborationSummary;
  selectedNodeId: string | null;
  onSelectNode: (nodeId: string) => void;
  onClearSelection: () => void;
}): React.JSX.Element {
  const uid = useId().replace(/:/g, "");
  const layout = buildBipartiteLayout(summary);

  const reviewArrow = `${uid}-arrow-review`;
  const authoredArrow = `${uid}-arrow-authored`;
  const activeArrow = `${uid}-arrow-active`;

  const edgeStyle = (
    kind: CollaborationEdgeKind,
    isHighlighted: boolean,
  ): EdgeStyle => {
    if (kind === "review") {
      return {
        stroke: isHighlighted ? "var(--primary-hover)" : "var(--primary)",
        markerEnd: `url(#${isHighlighted ? activeArrow : reviewArrow})`,
      };
    }
    if (kind === "authored_in_module") {
      return {
        stroke: isHighlighted ? "var(--chart-2-strong)" : "var(--chart-2)",
        strokeDasharray: "6 4",
        markerEnd: `url(#${isHighlighted ? activeArrow : authoredArrow})`,
      };
    }
    return {
      stroke: isHighlighted ? "var(--foreground)" : "var(--muted)",
      strokeDasharray: "2 4",
    };
  };

  const connectedNodeIds = new Set<string>();
  const incidentEdgeCounts = new Map<string, number>();
  for (const edge of summary.edges) {
    incidentEdgeCounts.set(
      edge.source,
      (incidentEdgeCounts.get(edge.source) ?? 0) + 1,
    );
    incidentEdgeCounts.set(
      edge.target,
      (incidentEdgeCounts.get(edge.target) ?? 0) + 1,
    );
    if (
      selectedNodeId &&
      (edge.source === selectedNodeId || edge.target === selectedNodeId)
    ) {
      connectedNodeIds.add(edge.source);
      connectedNodeIds.add(edge.target);
    }
  }

  const handleNodeKeyDown = (
    event: KeyboardEvent<SVGGElement>,
    nodeId: string,
  ): void => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      onSelectNode(nodeId);
    } else if (event.key === "Escape") {
      event.preventDefault();
      onClearSelection();
    }
  };

  const candidateEdges =
    selectedNodeId === null
      ? layout.edges
      : layout.edges.filter(
          (pos) =>
            pos.edge.source === selectedNodeId ||
            pos.edge.target === selectedNodeId,
        );
  const badgeVisibility = resolveVisibleBadges(candidateEdges);
  const suppressedBadgeCount = badgeVisibility.suppressedKeys.size;

  const nodeAriaLabel = (pos: PositionedNode): string => {
    const connections = incidentEdgeCounts.get(pos.node.id) ?? 0;
    const connText =
      connections === 1 ? "1 connection" : `${connections} connections`;
    if (pos.node.kind === "module") {
      const risk = pos.isSingleTouch ? ", single-touch risk" : "";
      return `Module ${pos.node.label}${risk}, ${connText}`;
    }
    return `Member ${pos.node.label}, ${connText}`;
  };

  return (
    <div className="space-y-4">
      <div
        role="group"
        className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-[var(--muted)]"
        aria-label="Graph legend"
      >
        <span className="inline-flex items-center gap-1.5">
          <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
            <circle
              cx="8"
              cy="8"
              r="5.5"
              fill="var(--primary-soft)"
              stroke="var(--primary)"
              strokeWidth="2"
            />
          </svg>
          Member
        </span>
        <span className="inline-flex items-center gap-1.5">
          <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
            <rect
              x="2.5"
              y="2.5"
              width="11"
              height="11"
              rx="2.5"
              fill="var(--surface-subtle)"
              stroke="var(--muted)"
              strokeWidth="2"
            />
          </svg>
          Module
        </span>
        <span className="inline-flex items-center gap-1.5">
          <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
            <rect
              x="2.5"
              y="2.5"
              width="11"
              height="11"
              rx="2.5"
              fill="var(--warning-soft)"
              stroke="var(--warning-text)"
              strokeWidth="2"
            />
            <text
              x="8"
              y="11"
              textAnchor="middle"
              fontSize="9"
              fontWeight="700"
              fill="var(--warning-text)"
            >
              !
            </text>
          </svg>
          Single-touch module (1 author, 0 reviews)
        </span>
        <span className="inline-flex items-center gap-1.5">
          <svg width="26" height="12" viewBox="0 0 26 12" aria-hidden="true">
            <line
              x1="1"
              y1="6"
              x2="20"
              y2="6"
              stroke="var(--primary)"
              strokeWidth="2"
            />
            <polygon points="19,2.5 25,6 19,9.5" fill="var(--primary)" />
          </svg>
          {REVIEW_KIND_LABEL}
        </span>
        <span className="inline-flex items-center gap-1.5">
          <svg width="26" height="12" viewBox="0 0 26 12" aria-hidden="true">
            <line
              x1="1"
              y1="6"
              x2="20"
              y2="6"
              stroke="var(--chart-2)"
              strokeWidth="2"
              strokeDasharray="4 3"
            />
            <polygon points="19,2.5 25,6 19,9.5" fill="var(--chart-2)" />
          </svg>
          Authored in module (file changes)
        </span>
        <span className="inline-flex items-center gap-1.5">
          <svg width="26" height="12" viewBox="0 0 26 12" aria-hidden="true">
            <line
              x1="1"
              y1="6"
              x2="25"
              y2="6"
              stroke="var(--muted)"
              strokeWidth="2"
              strokeDasharray="2 3"
            />
          </svg>
          Co-change (shared PRs)
        </span>
      </div>

      {/* On a phone the drawing keeps its own size, so that names stay
          readable, and its box scrolls. */}
      <ScrollableTableRegion
        label="Network drawing"
        hint="Swipe sideways to see the whole drawing, or select a name below."
      >
        <div className="bg-[var(--surface)] p-2 sm:p-4">
          <svg
            role="group"
            aria-label="Collaboration graph linking members and modules"
            viewBox={`0 0 ${layout.width} ${layout.height}`}
            style={{ "--drawn": `${layout.width}px` } as React.CSSProperties}
            className={`mx-auto h-auto w-full min-w-[var(--drawn)] overflow-visible sm:min-w-0 ${
              layout.width <= 420 ? "max-w-[440px]" : "max-w-full"
            }`}
          >
            <defs>
              <marker
                id={reviewArrow}
                viewBox="0 0 10 10"
                refX="8"
                refY="5"
                markerWidth="6"
                markerHeight="6"
                orient="auto-start-reverse"
              >
                <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill="var(--primary)" />
              </marker>
              <marker
                id={authoredArrow}
                viewBox="0 0 10 10"
                refX="8"
                refY="5"
                markerWidth="6"
                markerHeight="6"
                orient="auto-start-reverse"
              >
                <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill="var(--chart-2)" />
              </marker>
              <marker
                id={activeArrow}
                viewBox="0 0 10 10"
                refX="8"
                refY="5"
                markerWidth="7"
                markerHeight="7"
                orient="auto-start-reverse"
              >
                <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill="var(--foreground)" />
              </marker>
            </defs>

            {layout.memberNodes.length > 0 && (
              <text
                x={layout.memberNodes[0].labelX}
                y="22"
                textAnchor="end"
                fontSize="11"
                fontWeight="700"
                fill="var(--muted)"
              >
                MEMBERS (A–Z)
              </text>
            )}
            {layout.moduleNodes.length > 0 && (
              <text
                x={layout.moduleNodes[0].labelX}
                y="22"
                textAnchor="start"
                fontSize="11"
                fontWeight="700"
                fill="var(--muted)"
              >
                MODULES (A–Z)
              </text>
            )}

            {/* Edges */}
            <g aria-hidden="true">
              {layout.edges.map((pos) => {
                const isIncident =
                  selectedNodeId !== null &&
                  (pos.edge.source === selectedNodeId ||
                    pos.edge.target === selectedNodeId);
                const isDimmed = selectedNodeId !== null && !isIncident;
                const style = edgeStyle(pos.edge.kind, isIncident);
                const strokeWidth = isIncident
                  ? 2.8
                  : pos.edge.kind === "authored_in_module"
                    ? 1.7
                    : 2;
                const opacity = isDimmed
                  ? 0.2
                  : pos.edge.kind === "authored_in_module"
                    ? 0.8
                    : 0.95;

                return (
                  <g key={pos.key} opacity={opacity}>
                    <path
                      d={pos.path}
                      fill="none"
                      stroke={style.stroke}
                      strokeWidth={strokeWidth}
                      strokeDasharray={style.strokeDasharray}
                      markerEnd={style.markerEnd}
                    />
                    <title>
                      {edgeSummaryText(
                        pos.edge.kind,
                        layout.nodesById.get(pos.edge.source)?.node.label ??
                          pos.edge.source,
                        layout.nodesById.get(pos.edge.target)?.node.label ??
                          pos.edge.target,
                        pos.edge.count,
                      )}
                    </title>
                  </g>
                );
              })}
            </g>

            {/* Edge count badges rendered above lines when unambiguous */}
            <g aria-hidden="true">
              {candidateEdges.map((pos) => {
                if (!badgeVisibility.visibleKeys.has(pos.key)) return null;
                const isIncident = selectedNodeId !== null;
                const label = String(pos.edge.count);
                const rect = getEdgeBadgeRect(pos);
                return (
                  <g key={`lbl-${pos.key}`} data-badge-edge={pos.key}>
                    <rect
                      x={rect.left}
                      y={rect.top}
                      width={rect.width}
                      height={rect.height}
                      rx={rect.height / 2}
                      fill="var(--surface)"
                      stroke={
                        isIncident ? "var(--foreground)" : "var(--border)"
                      }
                      strokeWidth={isIncident ? 1.5 : 1}
                    />
                    <text
                      x={pos.labelX}
                      y={pos.labelY + 4}
                      textAnchor="middle"
                      fontSize="11"
                      fontWeight="600"
                      fill="var(--foreground)"
                    >
                      {label}
                    </text>
                  </g>
                );
              })}
            </g>

            {/* Member nodes */}
            {layout.memberNodes.map((pos) => {
              const isSelected = selectedNodeId === pos.node.id;
              const isDimmed =
                selectedNodeId !== null &&
                !isSelected &&
                !connectedNodeIds.has(pos.node.id);
              return (
                <g
                  key={pos.node.id}
                  role="button"
                  tabIndex={0}
                  aria-pressed={isSelected}
                  aria-label={nodeAriaLabel(pos)}
                  onClick={() => onSelectNode(pos.node.id)}
                  onKeyDown={(e) => handleNodeKeyDown(e, pos.node.id)}
                  opacity={isDimmed ? 0.5 : 1}
                  className="cursor-pointer"
                  data-node-id={pos.node.id}
                >
                  <title>{pos.node.label}</title>
                  <circle cx={pos.x} cy={pos.y} r="24" fill="transparent" />
                  <circle
                    cx={pos.x}
                    cy={pos.y}
                    r="14"
                    fill={isSelected ? "var(--primary)" : "var(--primary-soft)"}
                    stroke={isSelected ? "var(--foreground)" : "var(--primary)"}
                    strokeWidth={isSelected ? 3 : 2}
                  />
                  <text
                    x={pos.labelX}
                    y={pos.labelY}
                    textAnchor={pos.textAnchor}
                    fontSize="12"
                    fontWeight={isSelected ? "700" : "500"}
                    fill="var(--foreground)"
                  >
                    {pos.displayLabel}
                  </text>
                </g>
              );
            })}

            {/* Module nodes */}
            {layout.moduleNodes.map((pos) => {
              const isSelected = selectedNodeId === pos.node.id;
              const isDimmed =
                selectedNodeId !== null &&
                !isSelected &&
                !connectedNodeIds.has(pos.node.id);
              const fill = pos.isSingleTouch
                ? isSelected
                  ? "var(--warning-text)"
                  : "var(--warning-soft)"
                : isSelected
                  ? "var(--foreground)"
                  : "var(--surface-subtle)";
              const stroke = pos.isSingleTouch
                ? "var(--warning-text)"
                : isSelected
                  ? "var(--foreground)"
                  : "var(--muted)";
              return (
                <g
                  key={pos.node.id}
                  role="button"
                  tabIndex={0}
                  aria-pressed={isSelected}
                  aria-label={nodeAriaLabel(pos)}
                  onClick={() => onSelectNode(pos.node.id)}
                  onKeyDown={(e) => handleNodeKeyDown(e, pos.node.id)}
                  opacity={isDimmed ? 0.5 : 1}
                  className="cursor-pointer"
                  data-node-id={pos.node.id}
                  data-single-touch={pos.isSingleTouch ? "true" : "false"}
                >
                  <title>
                    {pos.isSingleTouch
                      ? `${pos.node.label} (single-touch: 1 author, 0 reviews)`
                      : pos.node.label}
                  </title>
                  <rect
                    x={pos.x - 22}
                    y={pos.y - 22}
                    width="44"
                    height="44"
                    fill="transparent"
                  />
                  <rect
                    x={pos.x - 14}
                    y={pos.y - 14}
                    width="28"
                    height="28"
                    rx="6"
                    fill={fill}
                    stroke={stroke}
                    strokeWidth={isSelected || pos.isSingleTouch ? 2.5 : 2}
                  />
                  {pos.isSingleTouch && (
                    <text
                      x={pos.x}
                      y={pos.y + 4.5}
                      textAnchor="middle"
                      fontSize="13"
                      fontWeight="700"
                      fill={
                        isSelected ? "var(--surface)" : "var(--warning-text)"
                      }
                      aria-hidden="true"
                    >
                      !
                    </text>
                  )}
                  <text
                    x={pos.labelX}
                    y={pos.labelY}
                    textAnchor={pos.textAnchor}
                    fontSize="12"
                    fontWeight={isSelected || pos.isSingleTouch ? "700" : "500"}
                    fill={
                      pos.isSingleTouch
                        ? "var(--warning-text)"
                        : "var(--foreground)"
                    }
                  >
                    {pos.displayLabel}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>
      </ScrollableTableRegion>
      {suppressedBadgeCount > 0 && (
        <p className="muted text-xs leading-relaxed">
          {suppressedBadgeCount} overlapping edge count{" "}
          {suppressedBadgeCount === 1 ? "label is" : "labels are"} hidden in the
          diagram to avoid ambiguity.{" "}
          {selectedNodeId === null
            ? "Select a member or module, or see Relationships below, for exact counts."
            : "See the selection details or Relationships below for exact counts."}
        </p>
      )}
    </div>
  );
}

import type {
  CollaborationEdge,
  CollaborationEdgeKind,
  CollaborationGraphPayload,
  CollaborationNode,
  ReadinessMapPayload,
  ReadinessModuleRow,
} from "@/shared/api/types";

export type TeamSizeBand = "empty" | "limited" | "illustrative" | "standard";

export interface CollaborationSummary {
  memberNodes: CollaborationNode[];
  moduleNodes: CollaborationNode[];
  edges: CollaborationEdge[];
  visibleMemberCount: number;
  teamSizeBand: TeamSizeBand;
  singleTouchModules: ReadonlySet<string>;
  sortedReadinessModules: ReadinessModuleRow[];
}

export interface PositionedNode {
  node: CollaborationNode;
  x: number;
  y: number;
  labelX: number;
  labelY: number;
  textAnchor: "start" | "end" | "middle";
  displayLabel: string;
  isSingleTouch: boolean;
}

export interface PositionedEdge {
  key: string;
  edge: CollaborationEdge;
  path: string;
  labelX: number;
  labelY: number;
  hasArrow: boolean;
}

export interface BadgeRect {
  left: number;
  top: number;
  right: number;
  bottom: number;
  width: number;
  height: number;
}

export interface BadgeVisibility {
  visibleKeys: ReadonlySet<string>;
  suppressedKeys: ReadonlySet<string>;
}

export interface CollaborationLayout {
  width: number;
  height: number;
  memberNodes: PositionedNode[];
  moduleNodes: PositionedNode[];
  nodesById: ReadonlyMap<string, PositionedNode>;
  edges: PositionedEdge[];
}

export const ILLUSTRATIVE_MIN_MEMBERS = 3;
export const ILLUSTRATIVE_MAX_MEMBERS = 5;
export const NODE_LABEL_MAX_CHARS = 18;
export const BADGE_HEIGHT = 18;
export const BADGE_MIN_WIDTH = 20;
export const BADGE_GAP = 2;

const ROW_STEP = 64;
const TOP_PAD = 48;
const BOTTOM_PAD = 48;
const BOTH_WIDTH = 760;
const SINGLE_WIDTH = 420;

const EDGE_ORDER: Record<CollaborationEdgeKind, number> = {
  review: 0,
  authored_in_module: 1,
  co_change: 2,
};

/** Code point order, but capitals sort with their small letters. */
function compareText(a: string, b: string): number {
  const x = a.toLowerCase();
  const y = b.toLowerCase();
  if (x !== y) return x < y ? -1 : 1;
  return a < b ? -1 : a > b ? 1 : 0;
}

export function isSingleTouchModule(row: ReadinessModuleRow): boolean {
  return row.author_count === 1 && row.review_count === 0;
}

export function classifyVisibleMembers(count: number): TeamSizeBand {
  if (count === 0) return "empty";
  if (count < ILLUSTRATIVE_MIN_MEMBERS) return "limited";
  if (count <= ILLUSTRATIVE_MAX_MEMBERS) return "illustrative";
  return "standard";
}

export function truncateLabel(
  label: string,
  maxChars = NODE_LABEL_MAX_CHARS,
): string {
  if (label.length <= maxChars) return label;
  return `${label.slice(0, Math.max(1, maxChars - 1))}…`;
}

/**
 * Short labels for one column of the drawing. Names that would be cut to the
 * same text keep their ends, and are numbered if that does not separate them.
 */
export function distinctLabels(
  labels: readonly string[],
  max: number = NODE_LABEL_MAX_CHARS,
): string[] {
  const count = (list: string[], item: string): number =>
    list.filter((other) => other === item).length;
  const short = labels.map((label) => truncateLabel(label, max));
  const ends = labels.map((label, index) => {
    if (count(short, short[index]) === 1) return short[index];
    const half = (max - 1) / 2;
    return `${label.slice(0, Math.ceil(half))}…${label.slice(-Math.floor(half))}`;
  });
  return ends.map((label, index) => {
    if (count(ends, label) === 1) return label;
    const number = ` (${ends.slice(0, index + 1).filter((other) => other === label).length})`;
    return `${label.slice(0, max - number.length)}${number}`;
  });
}

export function edgeKindLabel(kind: CollaborationEdgeKind): string {
  switch (kind) {
    case "review":
      return "Review";
    case "authored_in_module":
      return "Authored in module";
    case "co_change":
      return "Co-change";
  }
}

export function edgeCountText(
  kind: CollaborationEdgeKind,
  count: number,
): string {
  switch (kind) {
    case "review":
      return `${count} ${count === 1 ? "review" : "reviews"}`;
    case "authored_in_module":
      return `${count} ${count === 1 ? "file change" : "file changes"}`;
    case "co_change":
      return `${count} ${count === 1 ? "shared PR" : "shared PRs"}`;
  }
}

/** Review edges run from reviewer to pull request author. */
export const REVIEW_KIND_LABEL = "Review (reviewer → PR author)";

export function edgeSummaryText(
  kind: CollaborationEdgeKind,
  source: string,
  target: string,
  count: number,
): string {
  const relation =
    kind === "review"
      ? `${source} reviewed ${target}`
      : `${source} → ${target}`;
  return `${relation} (${edgeCountText(kind, count)})`;
}

export function summarizeCollaborationGraph(
  graph: CollaborationGraphPayload,
  readiness: ReadinessMapPayload | null,
): CollaborationSummary {
  const memberNodes = graph.nodes
    .filter((node) => node.kind === "member")
    .sort((a, b) => compareText(a.label, b.label));
  const moduleNodes = graph.nodes
    .filter((node) => node.kind === "module")
    .sort((a, b) => compareText(a.label, b.label));

  const nodeIds = new Set(graph.nodes.map((node) => node.id));
  const edges = graph.edges
    .filter(
      (edge) =>
        edge.count > 0 && nodeIds.has(edge.source) && nodeIds.has(edge.target),
    )
    .sort((a, b) => {
      const kindDiff = EDGE_ORDER[a.kind] - EDGE_ORDER[b.kind];
      if (kindDiff !== 0) return kindDiff;
      const srcDiff = compareText(a.source, b.source);
      if (srcDiff !== 0) return srcDiff;
      return compareText(a.target, b.target);
    });

  const sortedReadinessModules =
    readiness && readiness.enabled
      ? [...readiness.modules].sort((a, b) => compareText(a.module, b.module))
      : [];
  const singleTouchModules = new Set<string>();
  for (const row of sortedReadinessModules) {
    if (isSingleTouchModule(row)) {
      singleTouchModules.add(row.module);
    }
  }

  return {
    memberNodes,
    moduleNodes,
    edges,
    visibleMemberCount: memberNodes.length,
    teamSizeBand: classifyVisibleMembers(memberNodes.length),
    singleTouchModules,
    sortedReadinessModules,
  };
}

function quadraticMidpoint(
  x1: number,
  y1: number,
  cx: number,
  cy: number,
  x2: number,
  y2: number,
): { x: number; y: number } {
  return {
    x: 0.25 * x1 + 0.5 * cx + 0.25 * x2,
    y: 0.25 * y1 + 0.5 * cy + 0.25 * y2,
  };
}

export function getEdgeBadgeRect(edge: PositionedEdge): BadgeRect {
  const label = String(edge.edge.count);
  const width = Math.max(BADGE_MIN_WIDTH, 10 + label.length * 7);
  const height = BADGE_HEIGHT;
  return {
    left: edge.labelX - width / 2,
    top: edge.labelY - height / 2,
    right: edge.labelX + width / 2,
    bottom: edge.labelY + height / 2,
    width,
    height,
  };
}

export function badgeRectsOverlap(
  a: BadgeRect,
  b: BadgeRect,
  gap = BADGE_GAP,
): boolean {
  return (
    a.left < b.right + gap &&
    a.right + gap > b.left &&
    a.top < b.bottom + gap &&
    a.bottom + gap > b.top
  );
}

/**
 * Evaluates actual pill bounding-box collisions among the candidate edges.
 * Colliding badges are suppressed symmetrically so ambiguous counts are never
 * drawn on top of crossed lines or neighboring pills.
 */
export function resolveVisibleBadges(
  edges: readonly PositionedEdge[],
  gap = BADGE_GAP,
): BadgeVisibility {
  const rects = edges.map((edge) => getEdgeBadgeRect(edge));
  const colliding = new Set<number>();

  for (let i = 0; i < edges.length; i += 1) {
    for (let j = i + 1; j < edges.length; j += 1) {
      if (badgeRectsOverlap(rects[i], rects[j], gap)) {
        colliding.add(i);
        colliding.add(j);
      }
    }
  }

  const visibleKeys = new Set<string>();
  const suppressedKeys = new Set<string>();
  for (let i = 0; i < edges.length; i += 1) {
    const key = edges[i].key;
    if (colliding.has(i)) {
      suppressedKeys.add(key);
    } else {
      visibleKeys.add(key);
    }
  }

  return { visibleKeys, suppressedKeys };
}

export function buildBipartiteLayout(
  summary: CollaborationSummary,
): CollaborationLayout {
  const hasMembers = summary.memberNodes.length > 0;
  const hasModules = summary.moduleNodes.length > 0;
  const rowCount = Math.max(
    summary.memberNodes.length,
    summary.moduleNodes.length,
    1,
  );
  const height = Math.max(
    180,
    TOP_PAD + BOTTOM_PAD + (rowCount - 1) * ROW_STEP,
  );
  const width = hasMembers && hasModules ? BOTH_WIDTH : SINGLE_WIDTH;

  const memberX = hasModules ? 204 : 186;
  const moduleX = hasMembers ? 556 : 220;

  const columnY = (index: number, total: number): number => {
    if (total <= 1) return height / 2;
    const span = (total - 1) * ROW_STEP;
    const start = (height - span) / 2;
    return start + index * ROW_STEP;
  };

  const memberLabels = distinctLabels(summary.memberNodes.map((n) => n.label));
  const moduleLabels = distinctLabels(summary.moduleNodes.map((n) => n.label));

  const memberNodes: PositionedNode[] = summary.memberNodes.map(
    (node, index) => {
      const y = columnY(index, summary.memberNodes.length);
      return {
        node,
        x: memberX,
        y,
        labelX: memberX - 22,
        labelY: y + 4,
        textAnchor: "end",
        displayLabel: memberLabels[index],
        isSingleTouch: false,
      };
    },
  );

  const moduleNodes: PositionedNode[] = summary.moduleNodes.map(
    (node, index) => {
      const y = columnY(index, summary.moduleNodes.length);
      return {
        node,
        x: moduleX,
        y,
        labelX: moduleX + 24,
        labelY: y + 4,
        textAnchor: "start",
        displayLabel: moduleLabels[index],
        isSingleTouch: summary.singleTouchModules.has(node.label),
      };
    },
  );

  const nodesById = new Map<string, PositionedNode>();
  for (const pos of memberNodes) nodesById.set(pos.node.id, pos);
  for (const pos of moduleNodes) nodesById.set(pos.node.id, pos);

  // Track bidirectional review pairs so reverse curves separate cleanly.
  const reviewPairSeen = new Map<string, number>();

  const edges: PositionedEdge[] = [];
  for (const edge of summary.edges) {
    const src = nodesById.get(edge.source);
    const dst = nodesById.get(edge.target);
    if (!src || !dst) continue;
    const key = `${edge.kind}:${edge.source}->${edge.target}`;

    if (edge.kind === "review") {
      const dy = Math.abs(dst.y - src.y);
      const pairKey = [edge.source, edge.target].sort().join("|");
      const seen = reviewPairSeen.get(pairKey) ?? 0;
      reviewPairSeen.set(pairKey, seen + 1);
      const baseBow = Math.min(115, 42 + dy * 0.34);
      const bow = baseBow + seen * 56;
      const startX = src.x + 14;
      const endX = dst.x + 14;
      const cx = startX + bow;
      const cy = (src.y + dst.y) / 2;
      const mid = quadraticMidpoint(startX, src.y, cx, cy, endX, dst.y);
      edges.push({
        key,
        edge,
        path: `M ${startX} ${src.y} Q ${cx} ${cy} ${endX} ${dst.y}`,
        labelX: mid.x,
        labelY: mid.y,
        hasArrow: true,
      });
    } else if (edge.kind === "co_change") {
      const dy = Math.abs(dst.y - src.y);
      const bow = Math.min(115, 42 + dy * 0.34);
      // Always bow left into the inner gutter so module labels on the right stay clear.
      const startX = src.x - 16;
      const endX = dst.x - 16;
      const cx = startX - bow;
      const cy = (src.y + dst.y) / 2;
      const mid = quadraticMidpoint(startX, src.y, cx, cy, endX, dst.y);
      edges.push({
        key,
        edge,
        path: `M ${startX} ${src.y} Q ${cx} ${cy} ${endX} ${dst.y}`,
        labelX: mid.x,
        labelY: mid.y,
        hasArrow: false,
      });
    } else {
      const startX = src.x + 15;
      const endX = dst.x - 18;
      const midX = (startX + endX) / 2;
      const midY = (src.y + dst.y) / 2;
      edges.push({
        key,
        edge,
        path: `M ${startX} ${src.y} L ${endX} ${dst.y}`,
        labelX: midX,
        labelY: midY,
        hasArrow: true,
      });
    }
  }

  return {
    width,
    height,
    memberNodes,
    moduleNodes,
    nodesById,
    edges,
  };
}

import { describe, expect, it } from "vitest";
import {
  badgeRectsOverlap,
  buildBipartiteLayout,
  classifyVisibleMembers,
  edgeCountText,
  edgeKindLabel,
  getEdgeBadgeRect,
  isSingleTouchModule,
  resolveVisibleBadges,
  summarizeCollaborationGraph,
  truncateLabel,
} from "@/features/collaboration-graph/model";
import type {
  CollaborationGraphPayload,
  ReadinessMapPayload,
} from "@/shared/api/types";

function makeMembers(count: number) {
  return Array.from({ length: count }, (_, idx) => {
    const login = `member-${String(idx + 1).padStart(2, "0")}`;
    return { id: `member:${login}`, kind: "member" as const, label: login };
  });
}

describe("collaboration graph model", () => {
  it("classifies visible member boundaries 0, 2, 3, 5, and 6 accurately", () => {
    expect(classifyVisibleMembers(0)).toBe("empty");
    expect(classifyVisibleMembers(1)).toBe("limited");
    expect(classifyVisibleMembers(2)).toBe("limited");
    expect(classifyVisibleMembers(3)).toBe("illustrative");
    expect(classifyVisibleMembers(5)).toBe("illustrative");
    expect(classifyVisibleMembers(6)).toBe("standard");
    expect(classifyVisibleMembers(9)).toBe("standard");
  });

  it("matches backend single-touch semantics strictly (author_count == 1 && review_count == 0)", () => {
    expect(
      isSingleTouchModule({
        module: "billing",
        author_count: 1,
        review_count: 0,
        pr_count: 2,
        members: {},
      }),
    ).toBe(true);
    expect(
      isSingleTouchModule({
        module: "auth",
        author_count: 1,
        review_count: 1,
        pr_count: 2,
        members: {},
      }),
    ).toBe(false);
    expect(
      isSingleTouchModule({
        module: "api",
        author_count: 2,
        review_count: 0,
        pr_count: 2,
        members: {},
      }),
    ).toBe(false);
  });

  it("sorts nodes alphabetically, drops orphan/zero edges, and marks single-touch modules", () => {
    const graph: CollaborationGraphPayload = {
      nodes: [
        { id: "member:charlie", kind: "member", label: "charlie" },
        { id: "member:alice", kind: "member", label: "alice" },
        { id: "module:core", kind: "module", label: "core" },
        { id: "module:api", kind: "module", label: "api" },
      ],
      edges: [
        {
          source: "module:api",
          target: "module:core",
          kind: "co_change",
          count: 2,
        },
        {
          source: "member:alice",
          target: "module:core",
          kind: "authored_in_module",
          count: 3,
        },
        {
          source: "member:charlie",
          target: "member:alice",
          kind: "review",
          count: 1,
        },
        {
          source: "member:alice",
          target: "member:ghost",
          kind: "review",
          count: 4,
        },
        {
          source: "member:alice",
          target: "member:charlie",
          kind: "review",
          count: 0,
        },
      ],
    };
    const readiness: ReadinessMapPayload = {
      enabled: true,
      modules: [
        {
          module: "core",
          author_count: 1,
          review_count: 0,
          pr_count: 1,
          members: {},
        },
        {
          module: "api",
          author_count: 1,
          review_count: 2,
          pr_count: 2,
          members: {},
        },
      ],
    };
    const summary = summarizeCollaborationGraph(graph, readiness);
    expect(summary.memberNodes.map((n) => n.label)).toEqual([
      "alice",
      "charlie",
    ]);
    expect(summary.moduleNodes.map((n) => n.label)).toEqual(["api", "core"]);
    expect(summary.edges.map((e) => e.kind)).toEqual([
      "review",
      "authored_in_module",
      "co_change",
    ]);
    expect(summary.singleTouchModules.has("core")).toBe(true);
    expect(summary.singleTouchModules.has("api")).toBe(false);
  });

  it("ignores readiness modules when readiness is disabled or missing", () => {
    const graph: CollaborationGraphPayload = {
      nodes: [
        ...makeMembers(3),
        { id: "module:core", kind: "module", label: "core" },
      ],
      edges: [],
    };
    const disabled = summarizeCollaborationGraph(graph, {
      enabled: false,
      modules: [
        {
          module: "core",
          author_count: 1,
          review_count: 0,
          pr_count: 1,
          members: {},
        },
      ],
    });
    expect(disabled.singleTouchModules.size).toBe(0);
    expect(disabled.sortedReadinessModules).toEqual([]);
    const missing = summarizeCollaborationGraph(graph, null);
    expect(missing.singleTouchModules.size).toBe(0);
  });

  it("computes compact single-column layout when no modules exist and separates bidirectional reviews", () => {
    const graph: CollaborationGraphPayload = {
      nodes: makeMembers(2),
      edges: [
        {
          source: "member:member-01",
          target: "member:member-02",
          kind: "review",
          count: 2,
        },
        {
          source: "member:member-02",
          target: "member:member-01",
          kind: "review",
          count: 1,
        },
      ],
    };
    const summary = summarizeCollaborationGraph(graph, {
      enabled: false,
      modules: [],
    });
    const layout = buildBipartiteLayout(summary);
    expect(layout.width).toBe(420);
    expect(layout.moduleNodes).toEqual([]);
    expect(layout.edges).toHaveLength(2);
    expect(layout.edges[0].path).not.toBe(layout.edges[1].path);
    expect(layout.edges[0].labelX).not.toBe(layout.edges[1].labelX);
  });

  it("bows co_change edges left away from module labels in module-only layout", () => {
    const graph: CollaborationGraphPayload = {
      nodes: [
        { id: "module:api", kind: "module", label: "api" },
        { id: "module:web", kind: "module", label: "web" },
      ],
      edges: [
        {
          source: "module:api",
          target: "module:web",
          kind: "co_change",
          count: 3,
        },
      ],
    };
    const summary = summarizeCollaborationGraph(graph, {
      enabled: false,
      modules: [],
    });
    const layout = buildBipartiteLayout(summary);
    expect(layout.width).toBe(420);
    expect(layout.memberNodes).toEqual([]);
    const edge = layout.edges[0];
    const modNode = layout.moduleNodes[0];
    expect(edge.labelX).toBeLessThan(modNode.x);
    expect(modNode.labelX).toBeGreaterThan(modNode.x);
  });

  it("formats edge labels with honest unit semantics and truncates long labels safely", () => {
    expect(edgeKindLabel("review")).toBe("Review");
    expect(edgeKindLabel("authored_in_module")).toBe("Authored in module");
    expect(edgeKindLabel("co_change")).toBe("Co-change");
    expect(edgeCountText("review", 1)).toBe("1 review");
    expect(edgeCountText("review", 3)).toBe("3 reviews");
    expect(edgeCountText("authored_in_module", 4)).toBe("4 file changes");
    expect(edgeCountText("co_change", 1)).toBe("1 shared PR");
    expect(edgeCountText("co_change", 2)).toBe("2 shared PRs");
    expect(truncateLabel("short")).toBe("short");
    const long = "very-long-student-module-directory-name-exceeding-limit";
    expect(truncateLabel(long, 18).length).toBe(18);
    expect(truncateLabel(long, 18).endsWith("…")).toBe(true);
  });

  it("suppresses the exact 2-edge crossing collision and reveals each edge when selected", () => {
    const graph: CollaborationGraphPayload = {
      nodes: [
        { id: "a", kind: "member", label: "a" },
        { id: "b", kind: "member", label: "b" },
        { id: "x", kind: "module", label: "x" },
        { id: "y", kind: "module", label: "y" },
      ],
      edges: [
        { source: "a", target: "y", kind: "authored_in_module", count: 2 },
        { source: "b", target: "x", kind: "authored_in_module", count: 9 },
      ],
    };
    const layout = buildBipartiteLayout(
      summarizeCollaborationGraph(graph, { enabled: false, modules: [] }),
    );
    expect(layout.edges[0].labelX).toBe(layout.edges[1].labelX);
    expect(layout.edges[0].labelY).toBe(layout.edges[1].labelY);

    const overview = resolveVisibleBadges(layout.edges);
    expect(overview.visibleKeys.size).toBe(0);
    expect(overview.suppressedKeys.size).toBe(2);

    const onlyA = layout.edges.filter(
      (edge) => edge.edge.source === "a" || edge.edge.target === "a",
    );
    const selectedA = resolveVisibleBadges(onlyA);
    expect(Array.from(selectedA.visibleKeys)).toEqual([
      "authored_in_module:a->y",
    ]);
    expect(selectedA.suppressedKeys.size).toBe(0);
  });

  it("retains only non-colliding corner badges in 2x2, 4x4, and 6x6 complete bipartite layouts", () => {
    for (const n of [2, 4, 6]) {
      const members = Array.from({ length: n }, (_, i) => ({
        id: `m${i}`,
        kind: "member" as const,
        label: String.fromCharCode(97 + i),
      }));
      const modules = Array.from({ length: n }, (_, i) => ({
        id: `d${i}`,
        kind: "module" as const,
        label: `mod-${i}`,
      }));
      const edges = members.flatMap((member) =>
        modules.map((mod) => ({
          source: member.id,
          target: mod.id,
          kind: "authored_in_module" as const,
          count: 1,
        })),
      );
      const layout = buildBipartiteLayout(
        summarizeCollaborationGraph(
          { nodes: [...members, ...modules], edges },
          { enabled: false, modules: [] },
        ),
      );
      const overview = resolveVisibleBadges(layout.edges);
      // Only the first-row-to-first-col and last-row-to-last-col badges are unique.
      expect(overview.visibleKeys.size).toBe(2);
      expect(overview.visibleKeys.has("authored_in_module:m0->d0")).toBe(true);
      expect(
        overview.visibleKeys.has(`authored_in_module:m${n - 1}->d${n - 1}`),
      ).toBe(true);
      expect(overview.suppressedKeys.size).toBe(n * n - 2);

      // Selecting one member isolates n vertically separated badges with zero collisions.
      const incident = layout.edges.filter((edge) => edge.edge.source === "m0");
      const selected = resolveVisibleBadges(incident);
      expect(selected.visibleKeys.size).toBe(n);
      expect(selected.suppressedKeys.size).toBe(0);
    }
  });

  it("accounts for multi-digit badge widths on bidirectional reviews and respects gap boundaries", () => {
    const makeReviewLayout = (countAB: number, countBA: number) =>
      buildBipartiteLayout(
        summarizeCollaborationGraph(
          {
            nodes: [
              { id: "a", kind: "member", label: "a" },
              { id: "b", kind: "member", label: "b" },
            ],
            edges: [
              { source: "a", target: "b", kind: "review", count: countAB },
              { source: "b", target: "a", kind: "review", count: countBA },
            ],
          },
          { enabled: false, modules: [] },
        ),
      );

    // 1-digit and 2-digit pills fit cleanly with >= 4 px gap between curves.
    expect(
      resolveVisibleBadges(makeReviewLayout(2, 3).edges).visibleKeys.size,
    ).toBe(2);
    expect(
      resolveVisibleBadges(makeReviewLayout(12, 34).edges).visibleKeys.size,
    ).toBe(2);

    // 3-digit pills (width 31) overlap across the 28 px horizontal offset.
    const wide = makeReviewLayout(123, 456);
    expect(getEdgeBadgeRect(wide.edges[0]).width).toBe(31);
    const wideVis = resolveVisibleBadges(wide.edges);
    expect(wideVis.visibleKeys.size).toBe(0);
    expect(wideVis.suppressedKeys.size).toBe(2);

    // Mixed 1-digit (width 20) + 4-digit (width 38) overlap by 1 px.
    const mixed = makeReviewLayout(1, 1000);
    expect(getEdgeBadgeRect(mixed.edges[0]).width).toBe(20);
    expect(getEdgeBadgeRect(mixed.edges[1]).width).toBe(38);
    expect(resolveVisibleBadges(mixed.edges).visibleKeys.size).toBe(0);

    // Gap boundary check: exactly touching rects collide with gap=2; 2px separation passes.
    const left = {
      left: 0,
      top: 0,
      right: 20,
      bottom: 18,
      width: 20,
      height: 18,
    };
    const touching = {
      left: 20,
      top: 0,
      right: 40,
      bottom: 18,
      width: 20,
      height: 18,
    };
    const separated = {
      left: 22,
      top: 0,
      right: 42,
      bottom: 18,
      width: 20,
      height: 18,
    };
    expect(badgeRectsOverlap(left, touching, 2)).toBe(true);
    expect(badgeRectsOverlap(left, separated, 2)).toBe(false);
  });

  it("suppresses colliding capped-bow co_change and review badges", () => {
    const modules = Array.from({ length: 7 }, (_, i) => ({
      id: `m${i}`,
      kind: "module" as const,
      label: `mod-${i}`,
    }));
    const coChangeLayout = buildBipartiteLayout(
      summarizeCollaborationGraph(
        {
          nodes: modules,
          edges: [
            { source: "m0", target: "m6", kind: "co_change", count: 2 },
            { source: "m1", target: "m5", kind: "co_change", count: 5 },
          ],
        },
        { enabled: false, modules: [] },
      ),
    );
    expect(resolveVisibleBadges(coChangeLayout.edges).suppressedKeys.size).toBe(
      2,
    );

    const members = Array.from({ length: 7 }, (_, i) => ({
      id: `u${i}`,
      kind: "member" as const,
      label: `user-${i}`,
    }));
    const reviewLayout = buildBipartiteLayout(
      summarizeCollaborationGraph(
        {
          nodes: members,
          edges: [
            { source: "u0", target: "u6", kind: "review", count: 1 },
            { source: "u1", target: "u5", kind: "review", count: 4 },
          ],
        },
        { enabled: false, modules: [] },
      ),
    );
    expect(resolveVisibleBadges(reviewLayout.edges).suppressedKeys.size).toBe(
      2,
    );
  });

  it("sorts names without regard to capitals", () => {
    const summary = summarizeCollaborationGraph(
      {
        nodes: ["carol", "Bob", "alice"].map((label) => ({
          id: `member:${label}`,
          kind: "member" as const,
          label,
        })),
        edges: [],
      },
      null,
    );
    expect(summary.memberNodes.map((node) => node.label)).toEqual([
      "alice",
      "Bob",
      "carol",
    ]);
  });

  it("keeps long names that are cut the same way apart in the drawing", () => {
    const labels = [
      "member-with-long-name-one",
      "member-with-long-name-two",
      // Differ only where a middle cut removes text.
      "student-number-1-of-the-second-team",
      "student-number-2-of-the-second-team",
    ];
    const layout = buildBipartiteLayout(
      summarizeCollaborationGraph(
        {
          nodes: labels.map((label) => ({
            id: `member:${label}`,
            kind: "member" as const,
            label,
          })),
          edges: [],
        },
        null,
      ),
    );
    const shown = layout.memberNodes.map((node) => node.displayLabel);
    expect(new Set(shown).size).toBe(labels.length);
    for (const label of shown) {
      expect(label.length).toBeLessThanOrEqual(18);
    }
    expect(shown[0]).toMatch(/one$/);
  });
});

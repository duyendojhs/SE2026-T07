import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import CollaborationGraphPage from "@/app/(workspace)/collaboration-graph/page";
import type { SessionResult } from "@/shared/api/session";
import type {
  CollaborationGraphPayload,
  MePayload,
  ReadinessMapPayload,
} from "@/shared/api/types";
import { ME_READY, stubApi } from "./mockApi";

const mockUseMeOverride = vi.hoisted(() => ({
  fn: null as (() => SessionResult) | null,
}));

vi.mock("@/shared/api/session", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api/session")>();
  return {
    ...actual,
    useMe: () =>
      mockUseMeOverride.fn ? mockUseMeOverride.fn() : actual.useMe(),
  };
});

interface RenderedBadge {
  text: string;
  left: number;
  top: number;
  right: number;
  bottom: number;
}

function getRenderedBadges(): RenderedBadge[] {
  const rects = Array.from(document.querySelectorAll('svg rect[rx="9"]'));
  return rects.map((rect) => {
    const x = Number(rect.getAttribute("x") ?? "0");
    const y = Number(rect.getAttribute("y") ?? "0");
    const width = Number(rect.getAttribute("width") ?? "0");
    const height = Number(rect.getAttribute("height") ?? "0");
    const text = rect.parentElement?.querySelector("text")?.textContent ?? "";
    return {
      text,
      left: x,
      top: y,
      right: x + width,
      bottom: y + height,
    };
  });
}

function countOverlappingBadges(badges: RenderedBadge[], gap = 2): number {
  let overlaps = 0;
  for (let i = 0; i < badges.length; i += 1) {
    for (let j = i + 1; j < badges.length; j += 1) {
      const a = badges[i];
      const b = badges[j];
      if (
        a.left < b.right + gap &&
        a.right + gap > b.left &&
        a.top < b.bottom + gap &&
        a.bottom + gap > b.top
      ) {
        overlaps += 1;
      }
    }
  }
  return overlaps;
}

function makeCompleteBipartitePayload(n: number): CollaborationGraphPayload {
  const members = Array.from({ length: n }, (_, i) => {
    const label = String.fromCharCode(97 + i);
    return { id: label, kind: "member" as const, label };
  });
  const modules = Array.from({ length: n }, (_, i) => {
    const label = String.fromCharCode(123 - n + i);
    return { id: label, kind: "module" as const, label };
  });
  const edges = [];
  let count = 1;
  for (const member of members) {
    for (const mod of modules) {
      edges.push({
        source: member.id,
        target: mod.id,
        kind: "authored_in_module" as const,
        count,
      });
      count += 1;
    }
  }
  return { nodes: [...members, ...modules], edges };
}

function deferredResponse<T>() {
  let resolve!: (value: Response) => void;
  const promise = new Promise<Response>((res) => {
    resolve = res;
  });
  return {
    promise,
    resolveJson(body: T, status = 200) {
      resolve(
        new Response(JSON.stringify(body), {
          status,
          headers: { "Content-Type": "application/json" },
        }),
      );
    },
  };
}

function membersPayload(count: number): CollaborationGraphPayload["nodes"] {
  return Array.from({ length: count }, (_, i) => {
    const login = `student-${String(i + 1).padStart(2, "0")}`;
    return { id: `member:${login}`, kind: "member" as const, label: login };
  });
}

/** The network view is closed until it is asked for. */
async function openNetwork(): Promise<void> {
  fireEvent.click(
    await screen.findByRole("button", { name: "Show network graph" }),
  );
}

function fullFourMemberGraph(): CollaborationGraphPayload {
  return {
    nodes: [
      { id: "member:alice", kind: "member", label: "alice" },
      { id: "member:bob", kind: "member", label: "bob" },
      { id: "member:carol", kind: "member", label: "carol" },
      { id: "member:dave", kind: "member", label: "dave" },
      { id: "module:backend", kind: "module", label: "backend" },
      { id: "module:billing", kind: "module", label: "billing" },
      { id: "module:frontend", kind: "module", label: "frontend" },
    ],
    edges: [
      {
        source: "member:alice",
        target: "module:backend",
        kind: "authored_in_module",
        count: 5,
      },
      {
        source: "member:bob",
        target: "module:backend",
        kind: "authored_in_module",
        count: 2,
      },
      {
        source: "member:carol",
        target: "module:billing",
        kind: "authored_in_module",
        count: 3,
      },
      {
        source: "member:dave",
        target: "module:frontend",
        kind: "authored_in_module",
        count: 4,
      },
      {
        source: "module:backend",
        target: "module:frontend",
        kind: "co_change",
        count: 2,
      },
      {
        source: "member:bob",
        target: "member:alice",
        kind: "review",
        count: 3,
      },
      {
        source: "member:alice",
        target: "member:dave",
        kind: "review",
        count: 1,
      },
    ],
  };
}

function fullReadiness(): ReadinessMapPayload {
  return {
    enabled: true,
    modules: [
      {
        module: "backend",
        author_count: 2,
        review_count: 3,
        pr_count: 4,
        members: {},
      },
      {
        module: "billing",
        author_count: 1,
        review_count: 0,
        pr_count: 2,
        members: {},
      },
      {
        module: "frontend",
        author_count: 1,
        review_count: 1,
        pr_count: 2,
        members: {},
      },
    ],
  };
}

describe("collaboration graph page", () => {
  afterEach(() => {
    mockUseMeOverride.fn = null;
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("fetches graph and readiness endpoints, highlights only true single-touch modules, and shows no rankings", async () => {
    const fetchMock = stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/collaboration-graph": () => ({
        body: fullFourMemberGraph(),
      }),
      "GET /api/v1/tenants/acme/readiness-map": () => ({
        body: fullReadiness(),
      }),
    });

    const user = userEvent.setup();
    render(<CollaborationGraphPage />);
    await openNetwork();

    expect(await screen.findByText(/Illustrative only/i)).toBeInTheDocument();
    expect(
      screen.getByText(/A member who is missing may not have agreed/i),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("group", { name: /Collaboration graph/i }),
    ).toBeInTheDocument();

    // Only billing (author=1, review=0) is single-touch; frontend (author=1, review=1) is NOT.
    const billingNode = document.querySelector(
      '[data-node-id="module:billing"]',
    );
    const frontendNode = document.querySelector(
      '[data-node-id="module:frontend"]',
    );
    const backendNode = document.querySelector(
      '[data-node-id="module:backend"]',
    );
    expect(billingNode).toHaveAttribute("data-single-touch", "true");
    expect(frontendNode).toHaveAttribute("data-single-touch", "false");
    expect(backendNode).toHaveAttribute("data-single-touch", "false");

    // Uniform member radii (no size-based performance encoding).
    const memberCircles = Array.from(
      document.querySelectorAll(
        '[data-node-id^="member:"] circle[fill]:not([fill="transparent"])',
      ),
    );
    expect(memberCircles).toHaveLength(4);
    for (const circle of memberCircles) {
      expect(circle).toHaveAttribute("r", "14");
    }

    // Accessible relationships table contains all three edge kinds with honest units.
    const relTable = screen.getByRole("table", {
      name: /Accessible list of collaboration graph relationships/i,
    });
    expect(within(relTable).getByText("5 file changes")).toBeInTheDocument();
    expect(within(relTable).getByText("2 shared PRs")).toBeInTheDocument();
    expect(within(relTable).getByText("3 reviews")).toBeInTheDocument();

    // No personal ranking / leaderboard / score affordances.
    const mainText = document.body.textContent ?? "";
    expect(mainText).not.toMatch(
      /leaderboard|top contributor|performance score/i,
    );
    expect(
      screen.queryByRole("columnheader", {
        name: /score|rank|total|centrality/i,
      }),
    ).toBeNull();

    // Keyboard selection on chip toggles detail live region.
    const billingButton = screen.getByRole("button", {
      name: /Module: billing \(single-touch\)/i,
    });
    await user.click(billingButton);
    expect(billingButton).toHaveAttribute("aria-pressed", "true");
    const status = screen.getByRole("status");
    expect(status).toHaveTextContent("Module: billing");
    expect(status).toHaveTextContent("Single-touch risk");
    expect(status).toHaveTextContent("carol → billing");
    await user.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(billingButton).toHaveAttribute("aria-pressed", "false");

    const urls = fetchMock.mock.calls.map((c) => String(c[0]));
    expect(
      urls.some((u) => u.endsWith("/api/v1/tenants/acme/collaboration-graph")),
    ).toBe(true);
    expect(
      urls.some((u) => u.endsWith("/api/v1/tenants/acme/readiness-map")),
    ).toBe(true);
  });

  it("handles team-size boundaries 2, 3, 5, and 6 accurately", async () => {
    for (const [count, expectedPattern, shouldBeIllustrative] of [
      [2, /Limited sample/i, false],
      [3, /Illustrative only/i, true],
      [5, /Illustrative only/i, true],
      [6, /Showing 6 members/i, false],
    ] as const) {
      stubApi({
        "GET /api/v1/me": () => ({ body: ME_READY }),
        "GET /api/v1/tenants/acme/collaboration-graph": () => ({
          body: { nodes: membersPayload(count), edges: [] },
        }),
        "GET /api/v1/tenants/acme/readiness-map": () => ({
          body: { enabled: false, modules: [] },
        }),
      });
      const { unmount } = render(<CollaborationGraphPage />);
      expect(await screen.findByText(expectedPattern)).toBeInTheDocument();
      if (shouldBeIllustrative) {
        expect(screen.getByText(/Illustrative only/i)).toBeInTheDocument();
      } else {
        expect(screen.queryByText(/Illustrative only/i)).toBeNull();
      }
      expect(screen.queryByText(/centrality:\s*\d/i)).toBeNull();
      unmount();
    }
  });

  it("keeps review-only graph visible without fabricating modules when readiness is disabled", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/collaboration-graph": () => ({
        body: {
          nodes: [
            { id: "member:alice", kind: "member", label: "alice" },
            { id: "member:bob", kind: "member", label: "bob" },
            { id: "member:carol", kind: "member", label: "carol" },
          ],
          edges: [
            {
              source: "member:alice",
              target: "member:bob",
              kind: "review",
              count: 2,
            },
          ],
        },
      }),
      "GET /api/v1/tenants/acme/readiness-map": () => ({
        body: { enabled: false, modules: [] },
      }),
    });
    render(<CollaborationGraphPage />);
    await openNetwork();
    expect(
      await screen.findByText(/Module readiness is disabled/i),
    ).toBeInTheDocument();
    const relTable = screen.getByRole("table", {
      name: /Accessible list of collaboration graph relationships/i,
    });
    expect(within(relTable).getByText("2 reviews")).toBeInTheDocument();
    expect(document.querySelectorAll('[data-node-id^="module:"]')).toHaveLength(
      0,
    );
  });

  it("handles empty graph state and partial readiness error without hiding graph data", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/collaboration-graph": () => ({
        body: { nodes: [], edges: [] },
      }),
      "GET /api/v1/tenants/acme/readiness-map": () => ({
        body: { enabled: false, modules: [] },
      }),
    });
    const { unmount } = render(<CollaborationGraphPage />);
    expect(
      await screen.findByText(/No collaboration graph data is available yet/i),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Open consent settings" }),
    ).toHaveAttribute("href", "/settings/consents");
    unmount();

    // Partial failure: graph loads, readiness fails -> graph remains visible + retry button.
    let readinessCalls = 0;
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/collaboration-graph": () => ({
        body: fullFourMemberGraph(),
      }),
      "GET /api/v1/tenants/acme/readiness-map": () => {
        readinessCalls += 1;
        if (readinessCalls === 1) {
          return { status: 500, body: { detail: "readiness boom" } };
        }
        return { body: fullReadiness() };
      },
    });
    const user = userEvent.setup();
    render(<CollaborationGraphPage />);
    await openNetwork();
    expect(
      await screen.findByText(/Module readiness could not be loaded/i),
    ).toBeInTheDocument();
    const relTable = screen.getByRole("table", {
      name: /Accessible list of collaboration graph relationships/i,
    });
    expect(within(relTable).getByText("5 file changes")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Retry readiness" }));
    await waitFor(() =>
      expect(
        screen.queryByText(/Module readiness could not be loaded/i),
      ).toBeNull(),
    );
    expect(
      document.querySelector('[data-node-id="module:billing"]'),
    ).toHaveAttribute("data-single-touch", "true");
  });

  it("shows loading, handles graph API error with retry, and blocks unauthorized sessions", async () => {
    let calls = 0;
    let currentMe: MePayload = ME_READY;
    stubApi({
      "GET /api/v1/me": () => ({ body: currentMe }),
      "GET /api/v1/tenants/acme/collaboration-graph": () => {
        calls += 1;
        if (calls === 1) {
          return { status: 503, body: { detail: "graph unavailable" } };
        }
        return {
          body: {
            nodes: [{ id: "member:alice-a", kind: "member", label: "alice-a" }],
            edges: [],
          },
        };
      },
      "GET /api/v1/tenants/acme/readiness-map": () => ({
        body: { enabled: false, modules: [] },
      }),
    });
    const user = userEvent.setup();
    const { unmount } = render(<CollaborationGraphPage />);
    expect(
      await screen.findByText(/The server had a problem/),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Retry" }));
    await openNetwork();
    const aliceBtn = await screen.findByRole("button", { name: "alice-a" });
    await user.click(aliceBtn);
    expect(aliceBtn).toHaveAttribute("aria-pressed", "true");
    unmount();

    // Unauthorized session -> shows GitHub App install CTA.
    currentMe = { ...ME_READY, authorized: false, tenant_slug: null };
    render(<CollaborationGraphPage />);
    expect(
      await screen.findByRole("link", { name: /Install the GitHub App/i }),
    ).toBeInTheDocument();
  });

  it("resets loaded data, clears selection, and ignores delayed responses on in-place tenant switch", async () => {
    const betaGraph = deferredResponse<CollaborationGraphPayload>();
    const acmeDelayedReadiness = deferredResponse<ReadinessMapPayload>();
    let activeSlug = "acme";
    mockUseMeOverride.fn = () => ({
      state: {
        status: "ready",
        me: { ...ME_READY, tenant_slug: activeSlug },
      },
      reload: () => {},
    });

    vi.stubGlobal(
      "fetch",
      vi.fn((input: string | URL | Request) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/api/v1/tenants/acme/collaboration-graph") {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                nodes: [
                  { id: "member:alice-a", kind: "member", label: "alice-a" },
                ],
                edges: [],
              }),
              { status: 200, headers: { "Content-Type": "application/json" } },
            ),
          );
        }
        if (url.pathname === "/api/v1/tenants/acme/readiness-map") {
          return acmeDelayedReadiness.promise;
        }
        if (url.pathname === "/api/v1/tenants/beta/collaboration-graph") {
          return betaGraph.promise;
        }
        if (url.pathname === "/api/v1/tenants/beta/readiness-map") {
          return Promise.resolve(
            new Response(JSON.stringify({ enabled: false, modules: [] }), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        return Promise.resolve(new Response("{}", { status: 404 }));
      }),
    );

    const user = userEvent.setup();
    const { rerender } = render(<CollaborationGraphPage />);
    await openNetwork();

    const aliceBtn = await screen.findByRole("button", { name: "alice-a" });
    await user.click(aliceBtn);
    expect(aliceBtn).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("Member: alice-a")).toBeInTheDocument();

    // In-place rerender of the exact same tree to tenant "beta" while beta is pending.
    activeSlug = "beta";
    rerender(<CollaborationGraphPage />);

    expect(
      screen.getByText("Loading collaboration graph…"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "alice-a" })).toBeNull();
    expect(screen.queryByText("Member: alice-a")).toBeNull();

    // Delayed response from previous tenant resolves while beta is still loading.
    await act(async () => {
      acmeDelayedReadiness.resolveJson({
        enabled: true,
        modules: [
          {
            module: "stale-acme-mod",
            author_count: 1,
            review_count: 0,
            pr_count: 1,
            members: {},
          },
        ],
      });
    });
    expect(screen.queryByText("stale-acme-mod")).toBeNull();
    expect(screen.queryByRole("button", { name: "alice-a" })).toBeNull();

    // Beta resolves cleanly with no carried-over selection or acme data.
    await act(async () => {
      betaGraph.resolveJson({
        nodes: [{ id: "member:bob-b", kind: "member", label: "bob-b" }],
        edges: [],
      });
    });
    await openNetwork();
    expect(
      await screen.findByRole("button", { name: "bob-b" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "alice-a" })).toBeNull();
    expect(screen.queryByText("stale-acme-mod")).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("Nothing selected.");
  });

  it("ignores delayed stale graph payload from previous tenant after fast switch", async () => {
    const acmeDelayedGraph = deferredResponse<CollaborationGraphPayload>();
    let activeSlug = "acme";
    mockUseMeOverride.fn = () => ({
      state: {
        status: "ready",
        me: { ...ME_READY, tenant_slug: activeSlug },
      },
      reload: () => {},
    });

    vi.stubGlobal(
      "fetch",
      vi.fn((input: string | URL | Request) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/api/v1/tenants/acme/collaboration-graph") {
          return acmeDelayedGraph.promise;
        }
        if (url.pathname === "/api/v1/tenants/acme/readiness-map") {
          return Promise.resolve(
            new Response(JSON.stringify({ enabled: false, modules: [] }), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (url.pathname === "/api/v1/tenants/beta/collaboration-graph") {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                nodes: [{ id: "member:bob-b", kind: "member", label: "bob-b" }],
                edges: [],
              }),
              { status: 200, headers: { "Content-Type": "application/json" } },
            ),
          );
        }
        if (url.pathname === "/api/v1/tenants/beta/readiness-map") {
          return Promise.resolve(
            new Response(JSON.stringify({ enabled: false, modules: [] }), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        return Promise.resolve(new Response("{}", { status: 404 }));
      }),
    );

    const { rerender } = render(<CollaborationGraphPage />);
    expect(
      screen.getByText("Loading collaboration graph…"),
    ).toBeInTheDocument();

    activeSlug = "beta";
    rerender(<CollaborationGraphPage />);
    await openNetwork();
    expect(
      await screen.findByRole("button", { name: "bob-b" }),
    ).toBeInTheDocument();

    await act(async () => {
      acmeDelayedGraph.resolveJson({
        nodes: [{ id: "member:alice-a", kind: "member", label: "alice-a" }],
        edges: [],
      });
    });
    expect(screen.getByRole("button", { name: "bob-b" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "alice-a" })).toBeNull();
  });

  it("suppresses overlapping crossing-edge badges in overview and reveals exact badge on node selection", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/collaboration-graph": () => ({
        body: {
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
        },
      }),
      "GET /api/v1/tenants/acme/readiness-map": () => ({
        body: { enabled: false, modules: [] },
      }),
    });
    const user = userEvent.setup();
    render(<CollaborationGraphPage />);
    await openNetwork();
    expect(
      await screen.findByRole("group", { name: /Collaboration graph/i }),
    ).toBeInTheDocument();

    // Overview: both colliding badges are suppressed; no overlapping pills remain.
    const overviewBadges = getRenderedBadges();
    expect(countOverlappingBadges(overviewBadges)).toBe(0);
    expect(overviewBadges).toHaveLength(0);
    expect(
      screen.getByText(/2 overlapping edge count labels are hidden/i),
    ).toBeInTheDocument();

    // Complete accurate counts remain in the Relationships table.
    const relTable = screen.getByRole("table", {
      name: /Accessible list of collaboration graph relationships/i,
    });
    expect(within(relTable).getByText("2 file changes")).toBeInTheDocument();
    expect(within(relTable).getByText("9 file changes")).toBeInTheDocument();

    // Selecting member a leaves only a -> y (no collision), so badge "2" appears.
    await user.click(screen.getByRole("button", { name: "a" }));
    const aBadges = getRenderedBadges();
    expect(countOverlappingBadges(aBadges)).toBe(0);
    expect(aBadges.map((badge) => badge.text)).toEqual(["2"]);
    expect(screen.getByRole("status")).toHaveTextContent("2 file changes");
    expect(
      screen.queryByText(/overlapping edge count labels are hidden/i),
    ).toBeNull();

    // Selecting member b reveals only badge "9".
    await user.click(screen.getByRole("button", { name: "b" }));
    expect(getRenderedBadges().map((badge) => badge.text)).toEqual(["9"]);
    expect(screen.getByRole("status")).toHaveTextContent("9 file changes");

    // Clearing selection restores overview suppression.
    await user.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(getRenderedBadges()).toHaveLength(0);
  });

  it("retains non-colliding corner badges in dense 4x4 overview and shows all incident counts on selection", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/collaboration-graph": () => ({
        body: makeCompleteBipartitePayload(4),
      }),
      "GET /api/v1/tenants/acme/readiness-map": () => ({
        body: { enabled: false, modules: [] },
      }),
    });
    const user = userEvent.setup();
    render(<CollaborationGraphPage />);
    await openNetwork();
    expect(
      await screen.findByRole("group", { name: /Collaboration graph/i }),
    ).toBeInTheDocument();

    const overviewBadges = getRenderedBadges();
    expect(countOverlappingBadges(overviewBadges)).toBe(0);
    // Only extreme corners a->w (1) and d->z (16) do not collide in the 4x4 grid.
    expect(overviewBadges.map((badge) => badge.text).sort()).toEqual([
      "1",
      "16",
    ]);
    expect(
      screen.getByText(/14 overlapping edge count labels are hidden/i),
    ).toBeInTheDocument();

    const relTable = screen.getByRole("table", {
      name: /Accessible list of collaboration graph relationships/i,
    });
    expect(within(relTable).getAllByRole("row")).toHaveLength(17);

    // Selecting member a leaves 4 vertically separated edges -> all 4 badges visible.
    await user.click(screen.getByRole("button", { name: "a" }));
    const aBadges = getRenderedBadges();
    expect(countOverlappingBadges(aBadges)).toBe(0);
    expect(aBadges.map((badge) => badge.text)).toEqual(["1", "2", "3", "4"]);
    expect(
      screen.queryByText(/overlapping edge count labels are hidden/i),
    ).toBeNull();
  });

  it("suppresses colliding multi-digit bidirectional review badges even when incident node is selected", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/collaboration-graph": () => ({
        body: {
          nodes: [
            { id: "a", kind: "member", label: "a" },
            { id: "b", kind: "member", label: "b" },
          ],
          edges: [
            { source: "a", target: "b", kind: "review", count: 123 },
            { source: "b", target: "a", kind: "review", count: 456 },
          ],
        },
      }),
      "GET /api/v1/tenants/acme/readiness-map": () => ({
        body: { enabled: false, modules: [] },
      }),
    });
    const user = userEvent.setup();
    render(<CollaborationGraphPage />);
    await openNetwork();
    expect(
      await screen.findByRole("group", { name: /Collaboration graph/i }),
    ).toBeInTheDocument();

    expect(getRenderedBadges()).toHaveLength(0);
    const relTable = screen.getByRole("table", {
      name: /Accessible list of collaboration graph relationships/i,
    });
    expect(within(relTable).getByText("123 reviews")).toBeInTheDocument();
    expect(within(relTable).getByText("456 reviews")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "a" }));
    expect(getRenderedBadges()).toHaveLength(0);
    const status = screen.getByRole("status");
    expect(status).toHaveTextContent("123 reviews");
    expect(status).toHaveTextContent("456 reviews");
    expect(
      screen.getByText(/2 overlapping edge count labels are hidden/i),
    ).toBeInTheDocument();
  });

  it("handles long member and module labels and keyboard Enter/Space/Escape on SVG nodes", async () => {
    const longMember = "student-with-an-unusually-long-github-handle-name";
    const longModule = "very-long-top-level-module-directory-name-segment";
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/collaboration-graph": () => ({
        body: {
          nodes: [
            { id: `member:${longMember}`, kind: "member", label: longMember },
            { id: `module:${longModule}`, kind: "module", label: longModule },
          ],
          edges: [
            {
              source: `member:${longMember}`,
              target: `module:${longModule}`,
              kind: "authored_in_module",
              count: 1,
            },
          ],
        },
      }),
      "GET /api/v1/tenants/acme/readiness-map": () => ({
        body: {
          enabled: true,
          modules: [
            {
              module: longModule,
              author_count: 1,
              review_count: 0,
              pr_count: 1,
              members: {},
            },
          ],
        },
      }),
    });
    const user = userEvent.setup();
    render(<CollaborationGraphPage />);
    await openNetwork();
    const svgNode = await screen.findByRole("button", {
      name: new RegExp(`Member ${longMember}`),
    });
    svgNode.focus();
    await user.keyboard("{Enter}");
    expect(svgNode).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("status")).toHaveTextContent(longModule);
    await user.keyboard("{Escape}");
    expect(svgNode).toHaveAttribute("aria-pressed", "false");
    await user.keyboard(" ");
    expect(svgNode).toHaveAttribute("aria-pressed", "true");
  });

  it("shows explicit zero-consented-members banner and enabled-empty readiness notice for module-only graphs", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/collaboration-graph": () => ({
        body: {
          nodes: [
            { id: "module:api", kind: "module", label: "api" },
            { id: "module:web", kind: "module", label: "web" },
          ],
          edges: [
            {
              source: "module:api",
              target: "module:web",
              kind: "co_change",
              count: 2,
            },
          ],
        },
      }),
      "GET /api/v1/tenants/acme/readiness-map": () => ({
        body: { enabled: true, modules: [] },
      }),
    });
    render(<CollaborationGraphPage />);
    await openNetwork();
    expect(await screen.findByText("No members to show")).toBeInTheDocument();
    expect(
      screen.getByText(/No human-authored module metadata is available/i),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("group", { name: "Graph legend" }),
    ).toBeInTheDocument();
  });

  it("pins the selection details to the viewport and keeps the pressed node clear of them", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/collaboration-graph": () => ({
        body: fullFourMemberGraph(),
      }),
      "GET /api/v1/tenants/acme/readiness-map": () => ({
        body: fullReadiness(),
      }),
    });
    const user = userEvent.setup();
    render(<CollaborationGraphPage />);
    await openNetwork();
    const alice = await screen.findByRole("button", { name: "alice" });
    const rect = (top: number) => ({ top, bottom: top + 40 }) as DOMRect;
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
      function (this: HTMLElement) {
        return rect(this.getAttribute("role") === "status" ? 500 : 600);
      },
    );
    const scrollIntoView = vi.fn();
    alice.scrollIntoView = scrollIntoView;

    await user.click(alice);
    const details = screen.getByRole("region", { name: "Selection details" });
    expect(details).toHaveAttribute("tabindex", "0");
    expect(screen.getByRole("status")).toHaveClass("sticky", "bottom-0");
    expect(document.documentElement.style.scrollPaddingBottom).not.toBe("");
    expect(scrollIntoView).toHaveBeenCalledWith({ block: "nearest" });

    await user.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(screen.getByRole("status")).not.toHaveClass("sticky");
    expect(document.documentElement.style.scrollPaddingBottom).toBe("");
  });

  it("clears the selection with Escape from the details and returns to its button", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/collaboration-graph": () => ({
        body: fullFourMemberGraph(),
      }),
      "GET /api/v1/tenants/acme/readiness-map": () => ({
        body: fullReadiness(),
      }),
    });
    const user = userEvent.setup();
    render(<CollaborationGraphPage />);
    await openNetwork();
    const alice = await screen.findByRole("button", { name: "alice" });
    await user.click(alice);
    screen.getByRole("region", { name: "Selection details" }).focus();
    await user.keyboard("{Escape}");
    expect(alice).toHaveAttribute("aria-pressed", "false");
    expect(alice).toHaveFocus();
  });

  it("uses plain words and names the relationships table for the keyboard", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/collaboration-graph": () => ({
        body: fullFourMemberGraph(),
      }),
      "GET /api/v1/tenants/acme/readiness-map": () => ({
        body: fullReadiness(),
      }),
    });
    render(<CollaborationGraphPage />);
    await openNetwork();
    expect(
      screen.getByRole("region", { name: "Relationships" }),
    ).toHaveAttribute("tabindex", "0");
    const text = document.body.innerHTML;
    expect(text).not.toMatch(
      /Node sizes|changed-file|Centrality|consented|\bnodes?\b(?!-)|chip below/,
    );
    expect(document.body).toHaveTextContent("No one is ranked or scored.");
    expect(document.body).toHaveTextContent(
      "“Authored in module” counts changed files",
    );
  });

  it("shortens long reviewer names, keeps them apart and keeps the whole name", async () => {
    const logins = [
      "student-number-1-of-the-second-team",
      "student-number-2-of-the-second-team",
    ];
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/collaboration-graph": () => ({
        body: {
          nodes: logins.map((label) => ({
            id: `member:${label}`,
            kind: "member",
            label,
          })),
          edges: [],
        },
      }),
      "GET /api/v1/tenants/acme/readiness-map": () => ({
        body: fullReadiness(),
      }),
    });
    render(<CollaborationGraphPage />);
    const table = await screen.findByRole("table", {
      name: "Reviews by author and reviewer",
    });
    const columns = within(table).getAllByRole("columnheader").slice(1);
    const shown = columns.map(
      (column) => column.querySelector('[aria-hidden="true"]')?.textContent,
    );
    expect(new Set(shown).size).toBe(2);
    for (const [index, column] of columns.entries()) {
      expect(shown[index]?.length).toBeLessThanOrEqual(18);
      expect(within(column).getByText(logins[index])).toHaveClass("sr-only");
      expect(
        within(table).getByRole("rowheader", { name: logins[index] }),
      ).toBeInTheDocument();
    }
  });

  it("updates the scroll padding when the panel changes size", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/collaboration-graph": () => ({
        body: fullFourMemberGraph(),
      }),
      "GET /api/v1/tenants/acme/readiness-map": () => ({
        body: fullReadiness(),
      }),
    });
    let height = 156;
    vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockImplementation(
      () => height,
    );
    const observed = new Map<Element, () => void>();
    vi.stubGlobal(
      "ResizeObserver",
      class {
        constructor(private readonly callback: () => void) {}
        observe(element: Element) {
          observed.set(element, this.callback);
        }
        disconnect() {
          observed.clear();
        }
      },
    );
    const user = userEvent.setup();
    render(<CollaborationGraphPage />);
    await openNetwork();
    await user.click(await screen.findByRole("button", { name: "alice" }));

    const root = document.documentElement;
    expect(root.style.scrollPaddingBottom).toBe("164px");
    height = 338;
    act(() => observed.get(screen.getByRole("status"))?.());
    expect(root.style.scrollPaddingBottom).toBe("346px");

    // Window resize is the fallback where ResizeObserver does not exist.
    height = 200;
    act(() => void window.dispatchEvent(new Event("resize")));
    expect(root.style.scrollPaddingBottom).toBe("208px");

    await user.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(observed.size).toBe(0);
    act(() => void window.dispatchEvent(new Event("resize")));
    expect(root.style.scrollPaddingBottom).toBe("");
  });

  it("says who reviewed whom in the legend, table, cards, details and edge titles", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/collaboration-graph": () => ({
        body: fullFourMemberGraph(),
      }),
      "GET /api/v1/tenants/acme/readiness-map": () => ({
        body: fullReadiness(),
      }),
    });
    const user = userEvent.setup();
    render(<CollaborationGraphPage />);
    await openNetwork();
    await user.click(await screen.findByRole("button", { name: "alice" }));

    const details = screen.getByRole("region", { name: "Selection details" });
    expect(details).toHaveTextContent("bob reviewed alice (3 reviews)");
    expect(details).toHaveTextContent("alice reviewed dave (1 review)");
    expect(details).toHaveTextContent(
      "Authored in module: alice → backend (5 file changes)",
    );
    expect(details).not.toHaveTextContent("bob → alice");

    const legend = screen.getByRole("group", { name: "Graph legend" });
    expect(legend).toHaveTextContent("Review (reviewer → PR author)");
    const table = screen.getByRole("table", {
      name: /Accessible list of collaboration graph relationships/i,
    });
    expect(
      within(table).getAllByText("Review (reviewer → PR author)"),
    ).toHaveLength(2);
    const cards = document.querySelector("ul.sm\\:hidden");
    expect(cards).toHaveTextContent("bob reviewed alice (3 reviews)");
    const titles = Array.from(
      document.querySelectorAll('svg g[aria-hidden="true"] title'),
      (node) => node.textContent,
    );
    expect(titles).toContain("bob reviewed alice (3 reviews)");
  });

  it("keeps focus after Retry, Retry readiness and Clear selection", async () => {
    let graphCalls = 0;
    let readinessCalls = 0;
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/collaboration-graph": () => {
        graphCalls += 1;
        return graphCalls < 3
          ? { status: 500, body: { detail: "graph boom" } }
          : { body: fullFourMemberGraph() };
      },
      "GET /api/v1/tenants/acme/readiness-map": () => {
        readinessCalls += 1;
        return readinessCalls < 5
          ? { status: 500, body: { detail: "readiness boom" } }
          : { body: fullReadiness() };
      },
    });
    const user = userEvent.setup();
    render(<CollaborationGraphPage />);
    const retry = () => screen.findByRole("button", { name: "Retry" });
    await retry();
    expect(document.body).toHaveFocus();

    await user.click(await retry());
    await waitFor(async () => expect(await retry()).toHaveFocus());

    await user.click(await retry());
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Who reviews whom?" }),
      ).toHaveFocus(),
    );

    const retryReadiness = () =>
      screen.findByRole("button", { name: "Retry readiness" });
    await user.click(await retryReadiness());
    await waitFor(async () => expect(await retryReadiness()).toHaveFocus());

    await user.click(await retryReadiness());
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Module readiness" }),
      ).toHaveFocus(),
    );

    await openNetwork();
    const alice = screen.getByRole("button", { name: "alice" });
    await user.click(alice);
    await user.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(alice).toHaveFocus();
    expect(alice).toHaveAttribute("aria-pressed", "false");
  });

  const renderLoaded = async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/collaboration-graph": () => ({
        body: fullFourMemberGraph(),
      }),
      "GET /api/v1/tenants/acme/readiness-map": () => ({
        body: fullReadiness(),
      }),
    });
    render(<CollaborationGraphPage />);
    await screen.findByRole("heading", { name: "Module readiness" });
  };

  it("lays out reviews with authors as rows and reviewers as columns", async () => {
    await renderLoaded();
    const table = screen.getByRole("table", {
      name: "Reviews by author and reviewer",
    });
    const headings = within(table)
      .getAllByRole("columnheader")
      .map((cell) => cell.textContent);
    // No total or score column.
    expect(headings).toEqual([
      "Author ↓ / Reviewer →",
      "alice",
      "bob",
      "carol",
      "dave",
    ]);
    const cellsOf = (author: string) =>
      Array.from(
        within(table)
          .getByRole("rowheader", { name: author })
          .closest("tr")!
          .querySelectorAll("td .sr-only"),
        (node) => node.textContent,
      );
    // bob reviewed alice three times; nobody else did.
    expect(cellsOf("alice")).toEqual([
      "Own work is not counted",
      "bob: 3 reviews on pull requests by alice",
      "carol: 0 reviews on pull requests by alice",
      "dave: 0 reviews on pull requests by alice",
    ]);
    expect(cellsOf("dave")[0]).toBe("alice: 1 review on pull requests by dave");
  });

  it("marks only a cell without reviews as such", async () => {
    await renderLoaded();
    const cell = (text: string) => screen.getByText(text).closest("td")!;
    expect(cell("carol: 0 reviews on pull requests by alice")).toHaveClass(
      "border-dashed",
    );
    expect(cell("bob: 3 reviews on pull requests by alice")).not.toHaveClass(
      "border-dashed",
    );
  });

  it("lists modules at risk first and links them to coaching", async () => {
    await renderLoaded();
    const list = screen
      .getByRole("heading", { name: "Module readiness" })
      .parentElement!.querySelector("ul")!;
    const names = Array.from(
      list.querySelectorAll("li .font-mono"),
      (node) => node.textContent,
    );
    expect(names).toEqual(["billing", "backend", "frontend"]);
    expect(
      screen.getByRole("link", { name: "Plan intervention for billing" }),
    ).toHaveAttribute("href", "/coaching");
    expect(
      screen.getAllByRole("link", { name: /Plan intervention/ }),
    ).toHaveLength(1);
  });

  it("keeps the network view closed, with nothing to tab to, until asked", async () => {
    const user = userEvent.setup();
    await renderLoaded();
    const toggle = screen.getByRole("button", { name: "Show network graph" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("button", { name: "alice" })).toBeNull();
    expect(
      screen.queryByRole("group", { name: /Collaboration graph/i }),
    ).toBeNull();

    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    await user.click(screen.getByRole("button", { name: "alice" }));
    expect(
      screen.getByRole("region", { name: "Selection details" }),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: "Hide network graph" }),
    );
    expect(screen.queryByRole("button", { name: "alice" })).toBeNull();
    await user.click(
      screen.getByRole("button", { name: "Show network graph" }),
    );
    // Closing drops the selection.
    expect(screen.getByRole("button", { name: "alice" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  });
});

import { render, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CollaborationGraphView } from "@/features/collaboration-graph/CollaborationGraphView";
import { ConsentsView } from "@/features/consents/ConsentsView";
import { ContributionMapView } from "@/features/contribution-map/ContributionMapView";
import { DashboardView } from "@/features/dashboard/DashboardView";
import { FindingDetailView } from "@/features/finding-detail/FindingDetailView";
import { FindingsListView } from "@/features/findings/FindingsListView";
import { ProgressView } from "@/features/progress/ProgressView";
import { TransparencyView } from "@/features/transparency/TransparencyView";
import { ME_READY } from "./mockApi";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(window.location.search),
}));

afterEach(() => vi.unstubAllGlobals());

const PAGES: Array<[string, () => React.JSX.Element, string]> = [
  ["Overview", () => <DashboardView />, "Loading dashboard…"],
  ["Progress", () => <ProgressView />, "Loading progress…"],
  ["Findings", () => <FindingsListView />, "Loading findings…"],
  [
    "Finding detail",
    () => <FindingDetailView findingId="f-1" />,
    "Loading finding…",
  ],
  [
    "Contribution map",
    () => <ContributionMapView />,
    "Loading contribution map…",
  ],
  [
    "Collaboration graph",
    () => <CollaborationGraphView />,
    "Loading collaboration graph…",
  ],
  ["Consents", () => <ConsentsView />, "Loading consents…"],
  ["Transparency", () => <TransparencyView />, "Loading audit entries…"],
];

describe("a loading page shows its shape", () => {
  it.each(PAGES)("%s", async (_name, page, words) => {
    // Signed in, and the data never arrives.
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) =>
        String(input).endsWith("/api/v1/me")
          ? Response.json(ME_READY)
          : new Promise<Response>(() => {}),
      ),
    );
    render(page());
    // The first page of the file can take over a second on a busy machine.
    await waitFor(
      () =>
        expect(
          [...document.querySelectorAll('[role="status"]')].map(
            (status) => status.textContent,
          ),
        ).toContain(words),
      { timeout: 4000 },
    );
    const shapes = document.querySelectorAll("[data-placeholder]");
    expect(shapes.length).toBeGreaterThan(0);
    for (const shape of shapes) {
      expect(shape).toHaveAttribute("aria-hidden", "true");
      // Nothing that could be read as data.
      expect(shape.textContent).toBe("");
      // Moving, or written over when motion is reduced.
      expect(shape).toHaveClass("motion-safe:animate-pulse");
      expect(shape.getAttribute("data-words")).toMatch(/…$/);
    }
  });
});

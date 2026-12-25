import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CoachingView } from "@/features/coaching/CoachingView";
import { CollaborationGraphView } from "@/features/collaboration-graph/CollaborationGraphView";
import { ConsentsView } from "@/features/consents/ConsentsView";
import { ContributionMapView } from "@/features/contribution-map/ContributionMapView";
import { DashboardView } from "@/features/dashboard/DashboardView";
import { FindingDetailView } from "@/features/finding-detail/FindingDetailView";
import { FindingsListView } from "@/features/findings/FindingsListView";
import { ProgressView } from "@/features/progress/ProgressView";
import { PulseView } from "@/features/pulse/PulseView";
import { TransparencyView } from "@/features/transparency/TransparencyView";
import { WeeklySummaryView } from "@/features/weekly-summary/WeeklySummaryView";
import { apiGet } from "@/shared/api/http";
import { ME_READY } from "./mockApi";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(window.location.search),
}));

afterEach(() => vi.unstubAllGlobals());

const SERVER_TEXT = "tenant_metrics_cache_timeout: pg pool exhausted";

/** Signed in, and every other request fails the same way. */
function failing(status: number) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) =>
      String(input).endsWith("/api/v1/me")
        ? Response.json(ME_READY)
        : Response.json({ detail: SERVER_TEXT }, { status }),
    ),
  );
}

describe("a failed load is told in plain words", () => {
  const pages: Array<[string, () => React.JSX.Element]> = [
    ["Overview", () => <DashboardView />],
    ["Progress", () => <ProgressView />],
    ["Findings", () => <FindingsListView />],
    ["Finding detail", () => <FindingDetailView findingId="f-1" />],
    ["Coaching", () => <CoachingView />],
    ["Contribution map", () => <ContributionMapView />],
    ["Collaboration graph", () => <CollaborationGraphView />],
    ["Weekly summary", () => <WeeklySummaryView />],
    ["Weekly pulse", () => <PulseView />],
    ["Consents", () => <ConsentsView />],
    ["Transparency", () => <TransparencyView />],
  ];

  it.each(pages)("%s", async (name, page) => {
    failing(500);
    render(page());
    expect((await screen.findAllByRole("alert")).length).toBeGreaterThan(0);
    await new Promise((resolve) => setTimeout(resolve, 50));
    const text = document.body.textContent ?? "";
    expect(text).not.toContain(SERVER_TEXT);
    expect(text).not.toMatch(/status \d{3}|Network error|backend/i);
    // Every alert looks like one. Progress and Consents have their own pull
    // request; they get the sentence from the shared client.
    if (name === "Progress" || name === "Consents") return;
    for (const alert of screen.getAllByRole("alert")) {
      expect(alert.closest('[class*="danger"]')).not.toBeNull();
      // The alert is the message, not its Retry button.
      if (name === "Transparency") {
        expect(alert.querySelector("button")).toBeNull();
      }
    }
  });

  it.each([
    [400, /did not accept/],
    [401, /signed in again|Sign in again/],
    [403, /do not have access/],
    [404, /could not be found/],
    [409, /changed in the meantime/],
    [422, /did not accept/],
    [429, /Too many requests/],
    [502, /had a problem/],
    [418, /did not work/],
  ])("has one sentence for a %i answer", async (status, sentence) => {
    failing(status);
    await expect(apiGet("/api/v1/x")).rejects.toThrow(sentence);
  });

  it("says when the server cannot be reached", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("down")));
    await expect(apiGet("/api/v1/x")).rejects.toThrow(
      "The server could not be reached. Check your connection and try again.",
    );
  });

  it("treats a list of rejected fields like any rejected input", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json({ detail: [{ msg: "Field required" }] }, { status: 422 }),
      ),
    );
    await expect(apiGet("/api/v1/x")).rejects.toThrow(/did not accept/);
  });

  it("accepts an empty successful answer", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(null, { status: 204 })),
    );
    await expect(apiGet("/api/v1/x")).resolves.toBeUndefined();
  });
});

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import HomePage from "@/app/(workspace)/page";
import { ME_READY } from "./mockApi";

vi.mock("next/navigation", () => ({
  usePathname: vi.fn(() => "/"),
  useRouter: vi.fn(() => ({ replace: vi.fn() })),
  useSearchParams: vi.fn(() => new URLSearchParams()),
}));
afterEach(() => vi.unstubAllGlobals());

const DASHBOARD = {
  as_of: "2026-12-10T12:00:00+00:00",
  kpis: Object.fromEntries(
    [
      "prs_awaiting_review",
      "stale_issue_count",
      "milestone_completion",
      "review_concentration_hhi",
    ].map((key) => [
      key,
      { key, value: 1, as_of: "2026-12-10T12:00:00+00:00", n: 9, unit: "prs" },
    ]),
  ),
  has_milestones: false,
  milestone_fallback: null,
  top_findings: [],
};

describe("Overview with the first choice of consents", () => {
  it("asks for the dashboard again after saving, and not before", async () => {
    let loads = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const path = new URL(String(input)).pathname;
        if (path === "/api/v1/me") return Response.json(ME_READY);
        if (path.endsWith("/me/consents")) {
          return Response.json({
            version: 1,
            scopes: ["ingestion", "contribution_map", "ai_signal", "pulse"].map(
              (scope) => ({
                scope,
                version: 1,
                granted: init?.method === "POST",
                granted_at: null,
                withdrawn_at: null,
              }),
            ),
          });
        }
        if (path.endsWith("/repos")) return Response.json([]);
        loads += 1;
        // The reload fails: what is shown has to stay.
        return loads === 1
          ? Response.json(DASHBOARD)
          : Response.json({ detail: "Down" }, { status: 500 });
      }),
    );
    const user = userEvent.setup();
    render(<HomePage />);
    await user.click(
      await screen.findByRole("checkbox", { name: "Repository activity" }),
    );
    await screen.findByRole("heading", { name: "Recommended actions" });
    expect(loads).toBe(1);

    await user.click(screen.getByRole("button", { name: "Save choices" }));
    await screen.findByText(/could not be refreshed/);
    expect(loads).toBe(2);
    expect(
      screen.getByRole("heading", { name: "Recommended actions" }),
    ).toBeVisible();
    await waitFor(() =>
      expect(
        screen.getByText(/Your choices are saved/).parentElement,
      ).toHaveFocus(),
    );
  });
});

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FindingDetailView } from "@/features/finding-detail/FindingDetailView";
import { ME_READY, stubApi } from "./mockApi";

afterEach(() => vi.unstubAllGlobals());

const finding = {
  id: "f-1",
  rule_id: "stale_pr",
  rule_version: 1,
  severity: "warning",
  confidence: "medium",
  priority_score: 90,
  status: "open",
  title: "Stale open pull requests",
  description: "Two PRs have been open for more than seven days.",
  scope: "team",
  action: "Ask the team to review the oldest PR first.",
  falsification:
    "If both PRs are merged or closed today, the finding no longer applies.",
  evidence: { pr_numbers: [12, 13] },
  metrics: { n: 4, weak_signal: true, oldest_days: 9 },
  evidence_links: ["https://github.com/acme/repo/pull/12"],
  dedupe_key: "stale_pr@v1:team:open",
  detected_at: "2026-12-10T11:00:00+00:00",
  resolved_at: null,
};

describe("finding detail page", () => {
  it("shows explainability fields and acknowledges the finding", async () => {
    let status = "open";
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/findings/f-1": () => ({
        body: { ...finding, status },
      }),
      "POST /api/v1/tenants/acme/findings/f-1/acknowledge": () => {
        status = "acknowledged";
        return { body: { ...finding, status } };
      },
    });
    const user = userEvent.setup();
    render(<FindingDetailView findingId="f-1" />);

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Stale open pull requests" }),
      ).toBeVisible(),
    );
    expect(
      screen.getByText(/Ask the team to review the oldest PR/),
    ).toBeVisible();
    expect(screen.getByText(/If both PRs are merged/)).toBeVisible();
    expect(screen.getByText("n = 4")).toBeVisible();
    expect(screen.getByText("Weak signal")).toBeVisible();
    expect(screen.getByRole("link", { name: /pull\/12/ })).toHaveAttribute(
      "href",
      "https://github.com/acme/repo/pull/12",
    );
    await user.click(
      screen.getByRole("button", { name: "Acknowledge finding" }),
    );
    await waitFor(() =>
      expect(
        screen.queryByRole("button", { name: "Acknowledge finding" }),
      ).not.toBeInTheDocument(),
    );
    expect(screen.getByText(/acknowledged/)).toBeVisible();
  });
});

import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import WeeklySummaryPage from "@/app/(workspace)/weekly-summary/page";
import { ME_READY, stubApi } from "./mockApi";

afterEach(() => vi.unstubAllGlobals());

describe("weekly summary page", () => {
  it("shows the status badge, text, provider and citations", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "template",
          text: "Weekly summary (template): Cycle time is 15 hours [F1].",
          provider: "mock",
          citations: [
            {
              fact_id: "F1",
              text: "Cycle time is 15 hours (n=8).",
            },
          ],
        },
      }),
    });
    render(<WeeklySummaryPage />);

    await waitFor(() =>
      expect(screen.getByTestId("summary-status")).toHaveTextContent(
        "Template",
      ),
    );
    expect(screen.getByText("Provider: mock")).toBeVisible();
    expect(screen.getByTestId("summary-text")).toHaveTextContent(
      "Cycle time is 15 hours",
    );
    expect(screen.getByText("[F1]")).toBeVisible();
    expect(screen.getByText("Cycle time is 15 hours (n=8).")).toBeVisible();
  });

  it("shows a refusal without citations", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "refusal",
          text: "Weekly summary refused: not enough data in facts.",
          provider: "none",
          citations: [],
        },
      }),
    });
    render(<WeeklySummaryPage />);

    await waitFor(() =>
      expect(screen.getByTestId("summary-status")).toHaveTextContent("Refusal"),
    );
    expect(screen.getByTestId("summary-text")).toHaveTextContent(
      "not enough data",
    );
    expect(
      screen.getByText("No facts were cited in this summary."),
    ).toBeVisible();
    expect(screen.getByText("Provider: none")).toBeVisible();
  });

  it("shows a loading failure with a retry button", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        status: 500,
        body: { detail: "provider exploded" },
      }),
    });
    render(<WeeklySummaryPage />);
    await waitFor(() =>
      expect(screen.getByText("provider exploded")).toBeVisible(),
    );
    expect(screen.getByRole("button", { name: "Retry" })).toBeVisible();
  });
});

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SimulatorPanel } from "@/features/simulator/SimulatorPanel";

const mocks = vi.hoisted(() => ({ post: vi.fn(), apiState: null as unknown }))
vi.mock("@/shared/components/layout/RequireTenant", () => ({
  RequireTenant: ({ children }: { children: (context: { slug: string }) => ReactNode }) => children({ slug: "team-a" }),
}));
vi.mock("@/shared/api/useApi", () => ({ useApi: () => mocks.apiState }));
vi.mock("@/shared/api/http", () => ({ apiPost: mocks.post }));

describe("simulator panel", () => {
  beforeEach(() => {
    mocks.apiState = { data: [{ id: "repo-1", full_name: "team-a/repo" }], error: null, loading: false, reload: vi.fn() };
    mocks.post.mockReset();
  });

  it("runs a synthetic scenario and displays aggregate paired results and disclosures", async () => {
    mocks.post.mockResolvedValue({ status: "available", metrics: {
      weekly_pr_throughput_mean: {
        baseline: { median: 2, p025: 1, p975: 3, n: 10 },
        scenario: { median: 2, p025: 1, p975: 3, n: 10 },
        paired_delta: { median: 0, p025: 0, p975: 0, n: 10 }, interval_kind: "conditional_simulation", calibrated_prediction_interval: false,
      },
    }, counts: { synthetic_fit_prs: 48, simulated_arrivals: 12, replications: 10 } });
    render(<SimulatorPanel />);
    fireEvent.change(screen.getByLabelText("Repository"), { target: { value: "repo-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Run scenario" }));
    await waitFor(() => expect(mocks.post).toHaveBeenCalledOnce());
    expect(mocks.post.mock.calls[0][1]).toMatchObject({ calibration_mode: "synthetic", repository_id: "repo-1" });
    expect(await screen.findByText("Synthetic scenario results")).toBeInTheDocument();
    expect(screen.getByText(/not a prediction of actual team performance/i)).toBeInTheDocument();
    expect(screen.getByText(/82.9%/)).toBeInTheDocument();
  });

  it("rejects out-of-range replication input before making a request", () => {
    render(<SimulatorPanel />);
    fireEvent.change(screen.getByLabelText("Repository"), { target: { value: "repo-1" } });
    fireEvent.change(screen.getByLabelText("Replications"), { target: { value: "501" } });
    fireEvent.click(screen.getByRole("button", { name: "Run scenario" }));
    expect(screen.getByRole("alert")).toHaveTextContent("10–500 replications");
    expect(mocks.post).not.toHaveBeenCalled();
  });

  it("shows unavailable repository and supports repository retry", () => {
    const reload = vi.fn();
    mocks.apiState = { data: null, error: "Repository list failed.", loading: false, reload };
    render(<SimulatorPanel />);
    fireEvent.click(screen.getByRole("button", { name: "Retry repositories" }));
    expect(reload).toHaveBeenCalledOnce();
  });

  it("shows the explicit unavailable state for historical calibration", async () => {
    mocks.post.mockResolvedValue({ status: "unavailable", reason: "chronology_not_approved", message: "Historical calibration is unavailable until team decisions are approved." });
    render(<SimulatorPanel />);
    fireEvent.change(screen.getByLabelText("Repository"), { target: { value: "repo-1" } });
    fireEvent.change(screen.getByLabelText("Calibration mode"), { target: { value: "historical" } });
    fireEvent.click(screen.getByRole("button", { name: "Run scenario" }));
    expect(await screen.findByText(/Historical calibration is unavailable/)).toBeInTheDocument();
  });

  it("runs only the registered synthetic backtest fixture", async () => {
    mocks.post.mockResolvedValue({ status: "available", holdout: { metric_results: {
      weekly_throughput: { errors: { mae: 0.5, mape_pct: 20, zero_actual_n: 0 }, evaluation_sample_n: 4 },
    } } });
    render(<SimulatorPanel />);
    fireEvent.click(screen.getByRole("button", { name: "Run synthetic backtest" }));
    await waitFor(() => expect(mocks.post).toHaveBeenCalledOnce());
    expect(mocks.post.mock.calls[0][1]).toMatchObject({ fixture_id: "synthetic-known-outcomes-v1" });
    expect(await screen.findByText("Synthetic known-outcome backtest")).toBeInTheDocument();
  });
});

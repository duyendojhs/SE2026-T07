import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import TransparencyPage from "@/app/(workspace)/transparency/page";
import { ME_READY, stubApi } from "./mockApi";

afterEach(() => vi.unstubAllGlobals());

describe("transparency page", () => {
  it("shows a valid audit chain and recent entries", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/audit/verify": () => ({
        body: {
          valid: true,
          checked_entries: 12,
          checkpoint_id: "cp-1",
          reason: "ok",
        },
      }),
      "GET /api/v1/tenants/acme/audit": () => ({
        body: [
          {
            id: "e1",
            actor_hash: "abcdef0123456789abcdef0123456789",
            action: "rules.evaluated",
            resource: "tenant:acme",
            request_hash: "h1",
            prev_hash: "h0",
            entry_hash: "h2",
            created_at: "2026-12-10T12:00:00+00:00",
          },
        ],
      }),
    });
    render(<TransparencyPage />);

    await waitFor(() =>
      expect(screen.getByTestId("audit-verdict")).toHaveTextContent(
        "Chain valid",
      ),
    );
    expect(screen.getByTestId("audit-checked")).toHaveTextContent("12");
    expect(screen.getByText("rules.evaluated")).toBeVisible();
    expect(screen.getByText("tenant:acme")).toBeVisible();
    expect(screen.getByText("abcdef0123456789…")).toBeVisible();
  });

  it("shows the unknown verdict when no checkpoint is available", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/audit/verify": () => ({
        body: {
          valid: "unknown",
          checked_entries: 0,
          checkpoint_id: null,
          reason: "no checkpoint available",
        },
      }),
      "GET /api/v1/tenants/acme/audit": () => ({ body: [] }),
    });
    render(<TransparencyPage />);

    await waitFor(() =>
      expect(screen.getByTestId("audit-verdict")).toHaveTextContent("Unknown"),
    );
    expect(screen.getByText(/no checkpoint available/)).toBeVisible();
    expect(screen.getByText("No audit entries yet.")).toBeVisible();
  });
});

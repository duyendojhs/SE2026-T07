import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import TransparencyPage from "@/app/(workspace)/transparency/page";
import { ME_READY, stubApi } from "./mockApi";

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

describe("transparency page", () => {
  it("shows a valid audit chain, recent entries, scope headers, and privacy backlink", async () => {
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

    const table = screen.getByRole("table");
    for (const header of within(table).getAllByRole("columnheader")) {
      expect(header).toHaveAttribute("scope", "col");
    }

    const privacyLink = screen.getByRole("link", { name: "privacy statement" });
    expect(privacyLink).toHaveAttribute("href", "/privacy");
  });

  it("shows an invalid verdict when chain verification fails", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/audit/verify": () => ({
        body: {
          valid: false,
          checked_entries: 12,
          checkpoint_id: "cp-1",
          reason: "hash mismatch",
        },
      }),
      "GET /api/v1/tenants/acme/audit": () => ({ body: [] }),
    });
    render(<TransparencyPage />);

    await waitFor(() =>
      expect(screen.getByTestId("audit-verdict")).toHaveTextContent(
        "Chain invalid",
      ),
    );
    expect(screen.getByText(/hash mismatch/)).toBeVisible();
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

  function stubVerify(body: Record<string, unknown>) {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/audit/verify": () => ({
        body: { checkpoint_id: "cp-1", checked_entries: 0, ...body },
      }),
      "GET /api/v1/tenants/acme/audit": () => ({ body: [] }),
    });
    render(<TransparencyPage />);
    return screen.findByTestId("audit-verdict");
  }

  it("says what a valid chain does and does not prove", async () => {
    await stubVerify({
      valid: true,
      checked_entries: 12,
      reason: "chain and checkpoint verified",
      anchor: "verified",
    });
    const meaning = screen.getByTestId("audit-meaning");
    expect(meaning).toHaveTextContent(
      "have not been changed since they were chained",
    );
    expect(meaning).toHaveTextContent(
      "does not prove that every action was recorded",
    );
    expect(meaning).toHaveTextContent("separate file");
  });

  it("warns that there is no separate checkpoint copy when none is configured", async () => {
    await stubVerify({
      valid: true,
      checked_entries: 3,
      reason: "chain and checkpoint verified",
      anchor: "not_configured",
    });
    expect(screen.getByTestId("audit-meaning")).toHaveTextContent(
      "No separate copy of the checkpoint is set up",
    );
  });

  it.each([
    ["checkpoint entry is missing", "points to is missing"],
    ["checkpoint entry tenant mismatch", "another workspace"],
    ["checkpoint hash mismatch", "does not match the entry it points to"],
    ["prev_hash mismatch", "does not link to the entry before it"],
    ["seq mismatch", "gap or is out of order"],
    ["entry hash mismatch", "no longer match its fingerprint"],
    ["checkpoint anchor missing", "separate copy of the checkpoint is missing"],
    ["checkpoint anchor unreadable", "could not be read"],
    ["checkpoint anchor mismatch", "does not match its separate copy"],
    ["a new reason", "does not recognise"],
  ])("explains an invalid chain (%s)", async (reason, words) => {
    await stubVerify({ valid: false, reason });
    const meaning = screen.getByTestId("audit-meaning");
    expect(meaning).toHaveTextContent(words);
    expect(meaning).toHaveTextContent("does not say who changed anything");
    expect(meaning).toHaveTextContent("Tell the workspace owner");
    expect(screen.getByText(`Reason: ${reason}`)).toBeVisible();
    expect(screen.queryByText(/Checked entries/)).toBeNull();
  });

  it("says that a missing checkpoint is not a failure", async () => {
    await stubVerify({
      valid: "unknown",
      checkpoint_id: null,
      reason: "no checkpoint available",
    });
    expect(screen.getByTestId("audit-meaning")).toHaveTextContent(
      "This is not a failure",
    );
    expect(screen.queryByText(/Checked entries/)).toBeNull();
  });

  it("does not show an empty chain as a passed check", async () => {
    const verdict = await stubVerify({
      valid: true,
      checkpoint_id: null,
      reason: "empty chain",
    });
    expect(verdict).toHaveTextContent("Nothing to verify yet");
    expect(screen.getByTestId("audit-meaning")).toHaveTextContent(
      "This is not a passed check",
    );
    expect(screen.queryByText(/Chain valid/)).toBeNull();
    expect(screen.queryByText(/Checked entries/)).toBeNull();
  });

  it("renders audit verification errors as alerts with retry", async () => {
    let attempts = 0;
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/audit/verify": () => {
        attempts += 1;
        if (attempts === 1) {
          return { status: 500, body: { detail: "verify unavailable" } };
        }
        return {
          body: {
            valid: true,
            checked_entries: 4,
            checkpoint_id: "cp-2",
            reason: "ok",
          },
        };
      },
      "GET /api/v1/tenants/acme/audit": () => ({ body: [] }),
    });
    const user = userEvent.setup();
    render(<TransparencyPage />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("verify unavailable");
    await user.click(within(alert).getByRole("button", { name: "Retry" }));
    await waitFor(() =>
      expect(screen.getByTestId("audit-verdict")).toHaveTextContent(
        "Chain valid",
      ),
    );
    expect(attempts).toBe(2);
  });

  it("blocks unauthenticated guests and unauthorized users from tenant audit data", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ status: 401, body: { detail: "unauth" } }),
    });
    const { unmount } = render(<TransparencyPage />);
    await waitFor(() =>
      expect(screen.getByText(/Sign in required/i)).toBeVisible(),
    );
    expect(document.getElementById("audit-verification")).toBeNull();
    unmount();

    stubApi({
      "GET /api/v1/me": () => ({
        body: {
          ...ME_READY,
          tenant_slug: null,
          role: null,
          member_id: null,
          authorized: false,
        },
      }),
    });
    render(<TransparencyPage />);
    await waitFor(() =>
      expect(screen.getByText(/No workspace authorized/i)).toBeVisible(),
    );
    expect(document.getElementById("audit-verification")).toBeNull();
  });

  it("focuses and scrolls to #audit-verification after async workspace load", async () => {
    window.location.hash = "#audit-verification";
    const originalScrollIntoView = Element.prototype.scrollIntoView;
    const scrollSpy = vi.fn();
    Element.prototype.scrollIntoView = scrollSpy;

    try {
      stubApi({
        "GET /api/v1/me": () => ({ body: ME_READY }),
        "GET /api/v1/tenants/acme/audit/verify": () => ({
          body: {
            valid: true,
            checked_entries: 1,
            checkpoint_id: "cp-1",
            reason: "ok",
          },
        }),
        "GET /api/v1/tenants/acme/audit": () => ({ body: [] }),
      });
      render(<TransparencyPage />);

      const heading = await screen.findByRole("heading", {
        name: "Audit chain verification",
      });
      expect(heading).toHaveAttribute("id", "audit-verification");
      await waitFor(() => expect(heading).toHaveFocus());
      expect(scrollSpy).toHaveBeenCalled();
    } finally {
      Element.prototype.scrollIntoView = originalScrollIntoView;
    }
  });
});

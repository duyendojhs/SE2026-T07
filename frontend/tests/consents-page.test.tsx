import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import ConsentsPage from "@/app/(workspace)/settings/consents/page";
import { jsonBody, ME_READY, stubApi } from "./mockApi";

afterEach(() => vi.unstubAllGlobals());

function state(granted: Record<string, boolean>) {
  return {
    version: 1,
    scopes: ["ingestion", "contribution_map", "ai_signal"].map((scope) => ({
      scope,
      alias:
        scope === "ingestion" ? "a" : scope === "contribution_map" ? "b" : "c",
      version: 1,
      granted: granted[scope] ?? false,
      granted_at: granted[scope] ? "2026-12-10T10:00:00+00:00" : null,
      withdrawn_at: granted[scope] ? null : null,
    })),
  };
}

describe("consents page", () => {
  it("starts with every scope unchecked and grants via POST", async () => {
    const granted: Record<string, boolean> = {};
    const posts: Array<{ path: string; body: unknown }> = [];
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({ body: state(granted) }),
      "POST /api/v1/tenants/acme/me/consents": (init) => {
        const body = jsonBody(init) as { scope: string };
        posts.push({ path: "grant", body });
        granted[body.scope] = true;
        return { body: { scope: body.scope, granted: true } };
      },
    });
    const user = userEvent.setup();
    render(<ConsentsPage />);

    const checkboxes = await screen.findAllByRole("checkbox");
    expect(checkboxes).toHaveLength(3);
    for (const box of checkboxes) expect(box).not.toBeChecked();
    expect(
      screen.queryByRole("button", { name: /^Withdraw/ }),
    ).not.toBeInTheDocument();

    await user.click(
      screen.getByRole("checkbox", { name: /Contribution map \(b\)/ }),
    );
    await waitFor(() =>
      expect(posts).toEqual([
        { path: "grant", body: { scope: "contribution_map" } },
      ]),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("checkbox", { name: /Contribution map \(b\)/ }),
      ).toBeChecked(),
    );
  });

  it("withdraws ingestion and shows the 24-hour purge notice", async () => {
    const granted: Record<string, boolean> = {
      ingestion: true,
      contribution_map: false,
      ai_signal: false,
    };
    const withdrawCalls: string[] = [];
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({ body: state(granted) }),
      "POST /api/v1/tenants/acme/me/consents/ingestion/withdraw": () => {
        withdrawCalls.push("ingestion");
        granted.ingestion = false;
        return {
          body: { scope: "ingestion", granted: false, purge: "scheduled" },
        };
      },
    });
    const user = userEvent.setup();
    render(<ConsentsPage />);

    const checkbox = await screen.findByRole("checkbox", {
      name: /Ingestion \(a\)/,
    });
    expect(checkbox).toBeChecked();
    await user.click(
      screen.getByRole("button", { name: "Withdraw ingestion" }),
    );
    await waitFor(() => expect(withdrawCalls).toEqual(["ingestion"]));
    expect(await screen.findByRole("status")).toHaveTextContent(
      /within 24 hours/,
    );
    await waitFor(() =>
      expect(
        screen.getByRole("checkbox", { name: /Ingestion \(a\)/ }),
      ).not.toBeChecked(),
    );
  });

  it("lets viewers read but not change consents", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: { ...ME_READY, role: "viewer" } }),
      "GET /api/v1/tenants/acme/me/consents": () => ({
        body: state({ ingestion: true }),
      }),
    });
    render(<ConsentsPage />);
    const checkbox = await screen.findByRole("checkbox", {
      name: /Ingestion \(a\)/,
    });
    expect(checkbox).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Withdraw ingestion" }),
    ).toBeDisabled();
    expect(screen.getByText(/Viewers can review consent states/)).toBeVisible();
  });
});

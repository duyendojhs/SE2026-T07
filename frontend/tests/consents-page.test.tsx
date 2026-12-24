import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import ConsentsPage from "@/app/(workspace)/settings/consents/page";
import { jsonBody, ME_READY, stubApi } from "./mockApi";

afterEach(() => vi.unstubAllGlobals());

function state(granted: Record<string, boolean>) {
  return {
    version: 1,
    scopes: ["ingestion", "contribution_map", "ai_signal", "pulse"].map(
      (scope) => ({
        scope,
        alias:
          scope === "ingestion"
            ? "a"
            : scope === "contribution_map"
              ? "b"
              : scope === "ai_signal"
                ? "c"
                : "d",
        version: 1,
        granted: granted[scope] ?? false,
        granted_at: granted[scope] ? "2026-12-10T10:00:00+00:00" : null,
        withdrawn_at: granted[scope] ? null : null,
      }),
    ),
  };
}

const result = (scope: string) => screen.getByTestId(`result-${scope}`);

/** Grants `scope`, answers its withdrawal with `reply`, then withdraws it. */
async function withdrawWith(
  scope: string,
  reply: { status?: number; body: unknown },
) {
  stubApi({
    "GET /api/v1/me": () => ({ body: ME_READY }),
    "GET /api/v1/tenants/acme/me/consents": () => ({
      body: state({ [scope]: true }),
    }),
    [`POST /api/v1/tenants/acme/me/consents/${scope}/withdraw`]: () => reply,
  });
  const user = userEvent.setup();
  render(<ConsentsPage />);
  await user.click(await screen.findByRole("button", { name: /^Withdraw/ }));
  const confirm = screen.queryByRole("button", { name: "Confirm withdrawal" });
  if (confirm) await user.click(confirm);
  await waitFor(() => expect(result(scope)).not.toBeEmptyDOMElement());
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
    expect(checkboxes).toHaveLength(4);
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
    await user.click(
      screen.getByRole("button", { name: "Confirm withdrawal" }),
    );
    await waitFor(() => expect(withdrawCalls).toEqual(["ingestion"]));
    await waitFor(() =>
      expect(result("ingestion")).toHaveTextContent(/within 24 hours/),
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

  it("grants and withdraws separate pulse consent with an immediate-deletion notice", async () => {
    const granted: Record<string, boolean> = { pulse: true };
    const calls: string[] = [];
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({ body: state(granted) }),
      "POST /api/v1/tenants/acme/me/consents/pulse/withdraw": () => {
        calls.push("withdraw-pulse");
        granted.pulse = false;
        return {
          body: { scope: "pulse", granted: false, pulse_rows_deleted: 1 },
        };
      },
    });
    const user = userEvent.setup();
    render(<ConsentsPage />);

    const checkbox = await screen.findByRole("checkbox", {
      name: /Pulse survey \(d\)/,
    });
    expect(checkbox).toBeChecked();
    await user.click(screen.getByRole("button", { name: "Withdraw pulse" }));
    await user.click(
      screen.getByRole("button", { name: "Confirm withdrawal" }),
    );
    await waitFor(() => expect(calls).toEqual(["withdraw-pulse"]));
    await waitFor(() =>
      expect(result("pulse")).toHaveTextContent(
        /pulse responses are deleted immediately/i,
      ),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("checkbox", { name: /Pulse survey \(d\)/ }),
      ).not.toBeChecked(),
    );
  });

  it.each(["ingestion", "pulse"])(
    "asks before withdrawing %s and sends nothing until confirmed",
    async (scope) => {
      const calls: string[] = [];
      stubApi({
        "GET /api/v1/me": () => ({ body: ME_READY }),
        "GET /api/v1/tenants/acme/me/consents": () => ({
          body: state({ [scope]: true }),
        }),
        [`POST /api/v1/tenants/acme/me/consents/${scope}/withdraw`]: () => {
          calls.push(scope);
          return { body: { scope, granted: false } };
        },
      });
      const user = userEvent.setup();
      render(<ConsentsPage />);

      const box = await screen.findByRole("checkbox", { checked: true });
      for (const opener of [
        box,
        screen.getByRole("button", { name: /^Withdraw/ }),
      ]) {
        await user.click(opener);
        const confirmation = screen.getByRole("group", { name: /^Withdraw/ });
        expect(confirmation).toHaveFocus();
        expect(confirmation).toHaveTextContent(/Granting .*again/);
        expect(box).toBeChecked();
        await user.keyboard("{Escape}");
        expect(screen.queryByRole("group")).not.toBeInTheDocument();
        expect(opener).toHaveFocus();
      }
      await user.click(box);
      await user.click(screen.getByRole("button", { name: "Cancel" }));
      expect(box).toHaveFocus();
      expect(calls).toEqual([]);

      await user.click(box);
      await user.click(
        screen.getByRole("button", { name: "Confirm withdrawal" }),
      );
      await waitFor(() => expect(calls).toEqual([scope]));
    },
  );

  it.each([
    ["scheduled", /queued.*not guaranteed/],
    ["completed", /has been deleted or anonymized/],
    ["already_purged", /was already deleted or anonymized/],
    ["pending_unavailable", /has not been deleted yet/],
    ["skipped_regranted", /nothing was deleted/],
    ["skipped_stale", /could not confirm/],
  ])("words the ingestion result for purge=%s", async (purge, text) => {
    await withdrawWith("ingestion", { body: { purge } });
    expect(result("ingestion")).toHaveTextContent(text);
    expect(screen.getByRole("checkbox", { name: /Ingestion/ })).toHaveFocus();
  });

  it.each([
    [{ body: { rules_error: "boom" } }, /Rules could not be rerun/],
    [{ status: 403, body: { detail: "nope" } }, /Nothing changed: nope/],
    [{ status: 500, body: { detail: "boom" } }, /could not tell.*boom/],
  ])("does not overstate the outcome of %o", async (reply, text) => {
    await withdrawWith("ai_signal", reply);
    expect(result("ai_signal")).toHaveTextContent(text);
  });

  it("drops a grant message once a reload shows that consent withdrawn", async () => {
    const granted: Record<string, boolean> = { ingestion: true };
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({ body: state(granted) }),
      "POST /api/v1/tenants/acme/me/consents": () => {
        granted.pulse = true;
        return { body: { scope: "pulse", granted: true } };
      },
      "POST /api/v1/tenants/acme/me/consents/ingestion/withdraw": () => {
        granted.ingestion = false;
        granted.pulse = false;
        return { body: { purge: "completed" } };
      },
    });
    const user = userEvent.setup();
    render(<ConsentsPage />);
    const pulse = await screen.findByRole("checkbox", { name: /Pulse survey/ });
    await user.click(pulse);
    await waitFor(() => expect(pulse).toBeChecked());
    expect(result("pulse")).toHaveTextContent("Consent granted");

    await user.click(
      screen.getByRole("button", { name: "Withdraw ingestion" }),
    );
    await user.click(
      screen.getByRole("button", { name: "Confirm withdrawal" }),
    );
    await waitFor(() => expect(pulse).not.toBeChecked());
    expect(result("pulse")).toBeEmptyDOMElement();
    expect(result("ingestion")).toHaveTextContent("deleted or anonymized");
  });

  it("closes a confirmation for good when its consent is no longer granted", async () => {
    const granted: Record<string, boolean> = { pulse: true };
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({ body: state(granted) }),
      "POST /api/v1/tenants/acme/me/consents": (init) => {
        const { scope } = jsonBody(init) as { scope: string };
        granted[scope] = true;
        // Another withdrawal ends pulse while its confirmation is open.
        if (scope !== "pulse") granted.pulse = false;
        return { body: { scope, granted: true } };
      },
    });
    const user = userEvent.setup();
    render(<ConsentsPage />);
    await user.click(
      await screen.findByRole("button", { name: "Withdraw pulse" }),
    );
    expect(screen.getByRole("group")).toHaveFocus();

    // fireEvent leaves focus inside the confirmation.
    fireEvent.click(screen.getByRole("checkbox", { name: /Contribution map/ }));
    const pulse = screen.getByRole("checkbox", { name: /Pulse survey/ });
    await waitFor(() => expect(pulse).not.toBeChecked());
    expect(screen.queryByRole("group")).not.toBeInTheDocument();
    expect(pulse).toHaveFocus();

    await user.click(pulse);
    await waitFor(() => expect(pulse).toBeChecked());
    expect(screen.queryByRole("group")).not.toBeInTheDocument();
  });
});

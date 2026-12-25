import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import TransparencyPage from "@/app/(workspace)/transparency/page";
import { ME_READY, stubApi } from "./mockApi";

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

/** The value shown for one term under "Technical details". */
function detail(term: string): HTMLElement {
  const label = screen.getByText(term, { selector: "dt" });
  return label.nextElementSibling as HTMLElement;
}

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
    expect(detail("Checkpoint")).toHaveTextContent("cp-1");
    expect(screen.getByText("Findings checked")).toBeVisible();
    expect(screen.getByText("This workspace")).toBeVisible();
    expect(screen.getByText("abcdef0123456789…")).toBeVisible();
    // The whole code opens by tap or keyboard, not by pointing only.
    await userEvent.click(screen.getByText("abcdef0123456789…"));
    expect(screen.getByText("abcdef0123456789abcdef0123456789")).toBeVisible();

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
    expect(detail("Reason")).toHaveTextContent("hash mismatch");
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
    expect(screen.getByText(/neither a pass nor a failure/)).toBeVisible();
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

  it.each([
    ["verified", "The copy covers only the checkpoint, not later entries."],
    ["not_configured", "could also rewrite the checkpoint"],
    [undefined, "without this check noticing"],
  ])(
    "claims no more for a valid chain than the check proves (anchor %s)",
    async (anchor, anchorWords) => {
      await stubVerify({
        valid: true,
        checked_entries: 12,
        reason: "chain and checkpoint verified",
        anchor,
      });
      const meaning = screen.getByTestId("audit-meaning");
      expect(meaning).toHaveTextContent(
        "the entry named by the latest checkpoint has the hash recorded there",
      );
      expect(meaning).toHaveTextContent(
        "Checkpoints are written only at the first entry and after every 1,000 entries, so someone with database access could change or remove later entries without this check noticing.",
      );
      expect(meaning).toHaveTextContent(
        "does not prove that every action was recorded",
      );
      expect(meaning).toHaveTextContent(anchorWords);
      expect(meaning).not.toHaveTextContent("have not been changed");
    },
  );

  it("does not call the audit entries unchangeable below the table", async () => {
    await stubVerify({ valid: true, reason: "empty chain" });
    const note = screen.getByText(/with a fingerprint/);
    expect(note).toHaveTextContent("The application only adds audit entries");
    expect(note).not.toHaveTextContent("append-only");
    // The page description must not promise it either.
    expect(screen.getByText(/see what was done recently/)).toHaveTextContent(
      "Check that the audit log still fits together and see what was done recently.",
    );
    expect(document.body).not.toHaveTextContent("append-only");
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
    expect(meaning).toHaveTextContent(
      "does not show what happened, who did it or why",
    );
    expect(meaning).toHaveTextContent("Tell the workspace owner");
    // The server's own words are only under "Technical details".
    expect(detail("Reason")).toHaveTextContent(reason);
    expect(detail("Entries checked")).toHaveTextContent("Not counted");
    expect(screen.queryByTestId("audit-checked")).toBeNull();
  });

  it.each([null, ""])(
    "says so when a failed check gives no reason (%j)",
    async (reason) => {
      await stubVerify({ valid: false, reason });
      expect(screen.getByTestId("audit-meaning")).toHaveTextContent(
        "does not recognise",
      );
      expect(detail("Reason")).toHaveTextContent("None given");
    },
  );

  it.each(["checkpoint anchor missing", "checkpoint anchor unreadable"])(
    "does not alarm or reassure when the copy cannot be used (%s)",
    async (reason) => {
      await stubVerify({ valid: false, reason });
      expect(screen.getByTestId("audit-verdict")).toHaveTextContent(
        "Chain invalid",
      );
      const meaning = screen.getByTestId("audit-meaning");
      // The copy is compared only after every entry has passed.
      expect(meaning).toHaveTextContent(
        "The entries passed their own checks, but the checkpoint could not be compared with its copy, so this is not a pass.",
      );
      expect(meaning).toHaveTextContent(
        "Without that copy, someone with database access could have rewritten the entries and the checkpoint together without this check noticing. The result alone does not show what happened, who did it or why.",
      );
      expect(meaning).toHaveTextContent("Tell the workspace owner");
    },
  );

  it.each(["checkpoint anchor mismatch", "seq mismatch", "something new"])(
    "keeps the lost-copy limit off other failed results (%s)",
    async (reason) => {
      await stubVerify({ valid: false, reason });
      expect(screen.getByTestId("audit-meaning")).not.toHaveTextContent(
        "Without that copy",
      );
    },
  );

  it("does not say the entries passed when the copy differs", async () => {
    await stubVerify({ valid: false, reason: "checkpoint anchor mismatch" });
    expect(screen.getByTestId("audit-meaning")).not.toHaveTextContent(
      "passed their own checks",
    );
  });

  it.each([
    [{ valid: true, reason: "chain and checkpoint verified" }],
    [{ valid: true, reason: "empty chain" }],
    [{ valid: "unknown", reason: "no checkpoint available" }],
    [{ valid: false, reason: "seq mismatch" }],
  ])("keeps the technical details closed but there (%j)", async (body) => {
    await stubVerify(body);
    const details = screen.getByText("Technical details").closest("details")!;
    expect(details).not.toHaveAttribute("open");
    expect(detail("Reason")).toHaveTextContent(body.reason);
    // The limits of the check are not inside it.
    expect(details).not.toContainElement(screen.getByTestId("audit-meaning"));
  });

  it("says that a missing checkpoint is not a failure", async () => {
    await stubVerify({
      valid: "unknown",
      checkpoint_id: null,
      reason: "no checkpoint available",
    });
    expect(screen.getByTestId("audit-meaning")).toHaveTextContent(
      "neither a pass nor a failure",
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

  it("shows readable audit times and keeps the exact value", async () => {
    const entry = (id: string, created_at: string) => ({
      id,
      actor_hash: "abc",
      action: `action.${id}`,
      resource: "tenant:acme",
      created_at,
    });
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/audit/verify": () => ({
        body: { valid: true, checked_entries: 3, checkpoint_id: "cp-1" },
      }),
      "GET /api/v1/tenants/acme/audit": () => ({
        body: [
          entry("offset", "2026-12-20T15:30:11.482913+07:00"),
          // The server stores UTC; a value without a zone must not be read as local.
          entry("naive", "2026-12-20T08:30:11.482913"),
          entry("broken", "not a time"),
        ],
      }),
    });
    render(<TransparencyPage />);

    const table = await screen.findByRole("table");
    const times = table.querySelectorAll("time");
    expect([...times].map((time) => time.textContent)).toEqual([
      "Dec 20, 2026, 8:30 AM UTC",
      "Dec 20, 2026, 8:30 AM UTC",
    ]);
    expect(times[0]).toHaveAttribute(
      "datetime",
      "2026-12-20T15:30:11.482913+07:00",
    );
    expect(within(table).getByText("not a time")).toBeVisible();
    expect(table).not.toHaveTextContent("Invalid Date");
  });

  it.each([
    ["verify", "Audit log check"],
    ["log", "Recent actions"],
  ])(
    "keeps focus through a failed %s retry and moves it to the heading on success",
    async (failing, headingName) => {
      let attempts = 0;
      const answer = (which: string, body: unknown) => () => {
        if (which !== failing) return { body };
        attempts += 1;
        return attempts < 3
          ? { status: 500, body: { detail: "outage" } }
          : { body };
      };
      stubApi({
        "GET /api/v1/me": () => ({ body: ME_READY }),
        "GET /api/v1/tenants/acme/audit/verify": answer("verify", {
          valid: true,
          checked_entries: 1,
          checkpoint_id: "cp-1",
        }),
        "GET /api/v1/tenants/acme/audit": answer("log", []),
      });
      const user = userEvent.setup();
      render(<TransparencyPage />);

      const first = await screen.findByRole("alert");
      await user.click(screen.getByRole("button", { name: "Retry" }));
      await waitFor(() => expect(attempts).toBe(2));
      const second = await screen.findByRole("alert");
      // A new alert element, so the repeated failure is announced again.
      expect(second).not.toBe(first);
      const retry = screen.getByRole("button", { name: "Retry" });
      await waitFor(() => expect(retry).toHaveFocus());

      await user.click(retry);
      await waitFor(() =>
        expect(
          screen.getByRole("heading", { name: headingName }),
        ).toHaveFocus(),
      );
      expect(screen.queryByRole("alert")).toBeNull();
    },
  );

  it.each([
    ["succeeds", 200],
    ["fails", 500],
  ])(
    "leaves focus where the user moved it when a retry %s",
    async (_name, status) => {
      stubApi({
        "GET /api/v1/me": () => ({ body: ME_READY }),
        "GET /api/v1/tenants/acme/audit": () => ({ body: [] }),
      });
      const stubbed = globalThis.fetch;
      let attempts = 0;
      let release = () => {};
      const gate = new Promise<void>((resolve) => (release = resolve));
      vi.stubGlobal("fetch", async (input: RequestInfo, init?: RequestInit) => {
        if (!String(input).endsWith("/audit/verify")) {
          return stubbed(input, init);
        }
        attempts += 1;
        if (attempts === 2) await gate;
        const ok = attempts === 2 && status === 200;
        return new Response(
          JSON.stringify(
            ok ? { valid: true, checked_entries: 1 } : { detail: "outage" },
          ),
          {
            status: ok ? 200 : 500,
            headers: { "content-type": "application/json" },
          },
        );
      });
      const user = userEvent.setup();
      render(<TransparencyPage />);

      await screen.findByRole("alert");
      await user.click(screen.getAllByRole("button", { name: "Retry" })[0]);
      const link = screen.getByRole("link", { name: "privacy statement" });
      link.focus();
      await act(async () => release());

      await screen.findByText(
        status === 200
          ? "Chain valid"
          : "The server had a problem. Try again in a moment.",
      );
      expect(link).toHaveFocus();
    },
  );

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
    expect(alert).toHaveTextContent(/The server had a problem/);
    await user.click(screen.getAllByRole("button", { name: "Retry" })[0]);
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
        name: "Audit log check",
      });
      expect(heading).toHaveAttribute("id", "audit-verification");
      await waitFor(() => expect(heading).toHaveFocus());
      expect(scrollSpy).toHaveBeenCalled();
    } finally {
      Element.prototype.scrollIntoView = originalScrollIntoView;
    }
  });
});

import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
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

/** An answer the test releases when it chooses. */
function held(apply: () => unknown) {
  let release = () => {};
  const gate = new Promise<void>((resolve) => (release = resolve));
  return {
    release: () => release(),
    handler: async () => {
      await gate;
      return { body: apply() };
    },
  };
}

type Reply = { status?: number; body: unknown };

/** The list loads once; every later load fails or never answers. */
function brokenReload(
  initial: Record<string, boolean>,
  reload: "fails" | "hangs",
  posts: Record<string, () => Reply>,
) {
  let loads = 0;
  return stubApi({
    "GET /api/v1/me": () => ({ body: ME_READY }),
    "GET /api/v1/tenants/acme/me/consents": () => {
      if (++loads === 1) return { body: state(initial) };
      if (reload === "hangs") return new Promise<Reply>(() => {});
      return { status: 500, body: { detail: "boom" } };
    },
    ...posts,
  });
}

const sent = (calls: ReturnType<typeof stubApi>, path: string) =>
  calls.mock.calls.filter(
    ([url, init]) => init?.method === "POST" && String(url).endsWith(path),
  ).length;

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
      screen.getByRole("checkbox", { name: /^Contribution map/ }),
    );
    await waitFor(() =>
      expect(posts).toEqual([
        { path: "grant", body: { scope: "contribution_map" } },
      ]),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("checkbox", { name: /^Contribution map/ }),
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
      name: /^Repository activity/,
    });
    expect(checkbox).toBeChecked();
    await user.click(
      screen.getByRole("button", { name: "Withdraw repository activity" }),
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
        screen.getByRole("checkbox", { name: /^Repository activity/ }),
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
      name: /^Repository activity/,
    });
    expect(checkbox).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Withdraw repository activity" }),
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
      name: /^Weekly pulse/,
    });
    expect(checkbox).toBeChecked();
    await user.click(
      screen.getByRole("button", { name: "Withdraw weekly pulse" }),
    );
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
        screen.getByRole("checkbox", { name: /^Weekly pulse/ }),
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
    expect(
      screen.getByRole("checkbox", { name: /Repository activity/ }),
    ).toHaveFocus();
  });

  it.each([
    [{ body: { rules_error: "boom" } }, /Findings could not be checked again/],
    [
      { status: 403, body: { detail: "nope" } },
      /Nothing changed: you are not allowed to change this consent\./,
    ],
    [
      { status: 429, body: { detail: "nope" } },
      /Nothing changed: there were too many requests\./,
    ],
    [{ status: 500, body: { detail: "boom" } }, /could not tell/],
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
    const pulse = await screen.findByRole("checkbox", { name: /Weekly pulse/ });
    await user.click(pulse);
    await waitFor(() => expect(pulse).toBeChecked());
    expect(result("pulse")).toHaveTextContent("Consent granted");

    await user.click(
      screen.getByRole("button", { name: "Withdraw repository activity" }),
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
      await screen.findByRole("button", { name: "Withdraw weekly pulse" }),
    );
    expect(screen.getByRole("group")).toHaveFocus();

    // fireEvent leaves focus inside the confirmation.
    fireEvent.click(screen.getByRole("checkbox", { name: /Contribution map/ }));
    const pulse = screen.getByRole("checkbox", { name: /Weekly pulse/ });
    await waitFor(() => expect(pulse).not.toBeChecked());
    expect(screen.queryByRole("group")).not.toBeInTheDocument();
    expect(pulse).toHaveFocus();

    await user.click(pulse);
    await waitFor(() => expect(pulse).toBeChecked());
    expect(screen.queryByRole("group")).not.toBeInTheDocument();
  });

  it("keeps each scope busy until its own change has finished", async () => {
    const granted: Record<string, boolean> = {
      contribution_map: true,
      ai_signal: true,
    };
    const map = held(() => ((granted.contribution_map = false), {}));
    const ai = held(() => ((granted.ai_signal = false), {}));
    const calls = stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({ body: state(granted) }),
      "POST /api/v1/tenants/acme/me/consents/contribution_map/withdraw":
        map.handler,
      "POST /api/v1/tenants/acme/me/consents/ai_signal/withdraw": ai.handler,
    });
    const posts = () =>
      calls.mock.calls.filter(([, init]) => init?.method === "POST").length;
    const user = userEvent.setup();
    render(<ConsentsPage />);
    const mapBox = await screen.findByRole("checkbox", {
      name: /Contribution map/,
    });
    const aiBox = screen.getByRole("checkbox", {
      name: /AI assistance labels/,
    });

    await user.click(mapBox);
    await user.click(aiBox);
    expect(mapBox).toHaveAttribute("aria-disabled", "true");
    await user.click(mapBox);
    expect(posts()).toBe(2);

    ai.release();
    await waitFor(() => expect(aiBox).not.toBeChecked());
    expect(mapBox).toHaveAttribute("aria-disabled", "true");
    map.release();
    await waitFor(() => expect(mapBox).not.toBeChecked());
    expect(aiBox).not.toBeChecked();
    expect(result("contribution_map")).toHaveTextContent("removed from");
    expect(result("ai_signal")).toHaveTextContent(
      "AI assistance labels are off",
    );
  });

  it("ignores an older reload that answers after a newer one", async () => {
    const granted: Record<string, boolean> = {
      contribution_map: true,
      ai_signal: true,
    };
    let loads = 0;
    let stale = () => {};
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => {
        const body = state(granted);
        // The reload after the first change answers last, with old data.
        if (++loads !== 2) return { body };
        return new Promise((resolve) => (stale = () => resolve({ body })));
      },
      "POST /api/v1/tenants/acme/me/consents/contribution_map/withdraw": () => {
        granted.contribution_map = false;
        return { body: {} };
      },
      "POST /api/v1/tenants/acme/me/consents/ai_signal/withdraw": () => {
        granted.ai_signal = false;
        return { body: {} };
      },
    });
    const user = userEvent.setup();
    render(<ConsentsPage />);
    const mapBox = await screen.findByRole("checkbox", {
      name: /Contribution map/,
    });
    const aiBox = screen.getByRole("checkbox", {
      name: /AI assistance labels/,
    });

    await user.click(mapBox);
    await waitFor(() => expect(loads).toBe(2));
    await user.click(aiBox);
    await waitFor(() => expect(aiBox).not.toBeChecked());
    await act(async () => stale());
    expect(aiBox).not.toBeChecked();
    expect(mapBox).not.toBeChecked();
  });

  it("names each withdraw button after its scope", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({
        body: state({
          ingestion: true,
          contribution_map: true,
          ai_signal: true,
          pulse: true,
        }),
      }),
    });
    render(<ConsentsPage />);
    await screen.findAllByRole("checkbox");
    expect(
      screen
        .getAllByRole("button", { name: /^Withdraw/ })
        .map((button) => button.textContent),
    ).toEqual([
      "Withdraw repository activity",
      "Withdraw contribution map",
      "Withdraw AI assistance labels",
      "Withdraw weekly pulse",
    ]);
  });

  it("announces a failed load and keeps focus through Retry", async () => {
    let loads = 0;
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () =>
        ++loads < 3
          ? { status: 500, body: { detail: "boom" } }
          : { body: state({}) },
    });
    const user = userEvent.setup();
    render(<ConsentsPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Your consents could not be loaded. Try again in a moment.",
    );

    const retry = screen.getByRole("button", { name: "Retry" });
    await user.click(retry);
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(
        "could not be loaded",
      ),
    );
    expect(retry).toHaveFocus();
    await user.click(retry);
    expect(
      await screen.findByRole("heading", { name: "My consents" }),
    ).toHaveFocus();
  });

  it.each(["fails", "hangs"] as const)(
    "shows a saved withdrawal when the reload %s",
    async (reload) => {
      const calls = brokenReload(
        { ai_signal: true, contribution_map: true },
        reload,
        {
          "POST /api/v1/tenants/acme/me/consents/ai_signal/withdraw": () => ({
            body: { granted: false, rules_error: "boom" },
          }),
          "POST /api/v1/tenants/acme/me/consents/contribution_map/withdraw":
            () => ({ body: { granted: false } }),
        },
      );
      const user = userEvent.setup();
      render(<ConsentsPage />);
      const ai = await screen.findByRole("checkbox", {
        name: /AI assistance labels/,
      });

      await user.click(ai);
      await waitFor(() => expect(ai).not.toBeChecked());
      expect(
        screen.queryByRole("button", { name: "Withdraw AI assistance labels" }),
      ).not.toBeInTheDocument();
      expect(result("ai_signal")).toHaveTextContent(
        "Findings could not be checked again",
      );
      // Another scope stays usable.
      await user.click(
        screen.getByRole("checkbox", { name: /Contribution map/ }),
      );
      await waitFor(() =>
        expect(sent(calls, "contribution_map/withdraw")).toBe(1),
      );
      expect(sent(calls, "ai_signal/withdraw")).toBe(1);
    },
  );

  it.each(["fails", "hangs"] as const)(
    "shows a saved grant when the reload %s",
    async (reload) => {
      brokenReload({}, reload, {
        "POST /api/v1/tenants/acme/me/consents": () => ({
          body: { scope: "contribution_map", granted: true },
        }),
      });
      const user = userEvent.setup();
      render(<ConsentsPage />);
      const box = await screen.findByRole("checkbox", {
        name: /Contribution map/,
      });

      await user.click(box);
      await waitFor(() => expect(box).toBeChecked());
      expect(result("contribution_map")).toHaveTextContent("Consent granted");
      expect(
        screen.getByRole("button", { name: "Withdraw contribution map" }),
      ).toBeInTheDocument();
    },
  );

  it.each([
    ["skipped_regranted", { body: { purge: "skipped_regranted" } }],
    ["an unknown result", { status: 500, body: { detail: "boom" } }],
  ])("keeps ingestion ticked after %s", async (_name, reply) => {
    brokenReload({ ingestion: true }, "hangs", {
      "POST /api/v1/tenants/acme/me/consents/ingestion/withdraw": () => reply,
    });
    const user = userEvent.setup();
    render(<ConsentsPage />);
    const box = await screen.findByRole("checkbox", {
      name: /Repository activity/,
    });

    await user.click(box);
    await user.click(
      screen.getByRole("button", { name: "Confirm withdrawal" }),
    );
    await waitFor(() => expect(result("ingestion")).not.toBeEmptyDOMElement());
    expect(box).toBeChecked();
  });

  it("retries only the list after a failed refresh", async () => {
    const answers: Array<(reply: Reply) => void> = [];
    let loads = 0;
    const calls = stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () =>
        ++loads === 1
          ? { body: state({ ai_signal: true }) }
          : new Promise<Reply>((resolve) => answers.push(resolve)),
      "POST /api/v1/tenants/acme/me/consents/ai_signal/withdraw": () => ({
        body: { rules_error: "boom" },
      }),
    });
    const answer = (reply: Reply) => act(async () => answers.shift()!(reply));
    const failure = { status: 500, body: { detail: "down" } };
    const user = userEvent.setup();
    render(<ConsentsPage />);
    const box = await screen.findByRole("checkbox", {
      name: /AI assistance labels/,
    });
    await user.click(box);
    await waitFor(() => expect(answers).toHaveLength(1));
    await answer(failure);

    expect(screen.getByRole("alert")).toHaveTextContent("may be out of date.");
    expect(result("ai_signal")).toHaveTextContent(
      "Findings could not be checked again",
    );
    expect(box).toHaveFocus();

    const retry = screen.getByRole("button", { name: "Retry" });
    await user.click(retry);
    expect(screen.getByText("Retrying…")).toBeInTheDocument();
    expect(retry).toHaveAttribute("aria-disabled", "true");
    await user.click(retry);
    expect(loads).toBe(3);
    await answer(failure);
    expect(screen.getByRole("alert")).toHaveTextContent("may be out of date.");
    expect(retry).toHaveFocus();

    await user.click(retry);
    await answer({ body: state({}) });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(box).toHaveFocus();
    expect(sent(calls, "ai_signal/withdraw")).toBe(1);
  });
});

describe("consent times", () => {
  it("shows readable times with the exact value and never Invalid Date", async () => {
    const rows = state({});
    Object.assign(rows.scopes[0], {
      granted: true,
      granted_at: "2026-12-20T15:30:11.482913+07:00",
    });
    // The server stores UTC; a value without a zone must not be read as local.
    Object.assign(rows.scopes[1], {
      withdrawn_at: "2026-12-20T08:30:11.482913",
    });
    Object.assign(rows.scopes[2], { withdrawn_at: "not a time" });
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({ body: rows }),
    });
    render(<ConsentsPage />);

    const states = await screen.findAllByTestId("consent-state");
    expect(states.map((node) => node.textContent)).toEqual([
      "Granted at Dec 20, 2026, 8:30 AM UTC",
      "Withdrawn at Dec 20, 2026, 8:30 AM UTC",
      "Withdrawn at not a time",
      "Not granted",
    ]);
    expect(states[0].querySelector("time")).toHaveAttribute(
      "datetime",
      "2026-12-20T15:30:11.482913+07:00",
    );
    expect(states[2].querySelector("time")).toBeNull();
  });
});

describe("consent rows", () => {
  async function renderRows(): Promise<HTMLElement[]> {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({ body: state({}) }),
    });
    render(<ConsentsPage />);
    return screen.findAllByRole("checkbox");
  }

  it("says under the title that changes are recorded and agreeing is optional", async () => {
    await renderRows();
    expect(
      screen.getByText(
        "Every change is recorded in the audit log. Team pages work even if you agree to nothing.",
      ),
    ).toBeVisible();
  });

  it("names each row plainly and says what withdrawing does", async () => {
    const boxes = await renderRows();
    const names = [
      "Repository activity",
      "Contribution map",
      "AI assistance labels",
      "Weekly pulse",
    ];
    const effects = [
      /membership is deactivated, and your pulse answers, login and name are removed from stored activity\. The target is 24 hours, which is not guaranteed, and some copies can remain/,
      /leaves the contribution map/,
      /off for the whole workspace/,
      /past pulse answers are deleted right away/,
    ];
    boxes.forEach((box, index) => {
      expect(box).toHaveAccessibleName(names[index]);
      expect(box).not.toBeChecked();
      expect(box.closest("li")).toHaveTextContent(effects[index]!);
    });
  });

  it("never shows the server's own text", async () => {
    await withdrawWith("ai_signal", {
      status: 500,
      body: { detail: "insufficient role" },
    });
    expect(document.body).not.toHaveTextContent("insufficient role");
  });

  it("toggles from the box and the title, not from the description", async () => {
    const posts = vi.fn(() => ({ body: { scope: "pulse", granted: true } }));
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({ body: state({}) }),
      "POST /api/v1/tenants/acme/me/consents": posts,
    });
    const user = userEvent.setup();
    render(<ConsentsPage />);
    const box = await screen.findByRole("checkbox", { name: "Weekly pulse" });
    expect(box).toHaveAccessibleDescription(/pseudonymous.*If you withdraw/);

    await user.click(screen.getByText(/optional pseudonymous weekly pulse/));
    await user.click(screen.getByText(/your past pulse answers are deleted/));
    expect(posts).not.toHaveBeenCalled();
    await user.click(screen.getByText("Weekly pulse"));
    expect(posts).toHaveBeenCalledTimes(1);
  });

  it.each(["ingestion", "pulse"])(
    "asks about deleting %s data as a warning with a red confirm button",
    async (scope) => {
      stubApi({
        "GET /api/v1/me": () => ({ body: ME_READY }),
        "GET /api/v1/tenants/acme/me/consents": () => ({
          body: state({ [scope]: true }),
        }),
      });
      const user = userEvent.setup();
      render(<ConsentsPage />);
      await user.click(
        await screen.findByRole("button", { name: /^Withdraw/ }),
      );
      expect(screen.getByRole("group", { name: /^Withdraw/ })).toHaveClass(
        "border-[var(--danger)]",
      );
      expect(
        screen.getByRole("button", { name: "Confirm withdrawal" }),
      ).toHaveClass("bg-[var(--danger)]", "text-white");
      expect(screen.getByRole("button", { name: "Cancel" })).not.toHaveClass(
        "bg-[var(--danger)]",
      );
    },
  );
});

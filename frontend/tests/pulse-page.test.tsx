import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import PulsePage from "@/app/(workspace)/pulse/page";
import type { SessionResult } from "@/shared/api/session";
import type { MePayload, PulseSubmitResponse } from "@/shared/api/types";
import { jsonBody, ME_READY, stubApi } from "./mockApi";

const mockUseMeOverride = vi.hoisted(() => ({
  fn: null as (() => SessionResult) | null,
}));

vi.mock("@/shared/api/session", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/shared/api/session")>();
  return {
    ...actual,
    useMe: () =>
      mockUseMeOverride.fn ? mockUseMeOverride.fn() : actual.useMe(),
  };
});

function deferredResponse<T>() {
  let resolve!: (value: Response) => void;
  const promise = new Promise<Response>((res) => {
    resolve = res;
  });
  return {
    promise,
    resolveJson(body: T, status = 200) {
      resolve(
        new Response(JSON.stringify(body), {
          status,
          headers: { "Content-Type": "application/json" },
        }),
      );
    },
  };
}

async function selectRating(
  user: ReturnType<typeof userEvent.setup>,
  question: string,
  value: number,
) {
  await user.click(
    screen.getByRole("radio", {
      name: new RegExp(`^${question}: ${value} —`),
    }),
  );
}

describe("pulse survey submission", () => {
  afterEach(() => {
    mockUseMeOverride.fn = null;
    if (
      typeof localStorage !== "undefined" &&
      typeof localStorage.clear === "function"
    ) {
      localStorage.clear();
    }
    if (
      typeof sessionStorage !== "undefined" &&
      typeof sessionStorage.clear === "function"
    ) {
      sessionStorage.clear();
    }
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("validates missing answers, moves focus, submits exact payload, and avoids storage or UUID echo", async () => {
    let capturedBody: unknown = null;
    const receiptId = "99999999-8888-7777-6666-555555555555";
    const fetchMock = stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "POST /api/v1/tenants/acme/pulse/responses": (init) => {
        capturedBody = jsonBody(init);
        return {
          status: 201,
          body: {
            id: receiptId,
            week_start: "2026-12-21",
            submitted: true,
          } satisfies PulseSubmitResponse,
        };
      },
    });

    const user = userEvent.setup();
    render(<PulsePage />);

    const radios = await screen.findAllByRole("radio");
    expect(radios).toHaveLength(15);
    for (const radio of radios) {
      expect(radio).not.toBeChecked();
    }

    await selectRating(user, "Overall satisfaction", 1);
    await user.click(
      screen.getByRole("button", { name: "Submit weekly pulse" }),
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      /Please select a rating from 1 to 5 for all three questions/i,
    );
    expect(
      screen.getByRole("radio", { name: /^Learning & growth: 1 —/ }),
    ).toHaveFocus();
    expect(
      fetchMock.mock.calls.some((call) => call[1]?.method === "POST"),
    ).toBe(false);

    await selectRating(user, "Learning & growth", 5);
    await selectRating(user, "Support & collaboration", 1);
    await user.click(
      screen.getByRole("button", { name: "Submit weekly pulse" }),
    );

    expect(
      await screen.findByText(
        /Your pulse response for the week of 2026-12-21 has been recorded/i,
      ),
    ).toBeInTheDocument();
    expect(capturedBody).toEqual({ satisfaction: 1, learning: 5, support: 1 });
    expect(document.body.textContent).not.toContain(receiptId);
    if (typeof localStorage !== "undefined") {
      expect(localStorage.length).toBe(0);
    }
    if (typeof sessionStorage !== "undefined") {
      expect(sessionStorage.length).toBe(0);
    }
    expect(window.location.search).toBe("");
    expect(
      screen.queryByRole("button", { name: "Submit weekly pulse" }),
    ).toBeNull();
  });

  it("prevents duplicate clicks while submitting and handles HTTP 409 clearly", async () => {
    const postDeferred = deferredResponse<PulseSubmitResponse>();
    let postCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn((input: string | URL | Request, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/api/v1/me") {
          return Promise.resolve(
            new Response(JSON.stringify(ME_READY), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (
          url.pathname === "/api/v1/tenants/acme/pulse/responses" &&
          init?.method === "POST"
        ) {
          postCalls += 1;
          return postDeferred.promise;
        }
        return Promise.resolve(new Response("{}", { status: 404 }));
      }),
    );

    const user = userEvent.setup();
    render(<PulsePage />);
    await screen.findByRole("button", { name: "Submit weekly pulse" });

    await selectRating(user, "Overall satisfaction", 5);
    await selectRating(user, "Learning & growth", 5);
    await selectRating(user, "Support & collaboration", 5);

    const submitBtn = screen.getByRole("button", {
      name: "Submit weekly pulse",
    });
    await user.click(submitBtn);
    await user.click(submitBtn);
    expect(postCalls).toBe(1);
    expect(screen.getByRole("button", { name: "Submitting…" })).toBeDisabled();

    await act(async () => {
      postDeferred.resolveJson(
        {
          detail: "already submitted for this week",
        } as unknown as PulseSubmitResponse,
        409,
      );
    });
    expect(
      await screen.findByText(
        /You have already submitted a pulse response for this week/i,
      ),
    ).toBeInTheDocument();
  });

  it("treats viewer and unknown roles as read-only", async () => {
    for (const role of ["viewer", null] as const) {
      const me: MePayload = { ...ME_READY, role };
      stubApi({ "GET /api/v1/me": () => ({ body: me }) });
      const { unmount } = render(<PulsePage />);
      expect(
        await screen.findByText(
          /Your role can review team aggregates but cannot submit/i,
        ),
      ).toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: "Submit weekly pulse" }),
      ).toBeNull();
      expect(screen.queryAllByRole("radio")).toHaveLength(0);
      unmount();
    }
  });

  it("handles 401, 403, 422, 500, and network error safely without leaking backend details", async () => {
    let mode: "network" | "422" | "403" | "401" | "500" | "201" = "network";
    vi.stubGlobal(
      "fetch",
      vi.fn((input: string | URL | Request, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/api/v1/me") {
          return Promise.resolve(
            new Response(JSON.stringify(ME_READY), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (
          url.pathname === "/api/v1/tenants/acme/pulse/responses" &&
          init?.method === "POST"
        ) {
          if (mode === "network") {
            return Promise.reject(new TypeError("Failed to fetch"));
          }
          if (mode === "422") {
            return Promise.resolve(
              new Response(
                JSON.stringify({ detail: [{ msg: "field required" }] }),
                {
                  status: 422,
                  headers: { "Content-Type": "application/json" },
                },
              ),
            );
          }
          if (mode === "403") {
            return Promise.resolve(
              new Response(
                JSON.stringify({ detail: "member record not found" }),
                {
                  status: 403,
                  headers: { "Content-Type": "application/json" },
                },
              ),
            );
          }
          if (mode === "401") {
            return Promise.resolve(
              new Response(
                JSON.stringify({ detail: "authentication required" }),
                {
                  status: 401,
                  headers: { "Content-Type": "application/json" },
                },
              ),
            );
          }
          if (mode === "500") {
            return Promise.resolve(
              new Response(
                JSON.stringify({ detail: "synthetic-submit-internal-detail" }),
                {
                  status: 500,
                  headers: { "Content-Type": "application/json" },
                },
              ),
            );
          }
          return Promise.resolve(
            new Response(
              JSON.stringify({
                id: "11111111-1111-1111-1111-111111111111",
                week_start: "2026-12-21",
                submitted: true,
              }),
              { status: 201, headers: { "Content-Type": "application/json" } },
            ),
          );
        }
        return Promise.resolve(new Response("{}", { status: 404 }));
      }),
    );

    const user = userEvent.setup();
    render(<PulsePage />);
    await screen.findByRole("button", { name: "Submit weekly pulse" });

    await selectRating(user, "Overall satisfaction", 4);
    await selectRating(user, "Learning & growth", 3);
    await selectRating(user, "Support & collaboration", 5);
    const submitBtn = screen.getByRole("button", {
      name: "Submit weekly pulse",
    });

    await user.click(submitBtn);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /Network error: the backend could not be reached/i,
    );
    expect(
      screen.getByRole("radio", { name: /^Overall satisfaction: 4 —/ }),
    ).toBeChecked();

    mode = "422";
    await user.click(submitBtn);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /Select a rating from 1 to 5 for all three questions/i,
    );

    mode = "403";
    await user.click(submitBtn);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /do not have permission/i,
    );

    mode = "401";
    await user.click(submitBtn);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /session has expired/i,
    );
    expect(
      screen.getByRole("link", { name: /Sign in with GitHub/i }),
    ).toBeInTheDocument();

    mode = "500";
    await user.click(submitBtn);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /Could not submit your pulse response right now/i,
    );
    expect(document.body.textContent).not.toContain(
      "synthetic-submit-internal-detail",
    );

    mode = "201";
    await user.click(submitBtn);
    expect(await screen.findByText(/has been recorded/i)).toBeInTheDocument();
  });

  it("resets draft and ignores delayed POST when identity or role changes within same tenant", async () => {
    const firstPost = deferredResponse<PulseSubmitResponse>();
    let currentMe: MePayload = { ...ME_READY };
    mockUseMeOverride.fn = () => ({
      state: { status: "ready", me: { ...currentMe, tenant_slug: "acme" } },
      reload: () => {},
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(() => firstPost.promise),
    );

    const user = userEvent.setup();
    const { rerender } = render(<PulsePage />);
    await selectRating(user, "Overall satisfaction", 1);
    await selectRating(user, "Learning & growth", 2);
    await selectRating(user, "Support & collaboration", 3);
    await user.click(
      screen.getByRole("button", { name: "Submit weekly pulse" }),
    );
    expect(screen.getByRole("button", { name: "Submitting…" })).toBeDisabled();

    currentMe = {
      ...ME_READY,
      github_id: 99,
      member_id: "member-2",
      login: "second-member",
      role: "member",
    };
    rerender(<PulsePage />);
    expect(screen.queryAllByRole("radio", { checked: true })).toHaveLength(0);
    expect(
      screen.getByRole("button", { name: "Submit weekly pulse" }),
    ).toBeEnabled();

    await act(async () => {
      firstPost.resolveJson(
        {
          id: "33333333-3333-3333-3333-333333333333",
          week_start: "2026-11-16",
          submitted: true,
        },
        201,
      );
    });
    expect(screen.queryByText(/has been recorded/i)).toBeNull();

    currentMe = { ...currentMe, role: "viewer" };
    rerender(<PulsePage />);
    expect(screen.queryAllByRole("radio")).toHaveLength(0);
  });

  it("rejects negative, malformed, or invalid-week receipts without false confirmation", async () => {
    for (const receipt of [
      { submitted: false, week_start: "2026-12-21" },
      { submitted: "true", week_start: "2026-12-21" },
      {},
      { submitted: true, week_start: "2026-02-31" },
      null,
    ]) {
      let postCalls = 0;
      stubApi({
        "GET /api/v1/me": () => ({ body: ME_READY }),
        "POST /api/v1/tenants/acme/pulse/responses": () => {
          postCalls += 1;
          return { status: 201, body: receipt };
        },
      });
      const user = userEvent.setup();
      const { unmount } = render(<PulsePage />);
      await screen.findByRole("button", { name: "Submit weekly pulse" });
      await selectRating(user, "Overall satisfaction", 3);
      await selectRating(user, "Learning & growth", 4);
      await selectRating(user, "Support & collaboration", 5);
      await user.click(
        screen.getByRole("button", { name: "Submit weekly pulse" }),
      );
      expect(await screen.findByRole("alert")).toHaveTextContent(
        /could not confirm that your pulse response was recorded/i,
      );
      expect(screen.queryByText(/has been recorded/i)).toBeNull();
      expect(postCalls).toBe(1);
      unmount();
    }
  });

  it("supports keyboard focus and selection across radio groups", async () => {
    stubApi({ "GET /api/v1/me": () => ({ body: ME_READY }) });
    const user = userEvent.setup();
    render(<PulsePage />);
    const firstGroup = await screen.findByRole("group", {
      name: /1\. Overall satisfaction/i,
    });
    const firstRadio = within(firstGroup).getByRole("radio", {
      name: /1 — Very low/i,
    });
    firstRadio.focus();
    await user.keyboard(" ");
    expect(firstRadio).toBeChecked();
  });
});

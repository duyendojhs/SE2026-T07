import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import PulsePage from "@/app/(workspace)/pulse/page";
import type { SessionResult } from "@/shared/api/session";
import type {
  MePayload,
  PulseAggregatePayload,
  PulseSubmitResponse,
} from "@/shared/api/types";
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

const INSUFFICIENT_GAP = {
  window_start: "2026-12-01T00:00:00+00:00",
  window_end: "2026-12-22T00:00:00+00:00",
  min_n: 5,
  merged_prs: 0,
  reviews_counted: 0,
  target_source: "baseline_6w",
  status: "insufficient_data",
  flow_score: null,
  collab_score: null,
  composite: null,
};

function consentsBody(pulseGranted = true) {
  return {
    version: 1,
    scopes: [
      {
        scope: "pulse",
        alias: "d",
        version: 1,
        granted: pulseGranted,
        granted_at: pulseGranted ? "2026-12-21T10:00:00+00:00" : null,
        withdrawn_at: null,
      },
    ],
  };
}

function makeAggregate(
  overrides: Partial<PulseAggregatePayload> = {},
): PulseAggregatePayload {
  return {
    week_start: "2026-12-21",
    respondents: 3,
    suppressed: false,
    questions: {
      satisfaction: { mean: 4.0, suppressed: false },
      learning: { mean: 3.333, suppressed: false },
      support: { mean: 4.667, suppressed: false },
    },
    ...overrides,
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

describe("pulse survey page", () => {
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

  it("starts with no preselected answers, validates missing questions, submits exact payload, clears answers, and refreshes aggregates", async () => {
    let aggregateCalls = 0;
    let capturedBody: unknown = null;
    const receiptId = "99999999-8888-7777-6666-555555555555";
    const fetchMock = stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({
        body: consentsBody(),
      }),
      "GET /api/v1/tenants/acme/pulse/perception-gap": () => ({
        body: INSUFFICIENT_GAP,
      }),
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
    const baseFetch = globalThis.fetch;
    vi.stubGlobal(
      "fetch",
      vi.fn((input: string | URL | Request, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/api/v1/tenants/acme/pulse/aggregate") {
          if (url.searchParams.has("week_start")) {
            return Promise.resolve(new Response("{}", { status: 404 }));
          }
          aggregateCalls += 1;
          const body =
            aggregateCalls === 1
              ? makeAggregate({
                  // ADR-011: the server withholds counts below the floor as null.
                  respondents: null,
                  suppressed: true,
                  questions: {
                    satisfaction: { mean: null, suppressed: true },
                    learning: { mean: null, suppressed: true },
                    support: { mean: null, suppressed: true },
                  },
                })
              : makeAggregate({ respondents: 3, suppressed: false });
          return Promise.resolve(
            new Response(JSON.stringify(body), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        return baseFetch(input, init);
      }),
    );

    const user = userEvent.setup();
    render(<PulsePage />);

    expect(
      await screen.findByText(/Results hidden for privacy/i),
    ).toBeInTheDocument();
    // Exact count of 2 must NOT be displayed.
    expect(screen.getByText(/Fewer than 3 responses/i)).toBeInTheDocument();
    expect(screen.queryByText(/\b2 respondents?\b/i)).toBeNull();

    // No preselected radio controls.
    const radios = screen.getAllByRole("radio");
    expect(radios).toHaveLength(15);
    for (const radio of radios) {
      expect(radio).not.toBeChecked();
    }

    // Submitting incomplete form shows validation error, moves focus, and never calls POST.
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

    // Complete with minimum (1) and maximum (5) values.
    await selectRating(user, "Learning & growth", 5);
    await selectRating(user, "Support & collaboration", 1);
    await user.click(
      screen.getByRole("button", { name: "Submit weekly pulse" }),
    );

    expect(
      await screen.findByText(
        /Your pulse response for the week of Dec 21 has been recorded/i,
      ),
    ).toBeInTheDocument();
    expect(capturedBody).toEqual({ satisfaction: 1, learning: 5, support: 1 });
    // Raw receipt UUID and submitted answer values are never echoed or stored.
    expect(document.body.textContent).not.toContain(receiptId);
    if (typeof localStorage !== "undefined") {
      expect(localStorage.length).toBe(0);
    }
    if (typeof sessionStorage !== "undefined") {
      expect(sessionStorage.length).toBe(0);
    }
    expect(window.location.search).toBe("");

    // Aggregate refreshes automatically to n=3.
    expect(await screen.findByText("3 respondents")).toBeInTheDocument();
    expect(screen.getByText("4.00 / 5")).toBeInTheDocument();
    expect(screen.getByText("3.33 / 5")).toBeInTheDocument();
    expect(screen.getByText(/4\.67 \/ 5/)).toBeInTheDocument();
    expect(screen.getByText("92/100")).toBeInTheDocument();
    expect(
      screen.getByText(/Small sample \(3–5 respondents\)/i),
    ).toBeInTheDocument();
    // Form locks after submission.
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
          url.pathname === "/api/v1/tenants/acme/me/consents" ||
          url.pathname === "/api/v1/tenants/beta/me/consents"
        ) {
          return Promise.resolve(
            new Response(JSON.stringify(consentsBody()), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (url.pathname === "/api/v1/tenants/acme/pulse/aggregate") {
          return Promise.resolve(
            new Response(
              JSON.stringify(
                makeAggregate({ respondents: 6, suppressed: false }),
              ),
              { status: 200, headers: { "Content-Type": "application/json" } },
            ),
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
    expect(await screen.findByText("6 respondents")).toBeInTheDocument();
    expect(screen.queryByText(/Small sample/i)).toBeNull();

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
    expect(
      screen.queryByRole("button", { name: "Submit weekly pulse" }),
    ).toBeNull();
  });

  it("handles viewer and unknown roles as read-only while still showing eligible aggregates", async () => {
    for (const role of ["viewer", null] as const) {
      const me: MePayload = { ...ME_READY, role };
      stubApi({
        "GET /api/v1/me": () => ({ body: me }),
        "GET /api/v1/tenants/acme/me/consents": () => ({
          body: consentsBody(),
        }),
        "GET /api/v1/tenants/acme/pulse/aggregate": () => ({
          body: makeAggregate({ respondents: 4, suppressed: false }),
        }),
      });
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
      expect(screen.getByText("4 respondents")).toBeInTheDocument();
      unmount();
    }
  });

  it("handles 401, 403, 422, and network error retry without losing selections", async () => {
    let mode: "network" | "422" | "403" | "401" | "201" = "network";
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
          url.pathname === "/api/v1/tenants/acme/me/consents" ||
          url.pathname === "/api/v1/tenants/beta/me/consents"
        ) {
          return Promise.resolve(
            new Response(JSON.stringify(consentsBody()), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (url.pathname === "/api/v1/tenants/acme/pulse/perception-gap") {
          return Promise.resolve(
            new Response(JSON.stringify(INSUFFICIENT_GAP), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (url.pathname === "/api/v1/tenants/acme/pulse/aggregate") {
          return Promise.resolve(
            new Response(
              JSON.stringify(
                makeAggregate({
                  respondents: 0,
                  suppressed: true,
                  questions: {
                    satisfaction: { mean: null, suppressed: true },
                    learning: { mean: null, suppressed: true },
                    support: { mean: null, suppressed: true },
                  },
                }),
              ),
              { status: 200, headers: { "Content-Type": "application/json" } },
            ),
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
    expect(
      await screen.findByText(/No responses recorded yet/i),
    ).toBeInTheDocument();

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
    // Selections retained so the user can retry.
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
    // The consent recheck after a 403 remounts the form.
    await user.click(
      screen.getByRole("button", { name: "Submit weekly pulse" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /session has expired/i,
    );
    expect(
      screen.getByRole("link", { name: /Sign in with GitHub/i }),
    ).toBeInTheDocument();

    mode = "201";
    await user.click(
      screen.getByRole("button", { name: "Submit weekly pulse" }),
    );
    expect(await screen.findByText(/has been recorded/i)).toBeInTheDocument();
  });

  it("fails closed on contradictory/malformed aggregate payloads, hides per-question null means, and retries cleanly", async () => {
    let calls = 0;
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({
        body: consentsBody(),
      }),
      "GET /api/v1/tenants/acme/pulse/aggregate": () => {
        calls += 1;
        if (calls === 1) {
          // Contradictory: respondents=2 with suppressed=false
          return {
            body: {
              ...makeAggregate({
                respondents: 2,
                suppressed: false,
                questions: {
                  satisfaction: { mean: 1.5, suppressed: false },
                  learning: { mean: 2.0, suppressed: false },
                  support: { mean: 2.5, suppressed: false },
                },
              }),
              respondent_key: "must-never-render",
            },
          };
        }
        return {
          body: makeAggregate({
            respondents: 4,
            suppressed: false,
            questions: {
              satisfaction: { mean: 4.25, suppressed: false },
              learning: { mean: null, suppressed: false },
              support: { mean: 3.0, suppressed: true },
            },
          }),
        };
      },
    });
    const user = userEvent.setup();
    render(<PulsePage />);
    expect(
      await screen.findByText(/failed privacy or format checks/i),
    ).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("1.50");
    expect(document.body.textContent).not.toContain("must-never-render");

    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("4 respondents")).toBeInTheDocument();
    expect(screen.getByText("4.25 / 5")).toBeInTheDocument();
    expect(screen.getAllByText(/hidden for privacy/i)).toHaveLength(2);
    expect(screen.queryByText("0.00 / 5")).toBeNull();
  });

  it("hides team averages without claiming fewer than 3 when server suppresses n>=3", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({
        body: consentsBody(),
      }),
      "GET /api/v1/tenants/acme/pulse/aggregate": () => ({
        body: makeAggregate({
          respondents: 4,
          suppressed: true,
          questions: {
            satisfaction: { mean: null, suppressed: true },
            learning: { mean: null, suppressed: true },
            support: { mean: null, suppressed: true },
          },
        }),
      }),
    });
    render(<PulsePage />);
    expect(
      await screen.findByText(
        "Team averages for this week are hidden for privacy.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Fewer than 3/i)).toBeNull();
  });

  it("resets transient answers, confirmation state, and ignores delayed stale responses on in-place tenant switch", async () => {
    const acmePostDeferred = deferredResponse<PulseSubmitResponse>();
    const acmeAggDeferred = deferredResponse<PulseAggregatePayload>();
    let activeSlug = "acme";
    mockUseMeOverride.fn = () => ({
      state: {
        status: "ready",
        me: { ...ME_READY, tenant_slug: activeSlug },
      },
      reload: () => {},
    });

    vi.stubGlobal(
      "fetch",
      vi.fn((input: string | URL | Request, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (
          url.pathname === "/api/v1/tenants/acme/me/consents" ||
          url.pathname === "/api/v1/tenants/beta/me/consents"
        ) {
          return Promise.resolve(
            new Response(JSON.stringify(consentsBody()), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (url.pathname === "/api/v1/tenants/acme/pulse/aggregate") {
          return acmeAggDeferred.promise;
        }
        if (
          url.pathname === "/api/v1/tenants/acme/pulse/responses" &&
          init?.method === "POST"
        ) {
          return acmePostDeferred.promise;
        }
        if (url.pathname === "/api/v1/tenants/beta/pulse/aggregate") {
          return Promise.resolve(
            new Response(
              JSON.stringify(
                makeAggregate({
                  week_start: "2026-12-14",
                  respondents: 5,
                  suppressed: false,
                  questions: {
                    satisfaction: { mean: 3.0, suppressed: false },
                    learning: { mean: 3.0, suppressed: false },
                    support: { mean: 3.0, suppressed: false },
                  },
                }),
              ),
              { status: 200, headers: { "Content-Type": "application/json" } },
            ),
          );
        }
        return Promise.resolve(new Response("{}", { status: 404 }));
      }),
    );

    const user = userEvent.setup();
    const { rerender } = render(<PulsePage />);
    await screen.findAllByRole("radio");

    await selectRating(user, "Overall satisfaction", 2);
    await selectRating(user, "Learning & growth", 2);
    await selectRating(user, "Support & collaboration", 2);
    await user.click(
      screen.getByRole("button", { name: "Submit weekly pulse" }),
    );
    expect(screen.getByRole("button", { name: "Submitting…" })).toBeDisabled();

    // Switch tenant in place before acme POST and GET finish.
    activeSlug = "beta";
    rerender(<PulsePage />);

    expect(await screen.findByText("5 respondents")).toBeInTheDocument();
    expect(screen.getByText(/Week of Dec 14/i)).toBeInTheDocument();
    // Answers cleared and submit button unlocked for beta.
    for (const radio of screen.getAllByRole("radio")) {
      expect(radio).not.toBeChecked();
    }
    expect(
      screen.getByRole("button", { name: "Submit weekly pulse" }),
    ).toBeEnabled();

    // Delayed acme GET and POST resolve after switch -> must NOT leak into beta.
    await act(async () => {
      acmeAggDeferred.resolveJson(
        makeAggregate({
          week_start: "2026-11-30",
          respondents: 9,
          suppressed: false,
        }),
      );
      acmePostDeferred.resolveJson(
        {
          id: "22222222-2222-2222-2222-222222222222",
          week_start: "2026-11-30",
          submitted: true,
        },
        201,
      );
    });
    await waitFor(() => {
      expect(screen.getByText("5 respondents")).toBeInTheDocument();
    });
    expect(screen.queryByText("9 respondents")).toBeNull();
    expect(screen.queryByText(/2026-11-30/i)).toBeNull();
    expect(screen.queryByText(/has been recorded/i)).toBeNull();
  });

  it("supports keyboard focus and selection across radio groups", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({
        body: consentsBody(),
      }),
      "GET /api/v1/tenants/acme/pulse/aggregate": () => ({
        body: makeAggregate({
          respondents: 1,
          suppressed: true,
          questions: {
            satisfaction: { mean: null, suppressed: true },
            learning: { mean: null, suppressed: true },
            support: { mean: null, suppressed: true },
          },
        }),
      }),
    });
    const user = userEvent.setup();
    render(<PulsePage />);
    await screen.findByText(/Results hidden for privacy/i);
    // Exact count of 1 must NOT be exposed.
    expect(screen.queryByText(/\b1 respondent\b/i)).toBeNull();

    const firstGroup = screen.getByRole("group", {
      name: /^Overall satisfaction$/i,
    });
    const secondGroup = screen.getByRole("group", {
      name: /^Learning & growth$/i,
    });
    const thirdGroup = screen.getByRole("group", {
      name: /^Support & collaboration$/i,
    });
    const firstRadio = within(firstGroup).getByRole("radio", {
      name: /1 — Very low/i,
    });
    firstRadio.focus();
    await user.keyboard(" ");
    expect(firstRadio).toBeChecked();

    const secondRadio = within(secondGroup).getByRole("radio", {
      name: /3 — Neutral/i,
    });
    secondRadio.focus();
    await user.keyboard(" ");
    expect(secondRadio).toBeChecked();

    const thirdRadio = within(thirdGroup).getByRole("radio", {
      name: /5 — Very high/i,
    });
    thirdRadio.focus();
    await user.keyboard(" ");
    expect(thirdRadio).toBeChecked();

    const submitBtn = screen.getByRole("button", {
      name: "Submit weekly pulse",
    });
    submitBtn.focus();
    expect(submitBtn).toHaveFocus();
  });

  it("resets draft, confirmation, errors, pending state, and ignores delayed responses when identity changes within the same tenant", async () => {
    const firstUserPost = deferredResponse<PulseSubmitResponse>();
    const firstUserAgg = deferredResponse<PulseAggregatePayload>();
    let currentMe: MePayload = { ...ME_READY };
    mockUseMeOverride.fn = () => ({
      state: {
        status: "ready",
        me: { ...currentMe, tenant_slug: "acme" },
      },
      reload: () => {},
    });

    vi.stubGlobal(
      "fetch",
      vi.fn((input: string | URL | Request, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (
          url.pathname === "/api/v1/tenants/acme/me/consents" ||
          url.pathname === "/api/v1/tenants/beta/me/consents"
        ) {
          return Promise.resolve(
            new Response(JSON.stringify(consentsBody()), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (url.pathname === "/api/v1/tenants/acme/pulse/aggregate") {
          return currentMe.member_id === "member-1"
            ? firstUserAgg.promise
            : Promise.resolve(
                new Response(
                  JSON.stringify(
                    makeAggregate({
                      week_start: "2026-12-21",
                      respondents: 4,
                      suppressed: false,
                    }),
                  ),
                  {
                    status: 200,
                    headers: { "Content-Type": "application/json" },
                  },
                ),
              );
        }
        if (
          url.pathname === "/api/v1/tenants/acme/pulse/responses" &&
          init?.method === "POST"
        ) {
          return firstUserPost.promise;
        }
        return Promise.resolve(new Response("{}", { status: 404 }));
      }),
    );

    const user = userEvent.setup();
    const { rerender } = render(<PulsePage />);
    await screen.findAllByRole("radio");

    // First user fills answers and starts a pending POST in tenant "acme".
    await selectRating(user, "Overall satisfaction", 1);
    await selectRating(user, "Learning & growth", 2);
    await selectRating(user, "Support & collaboration", 3);
    await user.click(
      screen.getByRole("button", { name: "Submit weekly pulse" }),
    );
    expect(screen.getByRole("button", { name: "Submitting…" })).toBeDisabled();

    // Switch authenticated identity inside the SAME tenant "acme".
    currentMe = {
      ...ME_READY,
      github_id: 99,
      member_id: "member-2",
      login: "second-member",
      role: "member",
    };
    rerender(<PulsePage />);

    // Previous answers and pending state are gone immediately.
    expect(await screen.findByText("4 respondents")).toBeInTheDocument();
    expect(screen.queryAllByRole("radio", { checked: true })).toHaveLength(0);
    expect(
      screen.getByRole("button", { name: "Submit weekly pulse" }),
    ).toBeEnabled();
    expect(document.body.textContent).not.toContain("member-2");
    expect(document.body.textContent).not.toContain("second-member");

    // Delayed responses from first user must NOT leak into second user's view.
    await act(async () => {
      firstUserAgg.resolveJson(
        makeAggregate({
          week_start: "2026-11-16",
          respondents: 8,
          suppressed: false,
        }),
      );
      firstUserPost.resolveJson(
        {
          id: "33333333-3333-3333-3333-333333333333",
          week_start: "2026-11-16",
          submitted: true,
        },
        201,
      );
    });
    await waitFor(() => {
      expect(screen.getByText("4 respondents")).toBeInTheDocument();
    });
    expect(screen.queryByText("8 respondents")).toBeNull();
    expect(screen.queryByText(/2026-11-16/i)).toBeNull();
    expect(screen.queryByText(/has been recorded/i)).toBeNull();

    // Switching to viewer within the same tenant clears draft and enforces read-only.
    await selectRating(user, "Overall satisfaction", 4);
    currentMe = { ...currentMe, role: "viewer" };
    rerender(<PulsePage />);
    expect(
      screen.getByText(
        /Your role can review team aggregates but cannot submit/i,
      ),
    ).toBeInTheDocument();
    expect(screen.queryAllByRole("radio")).toHaveLength(0);
    expect(
      screen.queryByRole("button", { name: "Submit weekly pulse" }),
    ).toBeNull();
  });

  it("does not confirm submission on negative, malformed, or invalid-week receipts and never auto-resubmits", async () => {
    const badReceipts: unknown[] = [
      { submitted: false, week_start: "2026-12-21" },
      { submitted: "true", week_start: "2026-12-21" },
      {},
      { submitted: true, week_start: "2026-02-31" },
      null,
    ];
    for (const receipt of badReceipts) {
      let postCalls = 0;
      stubApi({
        "GET /api/v1/me": () => ({ body: ME_READY }),
        "GET /api/v1/tenants/acme/me/consents": () => ({
          body: consentsBody(),
        }),
        "GET /api/v1/tenants/acme/pulse/aggregate": () => ({
          body: makeAggregate({ respondents: 4, suppressed: false }),
        }),
        "GET /api/v1/tenants/acme/pulse/perception-gap": () => ({
          body: INSUFFICIENT_GAP,
        }),
        "POST /api/v1/tenants/acme/pulse/responses": () => {
          postCalls += 1;
          return { status: 201, body: receipt };
        },
      });
      const user = userEvent.setup();
      const { unmount } = render(<PulsePage />);
      await screen.findByText("4 respondents");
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
      expect(
        screen.getByRole("button", { name: "Submit weekly pulse" }),
      ).toBeEnabled();
      unmount();
    }
  });

  it("shows safe contextual error messages without echoing arbitrary backend error details", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({
        body: consentsBody(),
      }),
      "GET /api/v1/tenants/acme/pulse/aggregate": () => ({
        status: 500,
        body: { detail: "synthetic-aggregate-internal-detail" },
      }),
      "POST /api/v1/tenants/acme/pulse/responses": () => ({
        status: 500,
        body: { detail: "synthetic-submit-internal-detail" },
      }),
    });
    const user = userEvent.setup();
    render(<PulsePage />);
    expect(
      await screen.findByText(/Could not load team pulse results right now/i),
    ).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(
      "synthetic-aggregate-internal-detail",
    );
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();

    await selectRating(user, "Overall satisfaction", 3);
    await selectRating(user, "Learning & growth", 3);
    await selectRating(user, "Support & collaboration", 3);
    await user.click(
      screen.getByRole("button", { name: "Submit weekly pulse" }),
    );
    expect(
      await screen.findByText(
        /Could not submit your pulse response right now/i,
      ),
    ).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(
      "synthetic-submit-internal-detail",
    );
    expect(
      screen.getByRole("radio", { name: /^Overall satisfaction: 3 —/ }),
    ).toBeChecked();
  });

  it("gates the survey on separate pulse consent while keeping aggregates visible", async () => {
    let postCalls = 0;
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({
        body: consentsBody(false),
      }),
      "GET /api/v1/tenants/acme/pulse/aggregate": () => ({
        body: makeAggregate({ respondents: 4, suppressed: false }),
      }),
      "POST /api/v1/tenants/acme/pulse/responses": () => {
        postCalls += 1;
        return { status: 403, body: { detail: "pulse consent required" } };
      },
    });
    const user = userEvent.setup();
    render(<PulsePage />);

    expect(
      await screen.findByText(/Pulse consent required/i),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /Open consent settings/i }),
    ).toHaveAttribute("href", "/settings/consents");
    expect(screen.queryAllByRole("radio")).toHaveLength(0);
    expect(
      screen.queryByRole("button", { name: "Submit weekly pulse" }),
    ).toBeNull();
    expect(screen.getByText("4 respondents")).toBeInTheDocument();
    expect(postCalls).toBe(0);
    void user;
  });

  it("fails closed when pulse consent cannot be verified and retries", async () => {
    let calls = 0;
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => {
        calls += 1;
        if (calls === 1) {
          return { status: 500, body: { detail: "consent backend down" } };
        }
        return { body: consentsBody(true) };
      },
      "GET /api/v1/tenants/acme/pulse/aggregate": () => ({
        body: makeAggregate({ respondents: 4, suppressed: false }),
      }),
    });
    const user = userEvent.setup();
    render(<PulsePage />);

    expect(
      await screen.findByText(/Could not check your pulse consent right now/i),
    ).toBeInTheDocument();
    expect(screen.queryAllByRole("radio")).toHaveLength(0);
    expect(document.body.textContent).not.toContain("consent backend down");

    await user.click(
      screen.getByRole("button", { name: "Retry consent check" }),
    );
    expect(
      await screen.findByRole("button", { name: "Submit weekly pulse" }),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("radio")).toHaveLength(15);
  });

  it.each([
    ["perception-gap", "Retry activity", "Refresh results"],
    ["consents", "Retry consent check", "Submit weekly pulse"],
  ])(
    "keeps keyboard focus through retries of %s",
    async (failing, name, loaded) => {
      let fail = true;
      const answer = (body: unknown) => () =>
        fail ? { status: 500, body: {} } : { body };
      stubApi({
        "GET /api/v1/me": () => ({ body: ME_READY }),
        "GET /api/v1/tenants/acme/me/consents":
          failing === "consents"
            ? answer(consentsBody())
            : () => ({ body: consentsBody() }),
        "GET /api/v1/tenants/acme/pulse/perception-gap":
          failing === "perception-gap"
            ? answer(INSUFFICIENT_GAP)
            : () => ({ body: INSUFFICIENT_GAP }),
        "GET /api/v1/tenants/acme/pulse/aggregate": () => ({
          body: makeAggregate({ respondents: 4 }),
        }),
      });
      const user = userEvent.setup();
      render(<PulsePage />);
      const retry = () => screen.findByRole("button", { name });
      (await retry()).focus();
      await user.keyboard("{Enter}");
      await waitFor(async () => expect(await retry()).toHaveFocus());

      fail = false;
      await user.keyboard("{Enter}");
      await screen.findByRole("button", { name: loaded });
      await waitFor(() => {
        expect(screen.queryByRole("button", { name })).toBeNull();
        expect(document.activeElement?.tagName).toMatch(/^H[23]$/);
      });
    },
  );

  it("reloads the team activity on Refresh results", async () => {
    let activity = 0;
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({ body: consentsBody() }),
      "GET /api/v1/tenants/acme/pulse/perception-gap": () => {
        activity += 1;
        return { body: { ...INSUFFICIENT_GAP, reviews_counted: activity + 1 } };
      },
      "GET /api/v1/tenants/acme/pulse/aggregate": () => ({
        body: makeAggregate({ respondents: 4 }),
      }),
    });
    const user = userEvent.setup();
    render(<PulsePage />);
    await screen.findByText(/merged PRs · 2 reviews ·/);
    await user.click(
      await screen.findByRole("button", { name: "Refresh results" }),
    );
    expect(
      await screen.findByText(/merged PRs · 3 reviews ·/),
    ).toBeInTheDocument();
  });

  it("counts one merged pull request and one review in the singular", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({ body: consentsBody() }),
      "GET /api/v1/tenants/acme/pulse/perception-gap": () => ({
        body: { ...INSUFFICIENT_GAP, merged_prs: 1, reviews_counted: 1 },
      }),
      "GET /api/v1/tenants/acme/pulse/aggregate": () => ({
        body: makeAggregate({ respondents: 4 }),
      }),
    });
    render(<PulsePage />);
    await screen.findByText(/Week of Dec 21/);
    await screen.findByText(/1 merged PR · 1 review ·/);
    expect(document.body).not.toHaveTextContent(/\b1 (merged PRs|reviews)\b/);
    expect(document.body).not.toHaveTextContent("assigned by server");
  });

  it("renders question-based team comparisons without Flow/Collaboration/Composite labels", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({
        body: consentsBody(),
      }),
      "GET /api/v1/tenants/acme/pulse/aggregate": () => ({
        body: makeAggregate({
          respondents: 4,
          suppressed: false,
          questions: {
            satisfaction: { mean: 4.0, suppressed: false },
            learning: { mean: 3.75, suppressed: false },
            support: { mean: 4.25, suppressed: false },
          },
        }),
      }),
      "GET /api/v1/tenants/acme/pulse/perception-gap": () => ({
        body: {
          window_start: "2026-12-01T00:00:00+00:00",
          window_end: "2026-12-22T00:00:00+00:00",
          min_n: 5,
          merged_prs: 8,
          reviews_counted: 12,
          target_source: "agreement",
          status: "measured",
          flow_score: 0.72,
          collab_score: 0.64,
          composite: 0.68,
          median_cycle_hours: 14.2,
          target_cycle_hours: 18.0,
        },
      }),
    });
    render(<PulsePage />);

    const card = (
      await screen.findByRole("heading", {
        name: "Does how the team feels match what the data shows?",
      })
    ).closest("section")!;
    expect(
      await within(card).findByRole("heading", {
        name: /1\. Does the team feel supported as evenly as reviews are shared\?/i,
      }),
    ).toBeVisible();
    expect(
      within(card).getByRole("heading", {
        name: /2\. Does team satisfaction match the recent merge pace\?/i,
      }),
    ).toBeVisible();
    expect(
      within(card).getByRole("heading", {
        name: /3\. How much is the team learning and growing\?/i,
      }),
    ).toBeVisible();
    expect(within(card).getByText("81/100")).toBeVisible();
    expect(within(card).getByText("64/100")).toBeVisible();
    // The two figures are shown, never subtracted or set on one scale.
    expect(card).not.toHaveTextContent(/Gap|Difference|Close match|\bpts\b/);
    expect(card).not.toHaveTextContent(/subtract|comparable/i);
    expect(card).toHaveTextContent(
      "These are not compared: even a perfectly even split cannot reach 100 on review spread (two reviewers give 50, four give 75), while the support rating can.",
    );
    expect(card.querySelectorAll("[data-bar]")).toHaveLength(2);
    expect(card).toHaveTextContent("a rating of 1 counts as 0");
    expect(within(card).getByText("14.2 h")).toBeVisible();
    expect(within(card).getByText("18.0 h")).toBeVisible();
    expect(
      within(card).getByText("Compared with team agreement"),
    ).toBeVisible();
    expect(document.body.textContent).not.toMatch(
      /Flow score|Collaboration score|Composite|baseline_6w|respondent_key/i,
    );
  });

  it("presents baseline_6w neutrally without calling it a target or goal", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({
        body: consentsBody(),
      }),
      "GET /api/v1/tenants/acme/pulse/aggregate": () => ({
        body: makeAggregate({ respondents: 4, suppressed: false }),
      }),
      "GET /api/v1/tenants/acme/pulse/perception-gap": () => ({
        body: {
          window_start: "2026-12-01T00:00:00+00:00",
          window_end: "2026-12-22T00:00:00+00:00",
          min_n: 5,
          merged_prs: 8,
          reviews_counted: 12,
          target_source: "baseline_6w",
          status: "measured",
          flow_score: 0.25,
          collab_score: 0.7,
          composite: 0.48,
          median_cycle_hours: 14.2,
          target_cycle_hours: 15.1,
        },
      }),
    });
    render(<PulsePage />);

    const card = (
      await screen.findByRole("heading", {
        name: "Does how the team feels match what the data shows?",
      })
    ).closest("section")!;
    expect(await within(card).findByText("6-week baseline")).toBeVisible();
    expect(
      within(card).getByText(/About 6% faster than the 6-week baseline/i),
    ).toBeVisible();
    expect(
      within(card).getByText(/neutral reference, not a goal/i),
    ).toBeVisible();
    expect(
      within(card).getByRole("link", {
        name: /Set a team agreement in Coaching/i,
      }),
    ).toHaveAttribute("href", "/coaching");
    expect(card.textContent).not.toMatch(/\btarget\b/i);
  });

  it("shows honest insufficient_data notice for activity signals when below min_n", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({
        body: consentsBody(),
      }),
      "GET /api/v1/tenants/acme/pulse/aggregate": () => ({
        body: makeAggregate({ respondents: 4, suppressed: false }),
      }),
      "GET /api/v1/tenants/acme/pulse/perception-gap": () => ({
        body: {
          window_start: "2026-12-01T00:00:00+00:00",
          window_end: "2026-12-22T00:00:00+00:00",
          min_n: 5,
          merged_prs: 2,
          reviews_counted: 3,
          target_source: "baseline_6w",
          status: "insufficient_data",
          flow_score: null,
          collab_score: null,
          composite: null,
        },
      }),
    });
    render(<PulsePage />);

    const card = (
      await screen.findByRole("heading", {
        name: "Does how the team feels match what the data shows?",
      })
    ).closest("section")!;
    expect(await within(card).findByText(/Insufficient data/i)).toBeVisible();
    expect(
      within(card).getByText(
        /2 merged PRs · 3 reviews · reference: 6-week baseline/i,
      ),
    ).toBeVisible();
  });

  it("renders multi-week trend with gaps for suppressed weeks and never leaks counts below 3", async () => {
    const history: Record<string, PulseAggregatePayload> = {
      "2026-12-21": makeAggregate({
        week_start: "2026-12-21",
        respondents: 4,
        suppressed: false,
        questions: {
          satisfaction: { mean: 4.0, suppressed: false },
          learning: { mean: 3.5, suppressed: false },
          support: { mean: 4.2, suppressed: false },
        },
      }),
      "2026-12-14": makeAggregate({
        week_start: "2026-12-14",
        respondents: 2,
        suppressed: true,
        questions: {
          satisfaction: { mean: null, suppressed: true },
          learning: { mean: null, suppressed: true },
          support: { mean: null, suppressed: true },
        },
      }),
      "2026-12-07": makeAggregate({
        week_start: "2026-12-07",
        respondents: 5,
        suppressed: false,
        questions: {
          satisfaction: { mean: 3.4, suppressed: false },
          learning: { mean: 3.8, suppressed: false },
          support: { mean: 3.6, suppressed: false },
        },
      }),
      "2026-11-30": makeAggregate({
        week_start: "2026-11-30",
        respondents: 0,
        suppressed: true,
        questions: {
          satisfaction: { mean: null, suppressed: true },
          learning: { mean: null, suppressed: true },
          support: { mean: null, suppressed: true },
        },
      }),
      "2026-11-23": makeAggregate({
        week_start: "2026-11-23",
        respondents: 4,
        suppressed: false,
        questions: {
          satisfaction: { mean: 3.2, suppressed: false },
          learning: { mean: 3.1, suppressed: false },
          support: { mean: 3.3, suppressed: false },
        },
      }),
      "2026-11-16": makeAggregate({
        week_start: "2026-11-16",
        respondents: 1,
        suppressed: true,
        questions: {
          satisfaction: { mean: null, suppressed: true },
          learning: { mean: null, suppressed: true },
          support: { mean: null, suppressed: true },
        },
      }),
    };

    vi.stubGlobal(
      "fetch",
      vi.fn((input: string | URL | Request) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/api/v1/me") {
          return Promise.resolve(
            new Response(JSON.stringify(ME_READY), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (url.pathname === "/api/v1/tenants/acme/me/consents") {
          return Promise.resolve(
            new Response(JSON.stringify(consentsBody()), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (url.pathname === "/api/v1/tenants/acme/pulse/perception-gap") {
          return Promise.resolve(
            new Response(JSON.stringify(INSUFFICIENT_GAP), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (url.pathname === "/api/v1/tenants/acme/pulse/aggregate") {
          const week = url.searchParams.get("week_start") ?? "2026-12-21";
          const payload = history[week];
          return Promise.resolve(
            payload
              ? new Response(JSON.stringify(payload), {
                  status: 200,
                  headers: { "Content-Type": "application/json" },
                })
              : new Response("{}", { status: 404 }),
          );
        }
        return Promise.resolve(new Response("{}", { status: 404 }));
      }),
    );

    render(<PulsePage />);
    const trend = (
      await screen.findByRole("heading", { name: "Weekly pulse trend" })
    ).closest("section")!;
    expect(
      await within(trend).findByRole("figure", { name: "Weekly pulse trend" }),
    ).toBeInTheDocument();
    // 3 non-ready weeks rendered as shaded gaps (Nov 16, Nov 30, Dec 14).
    expect(within(trend).getAllByTestId("trend-gap")).toHaveLength(3);
    // Dec 7 + Dec 21 are separated from Nov 23 by gaps, so no line bridges gaps.
    expect(
      within(trend).queryAllByTestId("pulse-trend-line-satisfaction"),
    ).toHaveLength(0);
    // Exact counts 1 and 2 must never appear in the trend table or aria labels.
    expect(trend.textContent).toContain(
      "Hidden for privacy (fewer than 3 responses)",
    );
    expect(trend.textContent).toContain("No responses yet");
    expect(trend.textContent).not.toMatch(/\b[12] respondents?\b/i);
    const marks = within(trend).getByRole("group", {
      name: "Weekly pulse trend, by week",
    });
    expect(marks.innerHTML).not.toMatch(/\b[12] respondents?\b/i);

    // The axis is the survey's scale, and the legend draws what the chart draws.
    expect(
      [...within(trend).getByTestId("week-axis").children].map(
        (tick) => tick.textContent,
      ),
    ).toEqual(["5", "3", "1"]);
    const legend = within(trend).getByRole("list", { name: "Lines" });
    expect(
      legend.querySelector('line[stroke-dasharray="5 3"]'),
    ).toBeInTheDocument();
    expect(legend.querySelectorAll("line")).toHaveLength(3);
  });

  /** Serves the trend per week; a week without a payload answers 500. */
  function stubWeeks(
    weeks: () => Record<string, Partial<PulseAggregatePayload>>,
  ) {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: string | URL | Request) => {
        const url = new URL(String(input), "http://localhost");
        const week = url.searchParams.get("week_start") ?? "2026-12-21";
        const payload = weeks()[week];
        const bodies: Record<string, unknown> = {
          "/api/v1/me": ME_READY,
          "/api/v1/tenants/acme/me/consents": consentsBody(),
          "/api/v1/tenants/acme/pulse/perception-gap": INSUFFICIENT_GAP,
          "/api/v1/tenants/acme/pulse/aggregate": payload
            ? makeAggregate({ week_start: week, ...payload })
            : undefined,
        };
        const body = bodies[url.pathname];
        return Promise.resolve(
          new Response(JSON.stringify(body ?? {}), {
            status: body ? 200 : 500,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }),
    );
  }

  const HIDDEN_WEEK = {
    respondents: null,
    suppressed: true,
    questions: {
      satisfaction: { mean: null, suppressed: true },
      learning: { mean: null, suppressed: true },
      support: { mean: null, suppressed: true },
    },
  };
  const EMPTY_WEEK = { ...HIDDEN_WEEK, respondents: 0 };
  const EARLIER_WEEKS = [
    "2026-11-16",
    "2026-11-23",
    "2026-11-30",
    "2026-12-07",
    "2026-12-14",
  ];

  async function findTrend() {
    render(<PulsePage />);
    return (
      await screen.findByRole("heading", { name: "Weekly pulse trend" })
    ).closest("section")!;
  }

  it("says earlier weeks failed to load and retries them", async () => {
    let failing = true;
    stubWeeks(() => ({
      "2026-12-21": {},
      ...(failing
        ? {}
        : Object.fromEntries(EARLIER_WEEKS.map((week) => [week, {}]))),
    }));
    const user = userEvent.setup();
    const trend = await findTrend();
    expect(
      await within(trend).findByText("Earlier weeks could not be loaded"),
    ).toBeVisible();
    expect(trend).not.toHaveTextContent("Requires at least 2 weeks");
    expect(trend).not.toHaveTextContent("hidden for privacy");

    failing = false;
    await user.click(
      within(trend).getByRole("button", { name: "Retry earlier weeks" }),
    );
    expect(
      await within(trend).findByRole("figure", { name: "Weekly pulse trend" }),
    ).toBeInTheDocument();
    expect(trend).not.toHaveTextContent("could not be loaded");
    await waitFor(() =>
      expect(
        within(trend).getByRole("heading", { name: "Weekly pulse trend" }),
      ).toHaveFocus(),
    );
  });

  it("returns focus to the retry button when earlier weeks fail again", async () => {
    stubWeeks(() => ({ "2026-12-21": {} }));
    const user = userEvent.setup();
    const trend = await findTrend();
    const retry = () =>
      within(trend).findByRole("button", { name: "Retry earlier weeks" });
    await user.click(await retry());
    await waitFor(async () => expect(await retry()).toHaveFocus());
  });

  it("reports failed and hidden weeks together without counting the hidden ones", async () => {
    stubWeeks(() => ({
      "2026-12-21": {},
      "2026-12-14": HIDDEN_WEEK,
      "2026-12-07": EMPTY_WEEK,
    }));
    const trend = await findTrend();
    expect(
      await within(trend).findByText("Earlier weeks could not be loaded"),
    ).toBeVisible();
    expect(trend).toHaveTextContent(
      "Weeks hidden for privacy are not shown in the trend.",
    );
    expect(trend).not.toHaveTextContent("Currently 1 week");
    expect(trend).not.toHaveTextContent(/\b[12] respondents?\b/);
  });

  it("keeps the two-week message when earlier weeks are only empty or hidden", async () => {
    stubWeeks(() => ({
      "2026-12-21": {},
      "2026-11-16": EMPTY_WEEK,
      "2026-11-23": EMPTY_WEEK,
      "2026-11-30": EMPTY_WEEK,
      "2026-12-07": EMPTY_WEEK,
      "2026-12-14": HIDDEN_WEEK,
    }));
    const trend = await findTrend();
    expect(
      await within(trend).findByText(
        "Requires at least 2 weeks of team results",
      ),
    ).toBeVisible();
    expect(trend).not.toHaveTextContent("could not be loaded");
    expect(
      within(trend).queryByRole("button", { name: "Retry earlier weeks" }),
    ).toBeNull();
  });

  const NO_CURRENT_WEEK: [
    string,
    Record<string, Partial<PulseAggregatePayload>>,
  ][] = [
    ["fails to load", {}],
    [
      "is invalid",
      // Unsuppressed below the reporting minimum contradicts itself.
      { "2026-12-21": { respondents: 1, suppressed: false } },
    ],
  ];

  it.each(NO_CURRENT_WEEK)(
    "says the trend could not be loaded when the current week %s",
    async (_, weeks) => {
      stubWeeks(() => weeks);
      const trend = await findTrend();
      expect(
        await within(trend).findByText("The trend could not be loaded"),
      ).toBeVisible();
      expect(trend).not.toHaveTextContent("Requires at least 2 weeks");
      expect(trend).not.toHaveTextContent(/earlier weeks|privacy|format/i);
      expect(within(trend).queryByRole("alert")).toBeNull();
      expect(within(trend).queryByRole("button")).toBeNull();
    },
  );

  it("moves focus to the trend heading when a retry then loses the current week", async () => {
    let served: Record<string, Partial<PulseAggregatePayload>> = {
      "2026-12-21": {},
    };
    stubWeeks(() => served);
    const user = userEvent.setup();
    const trend = await findTrend();
    const retry = await within(trend).findByRole("button", {
      name: "Retry earlier weeks",
    });
    served = {};
    await user.click(retry);
    expect(
      await within(trend).findByText("The trend could not be loaded"),
    ).toBeVisible();
    await waitFor(() =>
      expect(
        within(trend).getByRole("heading", { name: "Weekly pulse trend" }),
      ).toHaveFocus(),
    );
  });

  it("draws the loaded weeks and still says when others failed", async () => {
    stubWeeks(() => ({ "2026-12-21": {}, "2026-12-14": {} }));
    const trend = await findTrend();
    expect(
      await within(trend).findByRole("figure", { name: "Weekly pulse trend" }),
    ).toBeInTheDocument();
    expect(trend).toHaveTextContent("Some earlier weeks could not be loaded.");
    expect(
      within(trend).getByRole("button", { name: "Retry earlier weeks" }),
    ).toBeVisible();
  });

  it("uses accurate pseudonymous wording on submit and never duplicates mismatched weeks", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({
        body: consentsBody(),
      }),
      "GET /api/v1/tenants/acme/pulse/perception-gap": () => ({
        body: INSUFFICIENT_GAP,
      }),
      "GET /api/v1/tenants/acme/pulse/aggregate": () => ({
        body: makeAggregate({ week_start: "2026-12-21", respondents: 4 }),
      }),
      "POST /api/v1/tenants/acme/pulse/responses": () => ({
        status: 201,
        body: { id: "r1", week_start: "2026-12-21", submitted: true },
      }),
    });
    const user = userEvent.setup();
    render(<PulsePage />);
    // stubApi ignores week_start, returning 2026-12-21 every time; trend must not duplicate it.
    expect(
      await screen.findByText("Earlier weeks could not be loaded"),
    ).toBeVisible();
    await submitRatings(user);
    expect(await screen.findByText(/has been recorded/i)).toBeVisible();
    expect(document.body.textContent).not.toMatch(
      /never linked back to your login/i,
    );
  });

  function stubSubmit(
    status: number,
    aggregate: () => { status?: number; body: unknown } = () => ({
      body: makeAggregate(),
    }),
  ) {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/me/consents": () => ({ body: consentsBody() }),
      "GET /api/v1/tenants/acme/pulse/perception-gap": () => ({
        body: INSUFFICIENT_GAP,
      }),
      "GET /api/v1/tenants/acme/pulse/aggregate": aggregate,
      "POST /api/v1/tenants/acme/pulse/responses": () => ({
        status,
        body:
          status === 201
            ? { id: "r1", week_start: "2026-12-21", submitted: true }
            : { detail: "synthetic-internal-detail" },
      }),
    });
  }

  async function submitRatings(user: ReturnType<typeof userEvent.setup>) {
    await screen.findByRole("button", { name: "Submit weekly pulse" });
    await selectRating(user, "Overall satisfaction", 4);
    await selectRating(user, "Learning & growth", 4);
    await selectRating(user, "Support & collaboration", 4);
    await user.click(
      screen.getByRole("button", { name: "Submit weekly pulse" }),
    );
  }

  it.each([
    [false, /Pulse consent required/i],
    [true, /do not have permission/i],
  ])(
    "rechecks consent after a refused submission (still granted: %s)",
    async (stillGranted, message) => {
      let consentCalls = 0;
      stubApi({
        "GET /api/v1/me": () => ({ body: ME_READY }),
        "GET /api/v1/tenants/acme/me/consents": () => {
          consentCalls += 1;
          return { body: consentsBody(consentCalls === 1 || stillGranted) };
        },
        "GET /api/v1/tenants/acme/pulse/perception-gap": () => ({
          body: INSUFFICIENT_GAP,
        }),
        "GET /api/v1/tenants/acme/pulse/aggregate": () => ({
          body: makeAggregate(),
        }),
        "POST /api/v1/tenants/acme/pulse/responses": () => ({
          status: 403,
          body: { detail: "synthetic-internal-detail" },
        }),
      });
      const user = userEvent.setup();
      render(<PulsePage />);
      await submitRatings(user);

      const result = (await screen.findByText(message)).closest("[tabindex]");
      await waitFor(() => expect(result).toHaveFocus());
      expect(consentCalls).toBe(2);
      expect(document.body.textContent).not.toContain("synthetic-internal");
      if (stillGranted) {
        expect(
          screen.getByRole("radio", { name: /^Overall satisfaction: 4 —/ }),
        ).toBeChecked();
      } else {
        expect(screen.queryByText(/do not have permission/i)).toBeNull();
        expect(screen.queryAllByRole("radio")).toHaveLength(0);
      }
    },
  );

  it.each([
    [201, "status", /has been recorded/i],
    [409, "status", /already submitted/i],
    [500, "alert", /Could not submit/i],
  ] as const)(
    "moves focus to the result of a %i submission",
    async (status, role, message) => {
      stubSubmit(status);
      const user = userEvent.setup();
      render(<PulsePage />);
      await submitRatings(user);
      const result = (await screen.findByText(message)).closest(
        `[role="${role}"]`,
      );
      await waitFor(() => expect(result).toHaveFocus());
      // The aggregate reload that follows a submit must leave focus there.
      await screen.findByText("3 respondents");
      expect(result).toHaveFocus();
    },
  );

  it("keeps focus in Team results after Retry and Refresh results", async () => {
    let calls = 0;
    stubSubmit(201, () => {
      calls += 1;
      return calls === 1
        ? { status: 500, body: {} }
        : { body: makeAggregate() };
    });
    const user = userEvent.setup();
    render(<PulsePage />);

    await user.click(await screen.findByRole("button", { name: "Retry" }));
    await screen.findByText("3 respondents");
    const heading = () =>
      screen.getByRole("heading", {
        name: "Does how the team feels match what the data shows?",
      });
    expect(heading()).toHaveFocus();

    await user.click(screen.getByRole("button", { name: "Refresh results" }));
    await screen.findByText("3 respondents");
    expect(heading()).toHaveFocus();
  });

  it("does not take focus from the success message when a pending retry ends", async () => {
    const pending = deferredResponse<PulseAggregatePayload>();
    let calls = 0;
    stubSubmit(201);
    const stubbed = globalThis.fetch;
    vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith("/pulse/aggregate")) {
        calls += 1;
        if (calls === 1) {
          return Promise.resolve(new Response("{}", { status: 500 }));
        }
        return pending.promise.then((response) => response.clone());
      }
      return stubbed(input, init);
    });
    const user = userEvent.setup();
    render(<PulsePage />);

    await user.click(await screen.findByRole("button", { name: "Retry" }));
    await submitRatings(user);
    const result = (await screen.findByText(/has been recorded/i)).closest(
      '[role="status"]',
    );
    await waitFor(() => expect(result).toHaveFocus());

    await act(async () => pending.resolveJson(makeAggregate()));
    await screen.findByText("3 respondents");
    expect(result).toHaveFocus();
  });
});

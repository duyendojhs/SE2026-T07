import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ConsentOnboarding } from "@/features/consents/ConsentOnboarding";
import { jsonBody, ME_READY } from "./mockApi";

vi.mock("next/navigation", () => ({ usePathname: vi.fn(() => "/") }));
afterEach(() => vi.unstubAllGlobals());

const SCOPES = ["ingestion", "contribution_map", "ai_signal", "pulse"];
const NAMES = [
  "Repository activity",
  "Contribution map",
  "AI assistance labels",
  "Weekly pulse",
];

const untouched = (over: Record<string, object> = {}) => ({
  version: 1,
  scopes: SCOPES.map((scope) => ({
    scope,
    version: 1,
    granted: false,
    granted_at: null,
    withdrawn_at: null,
    ...over[scope],
  })),
});

// Each test is its own person, as "Continue" is remembered for the visit.
let person = 1000;

/** `post` answers a grant of one scope; `consents` answers the list. */
function open({
  me = {},
  consents = (): Response | Promise<Response> => Response.json(untouched()),
  post = ((): Response => Response.json({})) as (
    scope: string,
  ) => Response | Promise<Response>,
  id = (person += 1),
} = {}) {
  const posted: string[] = [];
  const fetch = vi.fn(async (input?: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.endsWith("/api/v1/me")) {
      return Response.json({ ...ME_READY, github_id: id, ...me });
    }
    if (init?.method === "POST") {
      const { scope } = jsonBody(init) as { scope: string };
      posted.push(scope);
      return post(scope);
    }
    return consents();
  });
  vi.stubGlobal("fetch", fetch);
  const onSaved = vi.fn();
  const view = render(
    <main>
      <ConsentOnboarding onSaved={onSaved} />
      <h1>Overview</h1>
    </main>,
  );
  return { fetch, posted, onSaved, view, id, user: userEvent.setup() };
}

const panel = () =>
  screen.queryByRole("region", { name: "Choose what you share" });
const findPanel = () =>
  screen.findByRole("region", { name: "Choose what you share" });
const button = (name: string) => screen.getByRole("button", { name });
const box = (name: string) => screen.getByRole("checkbox", { name });
const settled = () => new Promise((resolve) => setTimeout(resolve, 20));

describe("first choice of consents", () => {
  it.each(["owner", "member"])(
    "asks a %s who never chose, with nothing ticked and no focus moved",
    async (role) => {
      open({ me: { role } });
      const region = await findPanel();
      expect(within(region).getAllByRole("checkbox")).toHaveLength(4);
      for (const name of NAMES) {
        expect(box(name)).not.toBeChecked();
        expect(box(name)).toHaveAccessibleDescription(/If you withdraw:/);
      }
      expect(region).toHaveTextContent("from the next sync on");
      expect(document.body).toHaveFocus();
    },
  );

  it.each([
    ["a viewer", { me: { role: "viewer" } }],
    ["the demo", { me: { demo_mode: true } }],
    [
      "someone who granted something",
      {
        consents: () =>
          Response.json(
            untouched({
              pulse: { granted: true, granted_at: "2026-12-01T00:00:00Z" },
            }),
          ),
      },
    ],
    [
      "someone who withdrew something",
      {
        consents: () =>
          Response.json(
            untouched({ ai_signal: { withdrawn_at: "2026-12-01T00:00:00Z" } }),
          ),
      },
    ],
    [
      "a failed list",
      { consents: () => Response.json({ detail: "x" }, { status: 500 }) },
    ],
    ["a slow list", { consents: () => new Promise<Response>(() => {}) }],
  ])("shows nothing to %s", async (_name, options) => {
    const { fetch } = open(options);
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    await settled();
    expect(panel()).not.toBeInTheDocument();
  });

  it("says in words that saving needs a tick", async () => {
    const { user, posted } = open();
    await findPanel();
    expect(button("Save choices")).not.toHaveAttribute("aria-disabled");
    await user.click(button("Save choices"));
    expect(screen.getByText(/Tick at least one box/)).toBeVisible();
    expect(posted).toEqual([]);
  });

  it("ticks every box on Select all without saving", async () => {
    const { user, posted } = open();
    await findPanel();
    await user.click(button("Select all"));
    for (const name of NAMES) expect(box(name)).toBeChecked();
    expect(posted).toEqual([]);
  });

  it("saves one request per tick, then confirms and takes focus", async () => {
    const { user, posted, onSaved } = open();
    await findPanel();
    await user.click(box("Repository activity"));
    await user.click(box("Weekly pulse"));
    await user.click(button("Save choices"));

    const done = await screen.findByText(/Your choices are saved/);
    expect(posted).toEqual(["ingestion", "pulse"]);
    expect(panel()).not.toBeInTheDocument();
    expect(done.parentElement).toHaveFocus();
    expect(screen.getByRole("link", { name: /Consents/ })).toHaveAttribute(
      "href",
      "/settings/consents",
    );
    expect(onSaved).toHaveBeenCalledTimes(1);
  });

  it("names what was and was not saved, and retries only the rest", async () => {
    let broken = true;
    const { user, posted, onSaved } = open({
      post: (scope) =>
        broken && scope === "pulse"
          ? Response.json({ detail: "boom" }, { status: 403 })
          : Response.json({}),
    });
    await findPanel();
    await user.click(box("Contribution map"));
    await user.click(box("Weekly pulse"));
    await user.click(button("Save choices"));

    const report = await screen.findByRole("alert");
    expect(report).toHaveTextContent("Saved: Contribution map.");
    expect(report).toHaveTextContent("Not saved: Weekly pulse.");
    expect(report).not.toHaveTextContent("boom");
    expect(box("Weekly pulse")).toBeChecked();
    expect(box("Contribution map")).toBeDisabled();
    expect(onSaved).not.toHaveBeenCalled();

    broken = false;
    await user.click(button("Save choices"));
    await screen.findByText(/Your choices are saved/);
    expect(posted).toEqual(["contribution_map", "pulse", "pulse"]);
    expect(onSaved).toHaveBeenCalledTimes(1);
  });

  it("sends nothing twice on a double press", async () => {
    const { user, posted } = open({
      post: () => new Promise<Response>(() => {}),
    });
    await findPanel();
    await user.click(box("Weekly pulse"));
    await user.dblClick(button("Save choices"));
    await user.click(button("Continue without granting"));
    expect(posted).toEqual(["pulse"]);
    expect(panel()).toBeInTheDocument();
    expect(button("Save choices")).toHaveAttribute("aria-disabled", "true");
  });

  it("goes for the visit on Continue, by keyboard, and stores nothing", async () => {
    const store = vi.spyOn(Storage.prototype, "setItem");
    const first = open();
    await findPanel();
    button("Continue without granting").focus();
    await first.user.keyboard("{Enter}");

    expect(panel()).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Overview" })).toHaveFocus();
    expect(first.posted).toEqual([]);
    expect(store).not.toHaveBeenCalled();
    expect(document.cookie).toBe("");

    // Back on Overview in the same visit.
    first.view.unmount();
    const again = open({ id: first.id });
    await waitFor(() => expect(again.fetch).toHaveBeenCalled());
    await settled();
    expect(panel()).not.toBeInTheDocument();
    store.mockRestore();
  });

  const lostConnection = (): Response => {
    throw new TypeError("Failed to fetch");
  };
  const failures = [
    ["a 403", () => Response.json({ detail: "no" }, { status: 403 }), false],
    ["a 500", () => Response.json({ detail: "no" }, { status: 500 }), true],
    ["a lost connection", lostConnection, true],
  ] as const;

  async function failOnce(answer: () => Response) {
    let broken = true;
    const opened = open({
      post: () => (broken ? answer() : Response.json({})),
    });
    await findPanel();
    await opened.user.click(box("Weekly pulse"));
    await opened.user.click(button("Save choices"));
    const report = await screen.findByRole("alert");
    return {
      ...opened,
      report,
      mend: () => {
        broken = false;
      },
    };
  }

  it.each(failures)(
    "says after %s only what is certain, and saves on a second press",
    async (_name, answer, unknown) => {
      const { report, mend, user, posted, onSaved } = await failOnce(answer);
      if (unknown) {
        expect(report).toHaveTextContent("Could not confirm: Weekly pulse.");
        expect(report).toHaveTextContent("Saving again is safe.");
        expect(report).not.toHaveTextContent("Not saved");
        expect(
          within(report).getByRole("link", { name: /Consents/ }),
        ).toHaveAttribute("href", "/settings/consents");
      } else {
        expect(report).toHaveTextContent("Not saved: Weekly pulse.");
        expect(report).not.toHaveTextContent("Could not confirm");
      }
      mend();
      await user.click(button("Save choices"));
      const done = await screen.findByText(/Your choices are saved/);
      expect(done).not.toHaveTextContent("Could not confirm");
      expect(posted).toEqual(["pulse", "pulse"]);
      expect(onSaved).toHaveBeenCalledTimes(1);
    },
  );

  it.each(failures)(
    "after %s, Continue does not hide what may have been saved",
    async (_name, answer, unknown) => {
      const { user, onSaved } = await failOnce(answer);
      await user.click(button("Continue without granting"));
      expect(panel()).not.toBeInTheDocument();
      if (!unknown) {
        expect(screen.queryByRole("link")).not.toBeInTheDocument();
        expect(onSaved).not.toHaveBeenCalled();
        return;
      }
      const link = screen.getByRole("link", { name: /Consents/ });
      expect(link).toHaveAttribute("href", "/settings/consents");
      const notice = link.closest("div")!;
      expect(notice).toHaveTextContent("Could not confirm: Weekly pulse.");
      expect(notice).not.toHaveTextContent("Your choices are saved");
      expect(notice).toHaveFocus();
      expect(onSaved).toHaveBeenCalledTimes(1);
    },
  );
});

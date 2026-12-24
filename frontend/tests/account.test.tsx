import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Header } from "@/shared/components/layout/Header";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { ME_READY } from "./mockApi";

afterEach(() => vi.unstubAllGlobals());

function renderHeader(
  me: (input?: RequestInfo | URL, init?: RequestInit) => Promise<Response>,
) {
  const fetch = vi.fn(me);
  vi.stubGlobal("fetch", fetch);
  render(
    <Header open={false} onOpen={() => {}} menuButtonRef={{ current: null }} />,
  );
  return fetch;
}

describe("signed-in account", () => {
  it.each([
    ["with a workspace", ME_READY],
    [
      "without a workspace",
      { ...ME_READY, tenant_slug: null, authorized: false },
    ],
  ])("shows the login and role of a user %s", async (_name, me) => {
    renderHeader(async () => Response.json(me));
    expect(await screen.findByText(me.login)).toBeVisible();
    expect(screen.getByRole("banner")).toHaveTextContent(
      `Signed in as ${me.login}${me.role}`,
    );
    expect(document.querySelector("img")).toBeNull();
  });

  it.each([
    ["signed out", () => Response.json({ detail: "x" }, { status: 401 })],
    ["the check fails", () => Response.json({ detail: "x" }, { status: 500 })],
  ])("shows nothing when %s", async (_name, answer) => {
    const fetch = renderHeader(async () => answer());
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(screen.getByRole("banner")).toHaveTextContent(
      /^GitHub Project Coach$/,
    );
  });
});

describe("sign out", () => {
  const SIGNED_OUT = () => Response.json({ detail: "x" }, { status: 401 });

  /** /me answers `me` once signed in, then `after`. */
  async function signOut(
    logout: () => Promise<Response>,
    after: () => Response,
  ) {
    const replace = vi.fn();
    vi.stubGlobal("location", { replace });
    let checks = 0;
    const fetch = renderHeader(async (input?: RequestInfo | URL) => {
      if (String(input).endsWith("/auth/logout")) return logout();
      return ++checks === 1 ? Response.json(ME_READY) : after();
    });
    const user = userEvent.setup();
    const button = await screen.findByRole("button", { name: "Sign out" });
    await user.click(button);
    return { fetch, replace, button, user };
  }
  const redirect = async () =>
    ({ type: "opaqueredirect", status: 0, ok: false }) as Response;
  const posts = (fetch: ReturnType<typeof renderHeader>) =>
    fetch.mock.calls.filter(([url]) => String(url).endsWith("/auth/logout"));

  it("posts once without following the redirect, then loads /login", async () => {
    const { fetch, replace } = await signOut(redirect, SIGNED_OUT);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/login"));
    expect(posts(fetch)).toEqual([
      [
        "http://localhost:8000/api/v1/auth/logout",
        { method: "POST", credentials: "include", redirect: "manual" },
      ],
    ]);
  });

  it("counts a lost logout answer as done when /me says signed out", async () => {
    const { replace } = await signOut(async () => {
      throw new TypeError("Failed to fetch");
    }, SIGNED_OUT);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/login"));
  });

  it.each([
    ["the session is still valid", () => Response.json(ME_READY)],
    [
      "it cannot be checked",
      () => Response.json({ detail: "x" }, { status: 500 }),
    ],
  ])("stays on the page and says so when %s", async (_name, after) => {
    const { replace, button } = await signOut(redirect, after);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not sign out. You may still be signed in.",
    );
    expect(replace).not.toHaveBeenCalled();
    expect(button).toHaveAccessibleName("Sign out");
    expect(button).not.toHaveAttribute("aria-disabled");
    expect(button).toHaveFocus();
  });

  it("keeps focus and sends nothing more while it runs", async () => {
    const { fetch, button, user } = await signOut(
      () => new Promise<Response>(() => {}),
      SIGNED_OUT,
    );
    expect(button).toHaveAccessibleName("Signing out…");
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(button).toHaveFocus();
    await user.click(button);
    await user.keyboard("{Enter}");
    expect(posts(fetch)).toHaveLength(1);
  });
});

// The header and the page each ask /me, so one can fail while the other works.
describe("header and page session checks that differ", () => {
  const failure = () => Response.json({ detail: "Synthetic" }, { status: 500 });
  const success = () => Response.json(ME_READY);

  // The header comes first in the tree, so its request is the first one.
  function renderBoth(header: () => Response, page: () => Response) {
    const answers = [header, page];
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => answers.shift()!()),
    );
    render(
      <>
        <Header
          open={false}
          onOpen={() => {}}
          menuButtonRef={{ current: null }}
        />
        <RequireTenant>{() => <p>Workspace content</p>}</RequireTenant>
      </>,
    );
  }

  it("leaves the header empty and the page working", async () => {
    renderBoth(failure, success);
    expect(await screen.findByText("Workspace content")).toBeVisible();
    expect(screen.getByRole("banner")).toHaveTextContent(
      /^GitHub Project Coach$/,
    );
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("keeps the account while the page offers Retry", async () => {
    renderBoth(success, failure);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Workspace unavailable",
    );
    expect(
      await screen.findByRole("button", { name: "Sign out" }),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Retry" })).toBeVisible();
  });
});

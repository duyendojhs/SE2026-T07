import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { usePathname } from "next/navigation";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Account } from "@/shared/components/layout/Account";
import { AppShell } from "@/shared/components/layout/AppShell";
import { PageHeader } from "@/shared/components/layout/PageHeader";
import { Header } from "@/shared/components/layout/Header";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { SessionProvider } from "@/shared/components/layout/SessionProvider";
import { ME_READY } from "./mockApi";
import { setDesktop } from "./setup";

vi.mock("next/navigation", () => ({ usePathname: vi.fn(() => "/") }));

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
    expect((await screen.findAllByText(me.login))[0]).toBeVisible();
    const trigger = screen.getByRole("button", {
      name: `Signed in as ${me.login}`,
    });
    expect(screen.queryByText(me.role)).not.toBeVisible();
    await userEvent.click(trigger);
    expect(screen.getByText(me.role)).toBeVisible();
    expect(document.querySelector("img")).toBeNull();
  });

  it.each([
    ["signed out", () => Response.json({ detail: "x" }, { status: 401 })],
    ["the check fails", () => Response.json({ detail: "x" }, { status: 500 })],
  ])("shows nothing when %s", async (_name, answer) => {
    const fetch = renderHeader(async () => answer());
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(screen.getByRole("banner")).toHaveTextContent(/^PCProject Coach$/);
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
    await user.click(
      await screen.findByRole("button", { name: /^Signed in as/ }),
    );
    const button = screen.getByRole("button", { name: "Sign out" });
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

describe("account menu", () => {
  async function openMenu() {
    renderHeader(async () => Response.json(ME_READY));
    const user = userEvent.setup();
    const trigger = await screen.findByRole("button", {
      name: /^Signed in as/,
    });
    await user.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    return { user, trigger };
  }
  const signOutButton = () =>
    screen.queryByRole("button", { name: "Sign out" });

  it.each([
    [
      "Escape",
      (user: ReturnType<typeof userEvent.setup>) => user.keyboard("{Escape}"),
    ],
    [
      "a press outside",
      (user: ReturnType<typeof userEvent.setup>) => user.click(document.body),
    ],
    [
      "the button again",
      (user: ReturnType<typeof userEvent.setup>) =>
        user.click(screen.getByRole("button", { name: /^Signed in as/ })),
    ],
  ])("closes on %s with the focus on the button", async (_name, close) => {
    const { user, trigger } = await openMenu();
    await close(user);
    expect(signOutButton()).not.toBeInTheDocument();
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(trigger).toHaveFocus();
  });

  it("stays open when a drag from the panel ends outside", async () => {
    await openMenu();
    fireEvent.pointerDown(screen.getByText(ME_READY.role));
    fireEvent.click(document.body);
    expect(signOutButton()).toBeInTheDocument();
  });

  it("closes when the focus tabs away and does not take it back", async () => {
    const { user, trigger } = await openMenu();
    const next = document.body.appendChild(document.createElement("button"));
    await user.tab();
    expect(signOutButton()).toHaveFocus();
    await user.tab();
    expect(next).toHaveFocus();
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    next.remove();
  });
});

describe("one session for the frame", () => {
  const success = () => Response.json(ME_READY);
  const failure = () => Response.json({ detail: "Synthetic" }, { status: 500 });

  function renderFrame(answers: (() => Response)[]) {
    const fetch = vi.fn(async () => answers.shift()!());
    vi.stubGlobal("fetch", fetch);
    // A new element each time, so that a rerender is not skipped.
    const tree = (): React.JSX.Element => (
      <SessionProvider>
        <Header
          open={false}
          onOpen={() => {}}
          menuButtonRef={{ current: null }}
        />
        <RequireTenant>{() => <p>Workspace content</p>}</RequireTenant>
      </SessionProvider>
    );
    const view = render(tree());
    return { fetch, again: () => view.rerender(tree()) };
  }

  it("asks /me once for the account and the page", async () => {
    const { fetch } = renderFrame([success]);
    expect(await screen.findByText("Workspace content")).toBeVisible();
    expect(screen.getByRole("button", { name: /^Signed in as/ })).toBeVisible();
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("brings the account back with a successful Retry", async () => {
    renderFrame([failure, success]);
    await userEvent.click(await screen.findByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Workspace content")).toBeVisible();
    expect(screen.getByRole("button", { name: /^Signed in as/ })).toBeVisible();
  });

  it("asks again on the next page and notices an ended session", async () => {
    const ended = () => Response.json({ detail: "x" }, { status: 401 });
    const { fetch, again } = renderFrame([success, ended]);
    await screen.findByText("Workspace content");
    vi.mocked(usePathname).mockReturnValue("/progress");
    again();
    expect(
      await screen.findByRole("heading", { name: "Sign in required" }),
    ).toBeVisible();
    expect(screen.queryByText("Signed in as")).not.toBeInTheDocument();
    // The sign-in panel also asks whether the demo is on.
    expect(fetch.mock.calls.length).toBeGreaterThanOrEqual(2);
    vi.mocked(usePathname).mockReturnValue("/");
  });
});

// A new mount, as after a change between the phone and desktop places.
describe("sign out across a page change", () => {
  function renderPage() {
    vi.stubGlobal("location", { replace: vi.fn() });
    let finish = (): void => {};
    const fetch = vi.fn(async (input?: RequestInfo | URL) => {
      if (!String(input).endsWith("/auth/logout"))
        return Response.json(ME_READY);
      await new Promise<void>((resolve) => (finish = resolve));
      return new Response(null);
    });
    vi.stubGlobal("fetch", fetch);
    const page = (name: string): React.JSX.Element => (
      <SessionProvider>
        <Account key={name} />
      </SessionProvider>
    );
    const view = render(page("first"));
    return {
      finish: () => finish(),
      change: () => view.rerender(page("second")),
    };
  }

  it("keeps the progress and then shows the failure", async () => {
    const { finish, change } = renderPage();
    const user = userEvent.setup();
    const trigger = () =>
      screen.findByRole("button", { name: /^Signed in as/ });
    await user.click(await trigger());
    await user.click(screen.getByRole("button", { name: "Sign out" }));
    change();
    await user.click(await trigger());
    expect(
      screen.getByRole("button", { name: "Signing out…" }),
    ).toHaveAttribute("aria-disabled", "true");
    finish();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not sign out.",
    );
  });
});

describe("account in the desktop sidebar", () => {
  async function openShell(logoutWorks = true) {
    setDesktop(true);
    vi.stubGlobal("location", { replace: vi.fn() });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input?: RequestInfo | URL) =>
        String(input).endsWith("/auth/logout") && !logoutWorks
          ? Response.json({ detail: "x" }, { status: 500 })
          : Response.json(ME_READY),
      ),
    );
    const tree = (): React.JSX.Element => (
      <AppShell>
        <PageHeader title="Page" description="About the page." />
      </AppShell>
    );
    const view = render(tree());
    const account = await screen.findByRole("button", {
      name: `Signed in as ${ME_READY.login}`,
    });
    return {
      account,
      user: userEvent.setup(),
      aside: within(document.querySelector("aside")!),
      again: () => view.rerender(tree()),
    };
  }
  const signOutButton = () =>
    screen.queryByRole("button", { name: "Sign out" });

  it("sits once, before the collapse button, and not in the page", async () => {
    const { account, aside, user } = await openShell();
    expect(
      screen.getAllByRole("button", { name: /^Signed in as/ }),
    ).toHaveLength(1);
    expect(document.querySelector("aside")).toContainElement(account);
    account.focus();
    await user.tab();
    expect(
      aside.getByRole("button", { name: "Collapse sidebar" }),
    ).toHaveFocus();
  });

  it("is named by a tooltip when collapsed, until its panel opens", async () => {
    const { account, aside, user } = await openShell();
    await user.click(aside.getByRole("button", { name: "Collapse sidebar" }));
    expect(account).toHaveAccessibleName(`Signed in as ${ME_READY.login}`);
    await user.hover(account);
    expect(screen.getByRole("tooltip")).toHaveTextContent(
      `Signed in as ${ME_READY.login}`,
    );
    await user.click(account);
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
    expect(signOutButton()).toBeInTheDocument();
  });

  it("keeps the open panel and the focus on Ctrl+B", async () => {
    const { account, user } = await openShell();
    await user.click(account);
    await user.tab();
    expect(signOutButton()).toHaveFocus();
    fireEvent.keyDown(signOutButton()!, { key: "b", ctrlKey: true });
    expect(signOutButton()).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(account).toHaveFocus();
  });

  it("shows a failed sign-out again after collapsing and on the next page", async () => {
    const { account, aside, user, again } = await openShell(false);
    await user.click(account);
    await user.click(signOutButton()!);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not sign out.",
    );
    await user.click(aside.getByRole("button", { name: "Collapse sidebar" }));
    expect(screen.getByRole("alert")).toBeVisible();

    await user.click(document.body);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    vi.mocked(usePathname).mockReturnValue("/progress");
    again();
    expect(await screen.findByRole("alert")).toBeVisible();
    vi.mocked(usePathname).mockReturnValue("/");
  });
});

describe("avatar", () => {
  async function open(me: object, desktop = true) {
    setDesktop(desktop);
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json({ ...ME_READY, ...me })),
    );
    render(<AppShell>Content</AppShell>);
    const account = await screen.findByRole("button", {
      name: `Signed in as ${ME_READY.login}`,
    });
    return { account, img: () => account.querySelector("img") };
  }
  const letter = ME_READY.login[0].toUpperCase();

  it("asks GitHub for the signed-in person's picture, without a referrer", async () => {
    const { account, img } = await open({});
    expect(img()).toHaveAttribute(
      "src",
      "https://avatars.githubusercontent.com/u/42?s=64&v=4",
    );
    expect(img()).toHaveAttribute("referrerpolicy", "no-referrer");
    expect(img()).toHaveAttribute("alt", "");
    expect(img()).toHaveAttribute("width", "24");
    fireEvent.click(screen.getByRole("button", { name: "Collapse sidebar" }));
    expect(img()).toHaveAttribute("width", "24");
    // The letter holds the place until the picture has arrived.
    expect(within(account).getByText(letter)).toBeInTheDocument();
    expect(img()).toHaveClass("opacity-0");
    fireEvent.load(img()!);
    expect(img()).not.toHaveClass("opacity-0");
  });

  it("keeps the letter when the picture fails", async () => {
    const { account, img } = await open({});
    fireEvent.error(img()!);
    expect(img()).toBeNull();
    expect(within(account).getByText(letter)).toBeInTheDocument();
  });

  it.each([
    ["in demo mode", { demo_mode: true }],
    ["without an id", { github_id: undefined }],
    ["with id 0", { github_id: 0 }],
    ["with a negative id", { github_id: -3 }],
    ["with a fraction", { github_id: 4.5 }],
    ["with a text id", { github_id: "42" }],
  ])("asks for no picture %s", async (_name, me) => {
    const { account, img } = await open(me);
    expect(img()).toBeNull();
    expect(within(account).getByText(letter)).toBeInTheDocument();
  });

  it("asks for no picture in the phone bar", async () => {
    await open({}, false);
    expect(document.querySelector("img")).toBeNull();
  });
});

describe("account in the phone bar across pages", () => {
  async function open(logoutWorks: boolean) {
    vi.stubGlobal("location", { replace: vi.fn() });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input?: RequestInfo | URL) =>
        String(input).endsWith("/auth/logout") && !logoutWorks
          ? Response.json({ detail: "x" }, { status: 500 })
          : Response.json(ME_READY),
      ),
    );
    const tree = (): React.JSX.Element => <AppShell>Content</AppShell>;
    const view = render(tree());
    const account = await screen.findByRole("button", {
      name: `Signed in as ${ME_READY.login}`,
    });
    const user = userEvent.setup();
    await user.click(account);
    // As after Back or Forward: the page changes without a press.
    const goBack = (): void => {
      vi.mocked(usePathname).mockReturnValue("/progress");
      view.rerender(tree());
    };
    return { account, user, goBack };
  }
  afterEach(() => vi.mocked(usePathname).mockReturnValue("/"));

  it("closes the panel on a new page", async () => {
    const { account, goBack } = await open(true);
    goBack();
    expect(account).toHaveAttribute("aria-expanded", "false");
  });

  it("keeps a failed sign-out in view on a new page", async () => {
    const { account, user, goBack } = await open(false);
    await user.click(screen.getByRole("button", { name: "Sign out" }));
    await screen.findByRole("alert");
    goBack();
    expect(account).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("alert")).toBeVisible();
  });
});

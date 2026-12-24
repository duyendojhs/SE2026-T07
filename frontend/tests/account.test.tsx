import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Header } from "@/shared/components/layout/Header";
import { ME_READY } from "./mockApi";

afterEach(() => vi.unstubAllGlobals());

function renderHeader(me: () => Promise<Response>) {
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

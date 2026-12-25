import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import InstallPage from "@/app/(workspace)/install/page";
import NotAuthorizedPage from "@/app/(workspace)/not-authorized/page";
import NotFound from "@/app/not-found";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";

afterEach(() => vi.unstubAllGlobals());

async function failedWith(answer: () => Promise<Response>): Promise<string> {
  vi.stubGlobal("fetch", vi.fn(answer));
  render(<RequireTenant>{() => <p>Page content</p>}</RequireTenant>);
  await act(async () => {});
  return screen.getByRole("alert").textContent!;
}

describe("a failed session check is said in plain words", () => {
  it("says that the server could not be reached", async () => {
    const text = await failedWith(() => Promise.reject(new TypeError("x")));

    expect(text).toContain(
      "The server could not be reached. Check your connection, then retry.",
    );
    expect(text).not.toMatch(/backend|Network error/);
  });

  it.each([
    [500, { detail: "Database unavailable" }],
    [503, {}],
  ])("does not repeat the API message for status %i", async (status, body) => {
    const text = await failedWith(async () => Response.json(body, { status }));

    expect(text).toContain(
      "Your workspace could not be opened. Retry in a moment; if it keeps failing, tell your workspace owner.",
    );
    expect(text).not.toMatch(/Database|status|503/);
  });
});

describe("pages around the workspace", () => {
  it("says what happened on an unknown address and offers the way back", () => {
    render(<NotFound />);

    expect(screen.getByRole("main")).toHaveTextContent(
      "The address may be wrong, or the page has moved.",
    );
    expect(screen.getAllByRole("link")).toHaveLength(1);
    expect(
      screen.getByRole("link", { name: "Return to overview" }),
    ).toHaveAttribute("href", "/");
  });

  it("puts one next step first when the account has no workspace", () => {
    render(<NotAuthorizedPage />);

    const install = screen.getByRole("link", { name: "Install GitHub App" });
    const again = screen.getByRole("link", { name: "Sign in again" });
    expect(install.className).toContain("bg-[var(--primary)]");
    // The other way out is a plain link, not a second button.
    expect(again.className).toContain("underline");
    expect(again.className).not.toContain("border");
  });

  it("offers the installation as the only step", () => {
    render(<InstallPage />);

    expect(screen.getAllByRole("link")).toHaveLength(1);
  });
});

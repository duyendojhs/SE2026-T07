import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import HomePage from "@/app/(workspace)/page";
import InstallPage from "@/app/(workspace)/install/page";
import LoginPage from "@/app/(workspace)/login/page";
import NotAuthorizedPage from "@/app/(workspace)/not-authorized/page";
import NotFound from "@/app/not-found";

it("offers recovery for unknown routes", () => {
  render(<NotFound />);
  expect(
    screen.getByRole("link", { name: "Return to overview" }),
  ).toHaveAttribute("href", "/");
});

it("renders the sign-in page with the GitHub login endpoint", () => {
  render(<LoginPage />);
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
    "Sign in",
  );
  expect(
    screen.getByRole("link", { name: "Sign in with GitHub" }),
  ).toHaveAttribute(
    "href",
    expect.stringMatching(/\/api\/v1\/auth\/github\/login$/),
  );
});

it("renders the install and not-authorized pages", () => {
  const { unmount } = render(<InstallPage />);
  expect(
    screen.getByRole("link", { name: "Install GitHub App" }),
  ).toHaveAttribute(
    "href",
    expect.stringMatching(/\/api\/v1\/auth\/github\/install$/),
  );
  unmount();
  render(<NotAuthorizedPage />);
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
    "Not authorized",
  );
  expect(
    screen.getByRole("link", { name: "Install GitHub App" }),
  ).toBeInTheDocument();
});

it("exports a home page component", () => {
  expect(typeof HomePage).toBe("function");
});

import { render, screen } from "@testing-library/react";
import type { AnchorHTMLAttributes } from "react";
import { describe, expect, it, vi } from "vitest";
import { ButtonLink } from "@/shared/components/ui/Button";

// Marks what goes through the router: jsdom cannot tell the two apart.
vi.mock("next/link", () => ({
  default: ({
    prefetch,
    children,
    ...props
  }: AnchorHTMLAttributes<HTMLAnchorElement> & { prefetch?: boolean }) => (
    <a {...props} data-router="true" data-prefetch={String(prefetch)}>
      {children}
    </a>
  ),
}));

describe("ButtonLink", () => {
  it.each(["/", "/coaching?finding=abc"])(
    "opens %s through the router without prefetching it",
    (href) => {
      render(<ButtonLink href={href}>Go</ButtonLink>);
      const link = screen.getByRole("link", { name: "Go" });
      expect(link).toHaveAttribute("href", href);
      expect(link).toHaveAttribute("data-router", "true");
      expect(link).toHaveAttribute("data-prefetch", "false");
    },
  );

  // Sign-in, installation and other addresses the browser must open itself.
  it.each([
    "/api/v1/auth/github/login",
    "/api/v1/auth/github/install",
    "http://localhost:8000/api/v1/auth/github/login",
    "//example.test/page",
    "#main-content",
  ])("leaves %s to the browser", (href) => {
    render(<ButtonLink href={href}>Go</ButtonLink>);
    expect(screen.getByRole("link", { name: "Go" })).not.toHaveAttribute(
      "data-router",
    );
  });
});

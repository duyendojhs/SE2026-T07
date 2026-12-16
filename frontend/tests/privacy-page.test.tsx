import fs from "node:fs";
import path from "node:path";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import PrivacyPage from "@/app/(workspace)/privacy/page";

function normalize(text: string): string {
  return text.replace(/\r\n/g, "\n").trim();
}

describe("privacy page", () => {
  it("serves the committed privacy statement verbatim from the repo copy", () => {
    const repoCopy = fs.readFileSync(
      path.resolve(process.cwd(), "..", "PRIVACY.md"),
      "utf8",
    );
    const frontendCopy = fs.readFileSync(
      path.resolve(process.cwd(), "content", "PRIVACY.md"),
      "utf8",
    );
    expect(normalize(frontendCopy)).toBe(normalize(repoCopy));
  });

  it("renders the privacy statement content", () => {
    render(<PrivacyPage />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      "Privacy",
    );
    const article = screen.getByRole("article", { name: "Privacy statement" });
    expect(article).toHaveTextContent("Zero-Code Retention Policy");
    expect(article).toHaveTextContent("Consent scopes");
    expect(article).toHaveTextContent("AI flag needs every member");
    expect(article).toHaveTextContent("24 hours");
    expect(article).toHaveTextContent("not legal advice");
  });
});

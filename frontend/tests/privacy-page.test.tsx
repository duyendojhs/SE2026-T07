import fs from "node:fs";
import path from "node:path";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import PrivacyPage from "@/app/(workspace)/privacy/page";
import { PrivacyDocument } from "@/features/privacy/PrivacyDocument";

afterEach(() => vi.restoreAllMocks());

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

  it("renders publicly without calling fetch and includes canonical and audit links", () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    render(<PrivacyPage />);

    expect(fetchSpy).not.toHaveBeenCalled();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      "Privacy",
    );

    const article = screen.getByRole("article", { name: "Privacy statement" });
    expect(article).toHaveTextContent("Zero-Code Retention Policy");
    expect(article).toHaveTextContent("Consent scopes");
    expect(article).toHaveTextContent("AI flag needs every member");
    expect(article).toHaveTextContent("24 hours");
    expect(article).toHaveTextContent("not legal advice");
    expect(article).toHaveTextContent("#177");

    const canonicalLink = screen.getByRole("link", {
      name: "Read the published policy on GitHub",
    });
    expect(canonicalLink).toHaveAttribute(
      "href",
      "https://github.com/duyendojhs/SE2026-T07/blob/main/PRIVACY.md",
    );
    expect(canonicalLink).toHaveAttribute("rel", "noopener noreferrer");

    const auditLink = screen.getByRole("link", {
      name: /audit log check/i,
    });
    expect(auditLink).toHaveAttribute(
      "href",
      "/transparency#audit-verification",
    );

    // F01: accurate retained-identifier disclosure (no hash-only overclaim).
    expect(article.textContent).not.toContain(
      "Audit keeps only the HMAC actor hash.",
    );
    expect(article).toHaveTextContent(
      /internal member ID and GitHub account ID remain/i,
    );
    expect(article).toHaveTextContent(/clears the display name/i);
    expect(article).toHaveTextContent(/deactivates the membership record/i);
    expect(article).toHaveTextContent(/member:<id>/i);
    expect(article).toHaveTextContent(
      /github_id is not returned by that endpoint/i,
    );

    // F03: explicit clickable local demo backlink in section 9.
    const localDemoLink = within(article).getByRole("link", {
      name: "Open the privacy statement in the local demo",
    });
    expect(localDemoLink).toHaveAttribute(
      "href",
      "http://localhost:3000/privacy",
    );
    expect(localDemoLink).toHaveAttribute("rel", "noopener noreferrer");
    expect(article).toHaveTextContent(
      /no permanent production deployment URL is configured yet/i,
    );
  });

  it("shows a horizontal scroll hint linked via aria-describedby only when the table overflows", () => {
    const sample = [
      "## Consent scopes",
      "",
      "| Scope | Details |",
      "| --- | --- |",
      "| `ingestion` | Withdrawal effects |",
    ].join("\n");

    const { rerender } = render(<PrivacyDocument markdown={sample} />);
    expect(
      screen.queryByText("Scroll horizontally to view all consent details."),
    ).toBeNull();

    const region = screen.getByRole("region", { name: "Consent scopes" });
    Object.defineProperty(region, "scrollWidth", {
      configurable: true,
      value: 704,
    });
    Object.defineProperty(region, "clientWidth", {
      configurable: true,
      value: 292,
    });
    window.dispatchEvent(new Event("resize"));
    rerender(<PrivacyDocument markdown={sample} />);

    return vi.waitFor(() => {
      const hint = screen.getByText(
        "Scroll horizontally to view all consent details.",
      );
      expect(hint).toBeVisible();
      expect(region.getAttribute("aria-describedby")).toBe(hint.id);
    });
  });

  it("renders the consent table semantically without raw Markdown delimiters", () => {
    render(<PrivacyPage />);

    const article = screen.getByRole("article", { name: "Privacy statement" });
    expect(article.textContent).not.toContain("| --- |");
    expect(article.textContent).not.toContain("|---|");

    const region = screen.getByRole("region", { name: /Consent scopes/i });
    expect(region).toHaveAttribute("tabindex", "0");

    const table = within(region).getByRole("table");
    const headers = within(table).getAllByRole("columnheader");
    expect(headers.map((th) => th.textContent)).toEqual([
      "Brief item",
      "Scope",
      "What it enables",
      "Effect of withdrawal",
    ]);
    for (const header of headers) {
      expect(header).toHaveAttribute("scope", "col");
    }

    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(4);
    expect(rows[0]).toHaveTextContent("ingestion");
    expect(rows[0]).toHaveTextContent("24 hours");
    expect(rows[1]).toHaveTextContent("contribution_map");
    expect(rows[1]).toHaveTextContent("disappears immediately");
    expect(rows[2]).toHaveTextContent("ai_signal");
    expect(rows[2]).toHaveTextContent("workspace flag turns off");
    expect(rows[3]).toHaveTextContent("pulse");
    expect(rows[3]).toHaveTextContent("deleted immediately");
  });

  it("labels each consent cell with its column so rows can stack on a phone", () => {
    render(<PrivacyPage />);

    const table = screen.getByRole("table");
    // Explicit roles keep the table structure when CSS displays it as blocks.
    expect(table).toHaveAttribute("role", "table");
    const row = within(table).getAllByRole("row")[1];
    expect(row).toHaveAttribute("role", "row");
    const labels = within(row)
      .getAllByRole("cell")
      .map((cell) => cell.querySelector("[aria-hidden='true']")?.textContent);
    expect(labels).toEqual([
      "Brief item",
      "Scope",
      "What it enables",
      "Effect of withdrawal",
    ]);
  });

  it("links a contents list to stable heading ids without changing the headings", () => {
    render(<PrivacyPage />);

    const contents = screen.getByRole("navigation", { name: "Contents" });
    const links = within(contents).getAllByRole("link");
    expect(links).toHaveLength(9);
    for (const link of links) {
      const id = link.getAttribute("href")!.slice(1);
      const heading = document.getElementById(id);
      expect(heading?.tagName).toBe("H2");
      expect(heading).toHaveTextContent(link.textContent!);
      expect(heading).toHaveAttribute("tabindex", "-1");
    }
    expect(links[2]).toHaveAttribute(
      "href",
      "#3-consent-scopes-opt-in-only-adr-013",
    );
    expect(within(contents).queryByRole("heading")).toBeNull();
  });

  it("keeps heading ids unique when two headings share a title", () => {
    render(<PrivacyDocument markdown={"## Same\n\n## Same"} />);

    const ids = screen.getAllByRole("heading").map((heading) => heading.id);
    expect(ids).toEqual(["same", "same-2"]);
  });

  it("keeps multiline list items merged inside one semantic list", () => {
    render(<PrivacyPage />);

    const metadataHeading = screen.getByRole("heading", {
      name: /Scope of Metadata Ingestion/i,
    });
    const list = metadataHeading.nextElementSibling?.nextElementSibling;
    expect(list?.tagName).toBe("UL");
    const items = within(list as HTMLElement).getAllByRole("listitem");
    expect(items).toHaveLength(4);
    expect(items[0]).toHaveTextContent(/Commits:/);
    expect(items[0]).toHaveTextContent(/ai_coauthored/);
    expect(items[2]).toHaveTextContent(/Review Activities:/);
    expect(items[2]).toHaveTextContent(/body_length/);
    expect(items[2]).toHaveTextContent(/has_code_block/);
    expect(items[3]).toHaveTextContent(/Pulse survey/);
  });

  it("renders safe inline formatting and rejects unsafe URL protocols and raw HTML", () => {
    const sample = [
      "Read [safe doc](https://example.com/privacy), [local](/transparency#audit-verification), [bad js](javascript:alert(1)), [bad tab](java\tscript:alert(1)), [bad data](data:text/html,<script>1</script>), [bad proto](//evil.com), and [bad slash](/\\evil.com).",
      "",
      "Raw <script>alert(1)</script> and `POST /api/v1/tenants/{slug}/me/consents/{scope}/withdraw` with **emphasis**.",
    ].join("\n");

    const { container } = render(<PrivacyDocument markdown={sample} />);
    expect(container.querySelector("script")).toBeNull();
    expect(container).toHaveTextContent("<script>alert(1)</script>");

    const safeExt = screen.getByRole("link", { name: "safe doc" });
    expect(safeExt).toHaveAttribute("href", "https://example.com/privacy");
    expect(safeExt).toHaveAttribute("rel", "noopener noreferrer");

    const safeRel = screen.getByRole("link", { name: "local" });
    expect(safeRel).toHaveAttribute("href", "/transparency#audit-verification");

    for (const label of [
      "bad js",
      "bad tab",
      "bad data",
      "bad proto",
      "bad slash",
    ]) {
      expect(screen.queryByRole("link", { name: label })).toBeNull();
      expect(container).toHaveTextContent(label);
    }

    const code = container.querySelector("code");
    expect(code).toHaveTextContent(
      "POST /api/v1/tenants/{slug}/me/consents/{scope}/withdraw",
    );
    expect(container.querySelector("strong")).toHaveTextContent("emphasis");
  });
});

describe("privacy overview", () => {
  const policy = () =>
    fs
      .readFileSync(path.resolve(process.cwd(), "..", "PRIVACY.md"), "utf8")
      .replace(/\*\*/g, "")
      .replace(/\s+/g, " ");

  it.each([
    [
      "No source code",
      "never clones, downloads, analyzes or stores source code, patches, diffs or blobs",
    ],
    [
      "Opt-in only",
      "Nothing is consented by default: a new member has all four scopes ungranted.",
    ],
    ["24-hour deletion target", "policy target is completion within 24 hours"],
    [
      "No grades or rankings",
      "It never grades, ranks or scores individual students.",
    ],
  ])("backs the highlight %s with the policy", (title, sentence) => {
    render(<PrivacyPage />);

    const highlights = screen.getByRole("list", { name: "Highlights" });
    expect(within(highlights).getAllByRole("listitem")).toHaveLength(4);
    expect(within(highlights).getByText(title)).toBeVisible();
    expect(policy()).toContain(sentence);
  });

  it("does not promise more than the policy and says the policy counts", () => {
    render(<PrivacyPage />);

    const highlights = screen.getByRole("list", { name: "Highlights" });
    expect(highlights).toHaveTextContent("not guaranteed");
    expect(highlights).toHaveTextContent("some copies can remain");
    expect(highlights).not.toHaveTextContent(/effective|version/i);
    expect(
      screen.getByText(/the full statement below is what counts/),
    ).toBeVisible();
  });

  it("lists what the browser stores with the same words as the dialog", () => {
    HTMLDialogElement.prototype.showModal ??= function (
      this: HTMLDialogElement,
    ) {
      this.open = true;
    };
    render(<PrivacyPage />);

    const stored = screen.getByRole("list", {
      name: "What your browser stores",
    });
    const facts = within(stored)
      .getAllByRole("listitem")
      .map((item) => [
        within(item).getByRole("heading").textContent,
        item.querySelector("p")!.textContent,
      ]);
    expect(facts.map(([title]) => title)).toEqual([
      "Sign-in cookies",
      "Sidebar preference",
      "Analytics & advertising cookies",
    ]);

    fireEvent.click(
      screen.getByRole("button", { name: "Change cookie settings" }),
    );
    const dialog = screen.getByRole("dialog", { hidden: true });
    for (const [title, text] of facts) {
      expect(dialog).toHaveTextContent(title!);
      expect(dialog).toHaveTextContent(text!);
    }
  });
});

it("colours Always active as the cookie dialog does", () => {
  render(<PrivacyPage />);
  for (const badge of screen.getAllByText("Always active")) {
    expect(badge.className).toContain("--success-soft");
  }
});

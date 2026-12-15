import http from "node:http";

const id = "11111111-1111-4111-8111-111111111111";
const otherId = "22222222-2222-4222-8222-222222222222";
const base = {
  id,
  rule_id: "review_too_fast",
  rule_version: 1,
  severity: "warning",
  confidence: "low",
  priority_score: 60,
  status: "open",
  title: "Large pull request approved too fast with no review comments",
  description: "A team-level review signal based on pull request metadata.",
  evidence: {
    pr_changed_lines: 500,
    first_approval_minutes: 3,
    review_comment_count: 0,
  },
  metrics: {
    pr_changed_lines: 500,
    review_comment_count: 0,
    review_latency_hours: null,
  },
  evidence_links: ["https://github.com/synthetic/team-repo/pull/12"],
  dedupe_key: "review_too_fast@v1:team:pr-12",
  detected_at: "2026-12-10T12:00:00+00:00",
  resolved_at: null,
  action:
    "Re-review this pull request with the team. Inference limit - self-declared signals only, not fraud detection.",
  falsification:
    "Changed lines below 400, first approval at or after 5 minutes, or at least 1 review comment.",
  scope: "team",
};
const aggregate = {
  ...base,
  id: otherId,
  rule_id: "stale_issue",
  severity: "medium",
  confidence: "medium",
  priority_score: 55,
  title: "Stale open issues",
  description: "An aggregate team signal.",
  evidence: {
    stale_issue_count: 1,
    "stale_issue_count.n": 1,
    "stale_issue_count.meta.stale_after_days": 14,
  },
  metrics: { stale_issue_count: 1 },
  evidence_links: [],
  dedupe_key: "stale_issue@v1:team",
  action: "Review stale open issues and close or re-scope them.",
  falsification: "stale_issue_count is 0 at the same as_of.",
  scope: "team",
};
const rows = [base, aggregate];
const edgeRows = [
  base,
  {
    ...aggregate,
    evidence: { stale_issue_count: 0 },
    metrics: { stale_issue_count: 0, review_latency_hours: null },
    action: null,
    falsification: null,
    scope: null,
  },
];
const longRows = [
  {
    ...base,
    title: "Team review signal ".repeat(16),
    description: "Review context ".repeat(40),
  },
  aggregate,
];
let scenario = "populated";
let acknowledged = new Set();
const effective = (row) => ({
  ...row,
  status: acknowledged.has(row.id) ? "acknowledged" : row.status,
});
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url ?? "/", "http://localhost:8787");
  res.setHeader("Access-Control-Allow-Origin", "http://localhost:3000");
  res.setHeader("Access-Control-Allow-Credentials", "true");
  res.setHeader("Access-Control-Allow-Methods", "GET, POST, OPTIONS");
  res.setHeader("Access-Control-Allow-Headers", "Content-Type");
  res.setHeader("Content-Type", "application/json");
  if (req.method === "OPTIONS") {
    res.writeHead(204).end();
    return;
  }
  if (url.pathname === "/__scenario" && req.method === "POST") {
    scenario = url.searchParams.get("name") ?? "populated";
    acknowledged = new Set();
    res.end(JSON.stringify({ scenario }));
    return;
  }
  if (scenario === "slow")
    await new Promise((resolve) => setTimeout(resolve, 1500));
  if (scenario === "network") {
    req.socket.destroy();
    return;
  }
  if (scenario === "server-error") {
    res.writeHead(503).end(JSON.stringify({ detail: "synthetic outage" }));
    return;
  }
  if (scenario === "unauthorized") {
    res
      .writeHead(401)
      .end(JSON.stringify({ detail: "authentication required" }));
    return;
  }
  if (url.pathname === "/api/v1/me") {
    res.end(
      JSON.stringify({
        github_id: 1,
        login: "synthetic",
        tenant_slug: "synthetic-team",
        role:
          scenario === "viewer"
            ? "viewer"
            : scenario === "member"
              ? "member"
              : "owner",
        member_id: null,
      }),
    );
    return;
  }
  if (scenario === "forbidden") {
    res.writeHead(403).end(JSON.stringify({ detail: "tenant access denied" }));
    return;
  }
  const prefix = "/api/v1/tenants/synthetic-team/findings";
  if (url.pathname === prefix && req.method !== "GET") {
    res.writeHead(405).end(JSON.stringify({ detail: "method not allowed" }));
    return;
  }
  if (url.pathname === prefix && req.method === "GET") {
    if (scenario === "malformed") {
      res.end(JSON.stringify({ unexpected: true }));
      return;
    }
    const available =
      scenario === "long"
        ? longRows
        : scenario === "zero-null"
          ? edgeRows
          : rows;
    const filtered =
      scenario === "empty"
        ? []
        : available
            .map(effective)
            .filter(
              (row) =>
                (!url.searchParams.get("status") ||
                  row.status === url.searchParams.get("status")) &&
                (!url.searchParams.get("severity") ||
                  row.severity === url.searchParams.get("severity")),
            );
    res.end(JSON.stringify(filtered));
    return;
  }
  const match = url.pathname.match(
    /^\/api\/v1\/tenants\/synthetic-team\/findings\/([^/]+)(\/acknowledge)?$/,
  );
  if (match) {
    if (req.method !== (match[2] ? "POST" : "GET")) {
      res.writeHead(405).end(JSON.stringify({ detail: "method not allowed" }));
      return;
    }
    const original = (
      scenario === "long"
        ? longRows
        : scenario === "zero-null"
          ? edgeRows
          : rows
    ).find((item) => item.id === match[1]);
    if (!original || scenario === "missing") {
      res.writeHead(404).end(JSON.stringify({ detail: "finding not found" }));
      return;
    }
    if (match[2]) {
      if (scenario === "viewer" || scenario === "ack-forbidden") {
        res.writeHead(403).end(JSON.stringify({ detail: "insufficient role" }));
        return;
      }
      if (scenario === "ack-fail") {
        res.writeHead(503).end(JSON.stringify({ detail: "synthetic failure" }));
        return;
      }
      acknowledged.add(original.id);
    }
    res.end(JSON.stringify(effective(original)));
    return;
  }
  res.writeHead(404).end(JSON.stringify({ detail: "not found" }));
});
server.listen(8787, "127.0.0.1", () =>
  console.log("Synthetic Findings API on http://localhost:8787"),
);

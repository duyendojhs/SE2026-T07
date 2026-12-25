// What each consent allows, in the words shown where a person chooses.
export const SCOPE_INFO: Record<
  string,
  { name: string; description: string; onWithdraw: string; withdrawal?: string }
> = {
  ingestion: {
    name: "repository activity",
    onWithdraw:
      "your other consents are withdrawn, your membership is deactivated, and your pulse answers, login and name are removed from stored activity. The target is 24 hours, which is not guaranteed, and some copies can remain.",
    description:
      "Allows the coach to process your GitHub logins on issues, pull requests, reviews, comments, and commits.",
  },
  contribution_map: {
    name: "contribution map",
    onWithdraw:
      "your row leaves the contribution map, collaboration graph and module readiness at once.",
    description:
      "Shows your raw PR, review, closed-issue, and commit counts on the symmetric contribution map.",
    withdrawal:
      "Your row is removed from the contribution map, graph, and readiness views immediately. Team dashboards, findings, and exports stay available.",
  },
  ai_signal: {
    name: "AI assistance labels",
    onWithdraw:
      "AI assistance labels go off for the whole workspace and stored labels are cleared.",
    description:
      "Shows self-declared AI assistance labels across the workspace. They are on only when every active member has granted this.",
    withdrawal:
      "AI assistance labels are off for the workspace. Stored labels are cleared and findings are checked again without them; large pull requests approved quickly are still reported, without a label. After granting again, labels come back only at the next sync.",
  },
  pulse: {
    name: "weekly pulse",
    onWithdraw: "your past pulse answers are deleted right away.",
    description:
      "Allows you to submit the optional pseudonymous weekly pulse survey. Team aggregates are shown only when at least 3 teammates respond.",
    withdrawal:
      "Your pulse responses are deleted immediately. Team aggregates recompute and may be hidden when fewer than 3 respondents remain. Re-granting does not restore past answers.",
  },
};

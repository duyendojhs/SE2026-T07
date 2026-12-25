# Accessibility Statement

## Commitment

**GitHub Project Coach (SE2026-T07)** aims to conform to **WCAG 2.1 Level AA** across all workspace and public pages, on both mobile and desktop viewports.

## Automated Verification Matrix

Every pull request runs automated browser and accessibility checks in CI (`Frontend UI Verification`, [`frontend/e2e/accessibility.spec.ts`](frontend/e2e/accessibility.spec.ts), and [`frontend/e2e/responsive.spec.ts`](frontend/e2e/responsive.spec.ts)):

| Dimension | Coverage |
| --- | --- |
| **Standard** | WCAG 2.1 Level AA (zero `serious` or `critical` violations) |
| **Tooling** | Playwright + `@axe-core/playwright` (Chromium) |
| **Viewports** | `390×844` (mobile) and `1366×768` (desktop) |
| **Core Routes** | `/` (Overview), `/progress`, `/settings/consents`, `/pulse`, `/coaching`, `/findings`, `/findings/:id`, `/weekly-summary`, `/contribution-map`, `/collaboration-graph` |
| **Run Locally** | `cd frontend && npm run test:ui -- e2e/accessibility.spec.ts` |

### Verified Behaviors

- **Zero serious or critical `axe-core` violations** across all workspace routes at `390×844` (mobile) and `1366×768` (desktop).
- **Keyboard navigation & focus management:** `Skip to content` as the first focusable control, visible focus rings, `Escape` dismissal with focus restoration on dialogs and selection details, and keyboard-scrollable data tables.
- **No horizontal page overflow** at `390×844` and `1366×768`.
- **Accessible data visualizations:** Custom SVG charts pair visual encoding with text labels, non-color indicators, and screen-reader-accessible data tables or tabular views; reduced-motion preferences (`prefers-reduced-motion`) are respected.

## Known Limitations

- Automated `axe-core` and Playwright checks run in Chromium with synthetic API data and do **not** replace manual testing with assistive technologies.
- Full manual audits with dedicated screen readers (NVDA, JAWS, VoiceOver) and non-Chromium browsers (Safari, Firefox) have not yet been completed.
- Dense network graph labels in the secondary Collaboration Graph SVG may shrink on narrow phone screens; the primary **Who reviews whom** matrix and **Module readiness** list provide fully tabular, keyboard-accessible alternatives.

## Reporting an Accessibility Barrier

If you encounter an accessibility barrier, please open an issue using our [GitHub Issues](https://github.com/duyendojhs/SE2026-T07/issues/new/choose) tracker and include:

- The page URL or route (for example, `/progress` or `/collaboration-graph`).
- The browser, viewport size, or assistive technology used.
- A short description of what happened and what you expected.

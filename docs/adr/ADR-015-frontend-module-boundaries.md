# ADR-015 — Frontend module boundaries

- **Status:** Proposed
- **Date:** 2026-12-12
- **Deciders:** Pending team approval
- **Related:** #136; ADR-001; ADR-014

Candidate implementation was explicitly authorized by the task owner on
2026-12-12. This authorizes the review candidate only; team acceptance remains
pending and this ADR stays Proposed.
Subsequent task-owner authorization covers the D01–D04 candidate refinements
below; it does not constitute formal team acceptance.

## Context

The current frontend is an App Router skeleton. The Issue #8 prototype mixes
reusable shell components with business screens and production imports from
backend test fixtures. It is a reference, not the implementation baseline.
Sprint 3 needs a small foundation that future feature issues can extend without
coupling shared UI to business data or widening the frontend Docker context.

## Proposed decision

Use Feature-based Modular Architecture with Layered Boundaries:

- `src/app`: the single App Router root, document layout, workspace route group
  and route composition. Move the existing root atomically; never keep two roots.
- `src/shared`: consumed shell components, UI primitives and navigation config.
  No imports from app, features or domain; no business data access.
- `src/features`: future feature-specific UI, behavior and data access. Create
  only when a feature is implemented. No app imports or private imports across
  features. Cross-feature public interfaces require explicit rationale.
- `src/domain`: future genuinely shared business concepts and pure logic.
  Local domain-to-domain dependencies are allowed. External packages, including
  Node.js runtime modules, are denied by default; no exceptions are currently
  approved. A future exception requires a real consumer, documented rationale
  and appropriate approval. App, feature and shared imports remain forbidden;
  no pure shared utility exception is currently approved.

Every production TS/TSX file under `frontend/src` must belong to exactly one of
these four top-level directories, including files with no imports. Tests live
under `frontend/tests`, outside production source: tests may import production
modules, but production modules may not import tests, mocks or fixtures. Reject
test and fixture source inside `src`. Only app and shared are needed for
Foundation; do not create empty feature or domain directories. Do not introduce
a module-boundary framework.

Production TS/TSX static imports, re-exports, dynamic imports, direct require
calls, conventional type-only imports/re-exports and TypeScript import type
expressions must use string literals. Reject computed specifiers, absolute paths
and file URLs. ESLint checks lexical relative paths and the configured `@/`
alias for layer direction, known ownership roots and forbidden dependencies.
Valid references to a layer directory may resolve to its `index.ts` module.
TypeScript graph verification checks resolved canonical local targets for
ownership and source containment, rejects unresolved/out-of-root/test edges and
detects cycles, including type-only edges.
The same checker must reject deliberate cyclic test graphs and accept acyclic
ones outside production source. Installed package internals and CSS-internal
imports are outside the TS graph; local CSS references are containment-checked
leaves. New custom loader forms require a policy/test update before use.

Root layout and route composition remain Server Components. Interactive shell
controls and active navigation use Client Components; server children are passed
through composition. The workspace layout owns the shell, not the document root.
The only navigation destination is the implemented home route. No authentication
or tenant context is implied. No API client or business contracts are introduced.

Adapt the legacy native dialog mobile-menu approach, with keyboard dismissal,
initial focus, focus restoration and desktop breakpoint handling. Validate actual
browser behavior separately from component tests. Retain no quota slot or fake
telemetry. Use semantic CSS tokens, Tailwind and Lucide; add Prettier and a
Node-20-compatible offline component test runner with Testing Library.

## Alternatives

- Keep all source under app: smallest migration, but mixes routing with reusable
  infrastructure and leaves no enforced feature boundary.
- Reuse the legacy branch wholesale: rejected because business scope, fixtures,
  configuration and historical documentation do not match current contracts.
- Full Clean Architecture, Feature-Sliced Design or micro-frontends: rejected
  because their extra layers and runtime boundaries have no current consumer.

## Consequences and verification

The migration changes module paths and tooling, not backend interfaces or data.
Keep Next.js and eslint-config-next pinned at 16.4.5 under ADR-014. Keep the
frontend-only Docker context and all backend CI gates. Verify lockfile install,
lint, typecheck, formatting, offline component tests, negative boundary checks,
production build, Docker build and runtime, Compose config and browser behavior.
Document implemented, verified and planned states in the existing architecture
document. Business acceptance remains with its own issues.

Rollback is a normal revert of the candidate commits; no data migration, history
rewrite or change to the legacy branch is needed. This proposal does not record
team acceptance and must not be treated as an Accepted ADR.

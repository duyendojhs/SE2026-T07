# Findings UI candidate (#52)

Status: frontend candidate verified with synthetic data. Real integration is pending [#142](https://github.com/duyendojhs/SE2026-T07/issues/142).

The browser REST adapter requires `NEXT_PUBLIC_FINDINGS_API_ORIGIN` at build or dev startup. Set it to the backend origin (for local Compose, `http://localhost:8000`). Requests include session cookies and use `/api/v1/me` to obtain the tenant slug. The frontend does not store a token or select a tenant from a hard-coded value. The backend must allow the frontend origin with credentials; production host and cookie settings require deployment verification.

The current `frontend/Dockerfile` runs `npm run build` without this build argument, and `compose.yml` does not pass it to the web build. The Compose web image therefore has no configured Findings API origin. Supplying the variable only to the running container cannot repair an already built browser bundle. A Docker/Compose change needs a separate deployment decision covering public origin, cookie/CORS topology, and build arguments; it is pending and is not part of this candidate.

The current API supplies list/detail/acknowledge fields, evidence, metrics, and evidence links. `action`, `falsification`, and `scope` are **proposed** additive fields in #142. The UI shows an unavailable message when action or falsification is missing or null. It never reconstructs either from rule IDs. Only API-supplied GitHub PR/issue URLs are shown as links.

## Synthetic browser environment

From `frontend/`, start the isolated mock API in one terminal:

```sh
node tests/findings/mock-server.mjs
```

It listens on `127.0.0.1:8787` and serves synthetic data only. In another terminal, start the frontend with `NEXT_PUBLIC_FINDINGS_API_ORIGIN=http://localhost:8787` and run `npm run dev`. Open `http://localhost:3000/findings`.

The test-only `POST http://localhost:8787/__scenario?name=SCENARIO` switches among `populated`, `empty`, `long`, `zero-null`, `viewer`, `member`, `unauthorized`, `forbidden`, `missing`, `malformed`, `slow`, `network`, `server-error`, `ack-fail`, and `ack-forbidden`. It resets acknowledgement state. `zero-null` deliberately includes a non-firing stale-issue value to test unavailable versus zero presentation; normal fixtures satisfy their versioned rule conditions. Stop both processes with Ctrl+C. The server and fixtures live under `frontend/tests`; they are not imported by `frontend/src` or copied into the production Docker runner.

For an isolated production-bundle check, start the synthetic server, then from `frontend/` set `NEXT_PUBLIC_FINDINGS_API_ORIGIN=http://localhost:8787` **before** `npm run build`. Run `npm run start`, open `/findings`, and inspect the browser Network panel: `/api/v1/me` and `/api/v1/tenants/synthetic-team/findings` must go to `localhost:8787` and return synthetic responses. An HTTP 200 for the page alone does not verify API connectivity. Rebuild after changing the public origin; never use this synthetic origin for a real deployment.

All mock sessions, findings, repository names, and responses are synthetic. These checks do not prove production OAuth, cookies, tenant isolation, rule persistence, or evidence provenance. Full real-backend acceptance awaits #142.

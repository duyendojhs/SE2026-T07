# Findings UI candidate (#52)

Status: frontend candidate verified with synthetic data. Real integration is pending [#142](https://github.com/duyendojhs/SE2026-T07/issues/142).

The browser REST adapter requires `NEXT_PUBLIC_FINDINGS_API_ORIGIN` at build or dev startup. Set it to the backend origin (for local Compose, `http://localhost:8000`). Requests include session cookies and use `/api/v1/me` to obtain the tenant slug. The frontend does not store a token or select a tenant from a hard-coded value. The backend must allow the frontend origin with credentials; production host and cookie settings require deployment verification.

The current API supplies list/detail/acknowledge fields, evidence, metrics, and evidence links. `action`, `falsification`, and `scope` are **proposed** additive fields in #142. The UI shows an unavailable message when action or falsification is missing or null. It never reconstructs either from rule IDs. Only API-supplied GitHub PR/issue URLs are shown as links.

## Synthetic browser environment

From `frontend/`, start the isolated mock API in one terminal:

```sh
node tests/findings/mock-server.mjs
```

It listens on `127.0.0.1:8787` and serves synthetic data only. In another terminal, start the frontend with `NEXT_PUBLIC_FINDINGS_API_ORIGIN=http://localhost:8787` and run `npm run dev`. Open `http://localhost:3000/findings`.

The test-only `POST http://localhost:8787/__scenario?name=SCENARIO` switches among `populated`, `empty`, `long`, `viewer`, `member`, `unauthorized`, `forbidden`, `missing`, `malformed`, `slow`, `network`, `server-error`, `ack-fail`, and `ack-forbidden`. It resets acknowledgement state. Stop both processes with Ctrl+C. The server and fixtures live under `frontend/tests`; they are not imported by `frontend/src` or copied into the production Docker runner.

All mock sessions, findings, repository names, and responses are synthetic. These checks do not prove production OAuth, cookies, tenant isolation, rule persistence, or evidence provenance. Full real-backend acceptance awaits #142.

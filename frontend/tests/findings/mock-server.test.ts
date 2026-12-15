import { spawn, type ChildProcess } from "node:child_process";
import { resolve } from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";

const origin = "http://127.0.0.1:8787";
const path = `${origin}/api/v1/tenants/synthetic-team/findings`;
const id = "11111111-1111-4111-8111-111111111111";
let server: ChildProcess;
const rows = async (query = "") =>
  (await (await fetch(`${path}${query}`)).json()) as Array<{
    id: string;
    status: string;
    priority_score: number;
  }>;
const scenario = async (name: string) => {
  await fetch(`${origin}/__scenario?name=${name}`, { method: "POST" });
};

beforeAll(async () => {
  server = spawn(
    process.execPath,
    [resolve(process.cwd(), "tests/findings/mock-server.mjs")],
    { stdio: "ignore" },
  );
  for (let attempt = 0; attempt < 30; attempt++) {
    try {
      if ((await fetch(`${origin}/api/v1/me`)).ok) return;
    } catch {
      /* startup */
    }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error("Synthetic server did not start");
});
afterAll(() => server?.kill());

describe("synthetic HTTP lifecycle", () => {
  it("keeps list, detail, filters, reload and repeated acknowledgement consistent", async () => {
    await scenario("populated");
    expect((await rows()).map((row) => row.priority_score)).toEqual([60, 55]);
    expect((await rows("?status=open")).map((row) => row.id)).toContain(id);
    expect((await fetch(`${path}/${id}`)).status).toBe(200);
    for (let attempt = 0; attempt < 2; attempt++) {
      const response = await fetch(`${path}/${id}/acknowledge`, {
        method: "POST",
      });
      expect((await response.json()).status).toBe("acknowledged");
    }
    expect((await rows()).find((row) => row.id === id)?.status).toBe(
      "acknowledged",
    );
    expect((await rows("?status=open")).some((row) => row.id === id)).toBe(
      false,
    );
    expect((await rows("?status=acknowledged")).map((row) => row.id)).toEqual([
      id,
    ]);
    expect((await (await fetch(`${path}/${id}`)).json()).status).toBe(
      "acknowledged",
    );
    await scenario("populated");
    expect((await rows()).find((row) => row.id === id)?.status).toBe("open");
  });
  it("does not change state after failed acknowledgement and enforces methods", async () => {
    await scenario("ack-fail");
    expect(
      (await fetch(`${path}/${id}/acknowledge`, { method: "POST" })).status,
    ).toBe(503);
    expect((await rows()).find((row) => row.id === id)?.status).toBe("open");
    expect((await fetch(`${path}/${id}/acknowledge`)).status).toBe(405);
    expect((await fetch(`${path}/${id}`, { method: "POST" })).status).toBe(405);
  });
});

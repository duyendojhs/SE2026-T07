import { cp, mkdir, access } from "node:fs/promises";
import { constants } from "node:fs";
import { join, resolve } from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";

const frontendRoot = resolve(fileURLToPath(new URL("..", import.meta.url)));
const standaloneRoot = join(frontendRoot, ".next", "standalone");

await mkdir(join(standaloneRoot, ".next", "static"), { recursive: true });
await cp(
  join(frontendRoot, ".next", "static"),
  join(standaloneRoot, ".next", "static"),
  { recursive: true },
);

const publicRoot = join(frontendRoot, "public");
try {
  await access(publicRoot, constants.F_OK);
  await cp(join(frontendRoot, "public"), join(standaloneRoot, "public"), {
    recursive: true,
  });
} catch (error) {
  if (error?.code !== "ENOENT") throw error;
}

const server = spawn(process.execPath, [join(standaloneRoot, "server.js")], {
  cwd: standaloneRoot,
  env: {
    ...process.env,
    HOSTNAME: "127.0.0.1",
    PORT: process.env.PORT ?? "4173",
    NODE_ENV: "production",
  },
  stdio: "inherit",
});

let stopping = false;
function stop(signal) {
  if (stopping) return;
  stopping = true;
  server.kill(signal);
}

process.on("SIGINT", () => stop("SIGINT"));
process.on("SIGTERM", () => stop("SIGTERM"));
process.on("exit", () => stop("SIGTERM"));

server.on("error", (error) => {
  console.error("Standalone server failed to start:", error);
  process.exitCode = 1;
});
server.on("exit", (code, signal) => {
  if (!stopping && code !== 0) {
    console.error(`Standalone server exited with ${code ?? signal}`);
    process.exitCode = 1;
  }
  process.exit();
});

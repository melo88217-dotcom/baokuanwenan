const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");
const { spawn } = require("node:child_process");

const root = path.resolve(__dirname, "..");
const frontendDir = path.join(root, "frontend");
const backendDir = path.join(root, "backend");
const env = loadEnv(path.join(root, ".env.development"));

const frontendPort = numberEnv("FRONTEND_PORT");
const backendPort = numberEnv("BACKEND_PORT");
const frontendHost = env.FRONTEND_HOST || "127.0.0.1";
const backendHost = env.BACKEND_HOST || "127.0.0.1";
const backendUrl = env.VITE_BACKEND_URL || `http://localhost:${backendPort}`;

let backendProcess;
let frontendProcess;
let shuttingDown = false;

main().catch((error) => {
  console.error(`[dev:safe] ${error.message}`);
  process.exit(1);
});

async function main() {
  requireFile(path.join(frontendDir, "package.json"), "Missing frontend/package.json.");
  requireFile(path.join(backendDir, "app", "main.py"), "Missing backend/app/main.py.");

  await assertPortFree(frontendPort, "frontend");
  await assertPortFree(backendPort, "backend");

  console.log(`[dev:safe] Project: ${root}`);
  console.log(`[dev:safe] Frontend: http://localhost:${frontendPort}`);
  console.log(`[dev:safe] Backend:  http://localhost:${backendPort}`);

  backendProcess = spawnPython([
    "-m",
    "uvicorn",
    "app.main:app",
    "--host",
    backendHost,
    "--port",
    String(backendPort)
  ], backendDir);

  frontendProcess = spawnCommand(
    "npm",
    ["run", "dev", "--", "--host", frontendHost, "--port", String(frontendPort), "--strictPort"],
    frontendDir,
    {
      ...process.env,
      ...env,
      VITE_BACKEND_URL: backendUrl,
      VITE_API_BASE_URL: env.VITE_API_BASE_URL || "/api"
    }
  );

  process.on("SIGINT", shutdown);
  process.on("SIGTERM", shutdown);
}

function loadEnv(file) {
  if (!fs.existsSync(file)) {
    throw new Error("Missing .env.development. Allocate ports in Local Project Launcher first.");
  }

  const result = {};
  for (const rawLine of fs.readFileSync(file, "utf8").split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line || line.startsWith("#") || !line.includes("=")) continue;
    const index = line.indexOf("=");
    const key = line.slice(0, index).trim();
    const value = line.slice(index + 1).trim().replace(/^["']|["']$/g, "");
    result[key] = value;
  }
  return result;
}

function numberEnv(key) {
  const value = Number(env[key]);
  if (!Number.isInteger(value) || value <= 0) {
    throw new Error(`Invalid ${key} in .env.development.`);
  }
  return value;
}

function requireFile(file, message) {
  if (!fs.existsSync(file)) {
    throw new Error(message);
  }
}

function assertPortFree(port, label) {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", () => {
      reject(new Error(`${label} port ${port} is already in use. Fix the conflict in Local Project Launcher.`));
    });
    server.once("listening", () => {
      server.close(() => resolve());
    });
    server.listen(port, "127.0.0.1");
  });
}

function spawnPython(args, cwd) {
  const command = process.platform === "win32" ? "python" : "python3";
  return spawnCommand(command, args, cwd, {
    ...process.env,
    ...env
  });
}

function spawnCommand(command, args, cwd, childEnv) {
  const child = spawn(command, args, {
    cwd,
    env: childEnv,
    stdio: "inherit",
    shell: process.platform === "win32"
  });

  child.on("exit", (code) => {
    if (!shuttingDown && code && code !== 0) {
      console.error(`[dev:safe] ${command} exited with code ${code}.`);
    }
  });

  return child;
}

function shutdown() {
  shuttingDown = true;
  if (frontendProcess && !frontendProcess.killed) {
    frontendProcess.kill();
  }
  if (backendProcess && !backendProcess.killed) {
    backendProcess.kill();
  }
}

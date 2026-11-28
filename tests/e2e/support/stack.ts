import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { delimiter, join, resolve } from "node:path";

export const REPO_ROOT = resolve(__dirname, "..", "..", "..");
const BACKEND_DIR = join(REPO_ROOT, "backend");
const FRONTEND_DIR = join(REPO_ROOT, "frontend");
const PYTHON_EXE = join(BACKEND_DIR, ".venv", "Scripts", "python.exe");
const VITE_BIN = join(FRONTEND_DIR, "node_modules", "vite", "bin", "vite.js");

async function assertPortFree(port: number): Promise<void> {
  await new Promise<void>((resolvePromise, rejectPromise) => {
    const server = createServer();
    server.once("error", () => {
      rejectPromise(
        new Error(
          `Port ${port} is already occupied. Stop running servers so E2E uses an isolated TEST_DATA_DIR.`,
        ),
      );
    });
    server.once("listening", () => {
      server.close(() => {
        resolvePromise();
      });
    });
    server.listen(port, "127.0.0.1");
  });
}

async function waitForUrl(url: string, timeoutMs = 30_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(url);
      if (response.ok) {
        return;
      }
    } catch {
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`Timed out waiting for ${url}`);
}

async function waitForUrlDown(url: string, timeoutMs = 15_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      await fetch(url);
    } catch {
      return;
    }
    await new Promise((r) => setTimeout(r, 150));
  }
}

function killProcessTree(proc: ChildProcess | null): void {
  if (!proc || proc.pid === undefined) {
    return;
  }
  if (process.platform === "win32") {
    try {
      execFileSync("taskkill", ["/F", "/T", "/PID", String(proc.pid)], { stdio: "ignore" });
    } catch {
    }
  } else {
    proc.kill("SIGKILL");
  }
}

export class E2EStack {
  readonly dataDir: string;
  readonly stateFile: string;
  readonly mediaDir: string;
  private backendProc: ChildProcess | null = null;
  private frontendProc: ChildProcess | null = null;

  constructor() {
    this.dataDir = mkdtempSync(join(tmpdir(), "postcode-e2e-"));
    this.stateFile = join(this.dataDir, "demo-state.json");
    this.mediaDir = join(this.dataDir, "media");
  }

  private backendEnv(): NodeJS.ProcessEnv {
    return {
      ...process.env,
      PYTHONPATH: [BACKEND_DIR, join(BACKEND_DIR, "tests", "fixtures")].join(delimiter),
      TEST_DATA_DIR: this.dataDir,
      DATA_DIR: this.dataDir,
      STATE_FILE: this.stateFile,
      MEDIA_DIR: this.mediaDir,
      DEMO_MODE: "true",
        BACKEND_HOST: "127.0.0.1",
      BACKEND_PORT: "8000",
      FRONTEND_ORIGIN: "http://127.0.0.1:5173",
      PYTHONIOENCODING: "utf-8",
    };
  }

  async start(): Promise<void> {
    await assertPortFree(8000);
    await assertPortFree(5173);

    execFileSync(
      PYTHON_EXE,
      ["-m", "legacy_seed", "--seed", "20261125", "--as-of", "2026-11-25T09:00:00Z"],
      {
        cwd: BACKEND_DIR,
        env: this.backendEnv(),
        stdio: "pipe",
      },
    );

    await this.startBackend();

    this.frontendProc = spawn(
      process.execPath,
      [VITE_BIN, "--host", "127.0.0.1", "--port", "5173", "--strictPort"],
      {
        cwd: FRONTEND_DIR,
        env: {
          ...process.env,
          VITE_FRONTEND_HOST: "127.0.0.1",
          VITE_FRONTEND_PORT: "5173",
          VITE_BACKEND_TARGET: "http://127.0.0.1:8000",
          VITE_LEGACY_TEST_FIXTURE: "true",
        },
        stdio: "pipe",
      },
    );

    await waitForUrl("http://127.0.0.1:5173");
  }

  async startPrimary(archive = "data/synthetic/heat-operations-demo.zip"): Promise<void> {
    const backendPort = Number(process.env.E2E_BACKEND_PORT ?? "8000");
    const frontendPort = Number(process.env.E2E_FRONTEND_PORT ?? "5173");
    await assertPortFree(backendPort);
    await assertPortFree(frontendPort);
    let logs = "";
    const launcher = spawn(
      "pwsh",
      ["-NoProfile", "-File", "scripts/dev.ps1", "-DataDir", this.dataDir, "-Archive", archive,
        "-BackendPort", String(backendPort), "-FrontendPort", String(frontendPort)],
      { cwd: REPO_ROOT, env: { ...process.env, OMP_NUM_THREADS: "2" }, stdio: "pipe" },
    );
    this.frontendProc = launcher;
    launcher.stdout?.on("data", (data: Buffer) => { logs = (logs + data.toString()).slice(-4000); });
    launcher.stderr?.on("data", (data: Buffer) => { logs = (logs + data.toString()).slice(-4000); });
    try {
      await Promise.race([
        waitForUrl(`http://127.0.0.1:${frontendPort}`, 60_000),
        new Promise<never>((_, reject) => {
          launcher.once("error", reject);
          launcher.once("exit", (code) => reject(new Error(`ML launcher exited ${code}\n${logs}`)));
        }),
      ]);
    } catch (error) {
      throw new Error(`ML launcher did not start:\n${logs}`, { cause: error });
    }
  }

  private async startBackend(): Promise<void> {
    this.backendProc = spawn(
      PYTHON_EXE,
      ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"],
      {
        cwd: BACKEND_DIR,
        env: this.backendEnv(),
        stdio: "pipe",
      },
    );
    await waitForUrl("http://127.0.0.1:8000/api/v1/health");
  }

  async restartBackend(): Promise<void> {
    killProcessTree(this.backendProc);
    this.backendProc = null;
    await waitForUrlDown("http://127.0.0.1:8000/api/v1/health");
    await this.startBackend();
  }

  async stop(): Promise<void> {
    killProcessTree(this.frontendProc);
    killProcessTree(this.backendProc);
    this.frontendProc = null;
    this.backendProc = null;
    rmSync(this.dataDir, { recursive: true, force: true });
  }
}

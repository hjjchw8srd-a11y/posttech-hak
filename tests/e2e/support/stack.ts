import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { randomBytes } from "node:crypto";
import { copyFileSync, mkdtempSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

export const REPO_ROOT = resolve(__dirname, "..", "..", "..");
const BACKEND_DIR = join(REPO_ROOT, "backend");
const FRONTEND_DIR = join(REPO_ROOT, "frontend");
export const PYTHON_EXE = process.env.POSTCODE_PYTHON ?? join(BACKEND_DIR, ".venv", "Scripts", "python.exe");
export const TEST_PASSWORD = randomBytes(24).toString("base64url");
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

async function waitForUrl(url: string, timeoutMs = 30_000, child?: ChildProcess): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (child && (child.exitCode !== null || child.signalCode !== null)) {
      throw new Error(`Server exited before ${url} became available (${child.exitCode ?? child.signalCode}).`);
    }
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

  constructor(
    private readonly options: {
      dataset?: boolean; backendPort?: number; frontendPort?: number; receiptDemo?: string;
    } = {},
  ) {
    this.dataDir = mkdtempSync(join(tmpdir(), "postcode-e2e-"));
    this.stateFile = join(this.dataDir, "demo-state.json");
    this.mediaDir = join(this.dataDir, "media");
  }

  private get backendPort() { return this.options.backendPort ?? Number(process.env.POSTCODE_E2E_BACKEND_PORT ?? 8000); }
  private get frontendPort() { return this.options.frontendPort ?? Number(process.env.POSTCODE_E2E_FRONTEND_PORT ?? 5173); }
  get origin() { return `http://127.0.0.1:${this.frontendPort}`; }
  private get backendOrigin() { return `http://127.0.0.1:${this.backendPort}`; }

  private backendEnv(): NodeJS.ProcessEnv {
    return {
      ...process.env,
      PYTHONPATH: BACKEND_DIR,
      TEST_DATA_DIR: this.dataDir,
      DATA_DIR: this.dataDir,
      STATE_FILE: this.stateFile,
      MEDIA_DIR: this.mediaDir,
      STORAGE_BACKEND: "json",
      AUTH_DATABASE_DSN: "",
      OPS_DATABASE_DSN: "",
      OPS_METADATA_DSN: "",
      DEMO_MODE: "true",
      ZONT_MODE: "demo",
      ZONT_TOKEN: "",
      ZONT_CLIENT: "",
      ZONT_NETWORK_ID: "",
      BACKEND_HOST: "127.0.0.1",
      BACKEND_PORT: String(this.backendPort),
      FRONTEND_ORIGIN: this.origin,
      ...(this.options.dataset ? { DATASET_INDEX: join(this.dataDir, "dataset-2.1.zip") } : {}),
      ...(this.options.receiptDemo ? {
        FORECAST_PYTHON: PYTHON_EXE,
        FORECAST_DEMO_FILE: join(this.options.receiptDemo, "forecasts.json"),
        FORECAST_FEATURES_DIR: join(this.options.receiptDemo, "features"),
      } : {}),
      OPS_METADATA_RUNTIME: "false",
      PYTHONIOENCODING: "utf-8",
    };
  }

  async start(): Promise<void> {
    await assertPortFree(this.backendPort);
    await assertPortFree(this.frontendPort);

    if (this.options.dataset) {
      const source = this.options.receiptDemo ? join(this.options.receiptDemo, "app")
        : process.env.POSTCODE_E2E_DATA_DIR ?? join(REPO_ROOT, "data");
      copyFileSync(join(source, "demo-state.json"), this.stateFile);
      copyFileSync(join(source, "dataset-2.1.zip"), join(this.dataDir, "dataset-2.1.zip"));
    } else execFileSync(
      PYTHON_EXE,
      ["-m", "app.seed", "--seed", "20261125", "--as-of", "2026-11-25T09:00:00Z"],
      {
        cwd: BACKEND_DIR,
        env: this.backendEnv(),
        stdio: "pipe",
      },
    );

    execFileSync(PYTHON_EXE, [join(REPO_ROOT, "tests", "e2e", "support", "seed_accounts.py")], {
      cwd: BACKEND_DIR,
      env: { ...this.backendEnv(), POSTCODE_TEST_PASSWORD: TEST_PASSWORD, OPS_METADATA_RUNTIME: "false" },
      stdio: "pipe",
    });
    await this.startBackend();

    this.frontendProc = spawn(
      process.execPath,
      [VITE_BIN, "--host", "127.0.0.1", "--port", String(this.frontendPort), "--strictPort"],
      {
        cwd: FRONTEND_DIR,
        env: {
          ...process.env,
          VITE_FRONTEND_HOST: "127.0.0.1",
          VITE_FRONTEND_PORT: String(this.frontendPort),
          VITE_BACKEND_TARGET: this.backendOrigin,
          VITE_API_BASE_URL: "/api/v1",
          AUTH_DATABASE_DSN: "",
          OPS_DATABASE_DSN: "",
          OPS_METADATA_DSN: "",
          ZONT_TOKEN: "",
          ZONT_CLIENT: "",
        },
        stdio: "pipe",
      },
    );
    this.frontendProc.stdout?.resume();
    this.frontendProc.stderr?.resume();

    await waitForUrl(this.origin);
  }

  private async startBackend(): Promise<void> {
    this.backendProc = spawn(
      PYTHON_EXE,
      ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(this.backendPort)],
      {
        cwd: BACKEND_DIR,
        env: this.backendEnv(),
        stdio: "pipe",
      },
    );
    this.backendProc.stdout?.resume();
    let startupLog = "";
    this.backendProc.stderr?.setEncoding("utf8").on("data", (chunk: string) => {
      startupLog = (startupLog + chunk).slice(-6000);
    });
    try {
      await waitForUrl(`${this.backendOrigin}/api/v1/health`, this.options.dataset ? 90_000 : 30_000, this.backendProc);
    } catch (error) {
      throw new Error(`${String(error)}\n${startupLog}`, { cause: error });
    }
  }

  async restartBackend(): Promise<void> {
    killProcessTree(this.backendProc);
    this.backendProc = null;
    await waitForUrlDown(`${this.backendOrigin}/api/v1/health`);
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

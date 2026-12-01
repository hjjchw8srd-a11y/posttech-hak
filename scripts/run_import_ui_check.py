import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx


def main():
    root = Path(__file__).resolve().parents[1]
    output = root / "outputs/postgres-import-2.1"
    node = shutil.which("node.exe") or shutil.which("node")
    environment = dict(
        os.environ,
        PYTHONPATH=str(root / "backend"),
        PYTHONUTF8="1",
        ZONT_SCHEDULER_ENABLED="false",
        FRONTEND_ORIGIN="http://127.0.0.1:15174",
        VITE_BACKEND_TARGET="http://127.0.0.1:18082",
    )
    processes = []
    try:
        with (
            (output / "ui-backend.log").open("w", encoding="utf-8") as backend_log,
            (output / "ui-frontend.log").open("w", encoding="utf-8") as frontend_log,
        ):
            processes.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        "app.main:app",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        "18082",
                    ],
                    cwd=root,
                    env=environment,
                    stdout=backend_log,
                    stderr=backend_log,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            )
            processes.append(
                subprocess.Popen(
                    [
                        node,
                        str(root / "frontend/node_modules/vite/bin/vite.js"),
                        "--host",
                        "127.0.0.1",
                        "--port",
                        "15174",
                        "--strictPort",
                    ],
                    cwd=root / "frontend",
                    env=environment,
                    stdout=frontend_log,
                    stderr=frontend_log,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            )
            for port, endpoint in [(18082, "/api/v1/health"), (15174, "/login")]:
                deadline = time.monotonic() + 60
                while time.monotonic() < deadline:
                    try:
                        if (
                            httpx.get(
                                f"http://127.0.0.1:{port}{endpoint}", timeout=1
                            ).status_code
                            == 200
                        ):
                            break
                    except httpx.RequestError:
                        pass
                    time.sleep(0.3)
                else:
                    raise RuntimeError(
                        "Не удалось запустить локальную проверку интерфейса."
                    )
            print("Проверочные серверы готовы; запускается Chrome.", flush=True)
            result = subprocess.run(
                [node, str(root / "scripts/check_import_ui.mjs")],
                cwd=root,
                env=environment,
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            return result.returncode
    finally:
        for process in processes:
            process.terminate()
        for process in processes:
            process.wait(timeout=15)


if __name__ == "__main__":
    raise SystemExit(main())

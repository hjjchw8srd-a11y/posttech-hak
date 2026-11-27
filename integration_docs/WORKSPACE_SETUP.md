# Workspace setup

Repository: `C:\Projects\PostTech-Integration`. Working branch: `integration/number1324`, based on the manually fetched `origin/main`. Local Git identity: `Number1324`. The operator confirmed that the remote personal branch did not exist.

| Source | Tip | Committed (MSK) | Author | Scope relative to main |
| --- | --- | --- | --- | --- |
| main | f2e91b05a70dde5e82e3ab48b9642e75b926f3c2 | 2026-11-26 00:17:46 | hjjchw8srd-a11y | Initial commit |
| alex017 | 934a51eee047129cec780dfe1bc76883aef02117 | 2026-11-27 01:10:09 | AlekseyNefedov017 | 316 paths. feat: finalize minimal frontend design with Russian Post branding |
| molget | 71dde5cd305bd3b4d96158eea50d2272a14759a4 | 2026-11-26 04:59:47 | Спирин Леонид Андреечич | 52 paths. Deliver monthly heat rankings, review cards and passport completeness for the demo |
| molget_test | dfd677fdaaf7dfcfa17ce229225f6ba0c57e4d7a | 2026-11-26 05:43:08 | Спирин Леонид Андреечич | 73 paths. Add heat norms, investment analysis and resource usage |

`molget_test` is one commit ahead of `molget` and contains its entire history. The two imports share one changed pathname, `README.md`. Application import `865f011` preserves the application README and 314 other paths, excluding the unrelated `h -u origin alex017` transcript. ML import `71df55d` preserves 72 original added paths and copies its README to [ML_README.md](../ML_README.md). The model and ZIPs are ordinary Git blobs. Model text files use LF as required by `.gitattributes`.

## Runtime and commands

Python 3.12.10 and Node.js 24.22.3 are local to the workspace under ignored `.venv/runtimes/` and `frontend/.venv/`. The application uses FastAPI, Pydantic, Uvicorn, React 19, TypeScript and Vite 7. Backend dependencies come from `backend/requirements.lock`. Root and frontend packages use their respective npm lockfiles. ML pins in the ML README are LightGBM 4.6.0, NumPy 2.2.6, pandas 2.2.3, scikit-learn 1.6.1 and SciPy 1.15.3. The backend uses a JSON UnitOfWork. The database migration plan is in `docs/DATABASE_MIGRATION_PLAN.md`.

From the repository root after setup:

```powershell
$nodeRoot = (Get-ChildItem frontend/.venv -Directory -Filter 'node-v24*' | Select-Object -First 1).FullName
$env:Path = "$nodeRoot;$env:Path"
$env:TEMP = (New-Item -ItemType Directory -Force .venv/tmp).FullName
$env:TMP = $env:TEMP
pwsh -File scripts/dev.ps1
```

The frontend listens on loopback port 5173 and proxies `/api` to Uvicorn on 8000. Defaults from `.env.example` support local demo mode. Relevant settings include `APP_ENV`, `DEMO_MODE`, `BACKEND_HOST`, `BACKEND_PORT`, `FRONTEND_ORIGIN`, `DATA_DIR`, `SESSION_COOKIE_NAME`, `SESSION_TTL_HOURS` and frontend `VITE_API_BASE_URL`. Backend also supports optional `STATE_FILE` and `MEDIA_DIR` overrides.

Use `scripts/bootstrap.ps1` on a host with Python 3.12 and Node 24 on PATH. With the workspace-local runtimes, the equivalent dependency commands are:

```powershell
& .\.venv\runtimes\python\tools\python.exe -m venv backend/.venv
$python = '.\backend\.venv\Scripts\python.exe'
& $python -m pip install --no-deps -r backend/requirements.lock
& $python -m pip install -c backend/requirements.lock lightgbm==4.6.0 numpy==2.2.6 pandas==2.2.3 scikit-learn==1.6.1 scipy==1.15.3
npm.cmd ci
npm.cmd --prefix frontend ci
```

For testing, use `scripts/check.ps1` and run ML checks separately with `backend/.venv/Scripts/python.exe -m pytest tests -q`. On Windows, the frontend API parity check compares bytes. Use LF for `frontend/src/shared/api/schema.d.ts` and a writable TEMP directory. An LF checkout matches the generated schema exactly.

## Local verification

- Dependency installation and `pip check` passed. Frontend lint, type checking, build, 44 unit tests and the Chromium acceptance test passed. Generated API types matched the committed blob byte for byte after checking with LF and a workspace-local TEMP directory.
- Direct HTTP smoke through the Vite proxy returned 200 for the frontend, health, demo login and the heat leaderboard. The leaderboard reported complete.
- LightGBM loaded and produced 12 finite smoke predictions. The card exporter produced 11,074 cards and 665 reviews from the bundled input. The offline ranking and one ML test failed on overlapping-interval validation. The other 36 ML tests passed. See [Integration map](INTEGRATION_MAP.md).
- Backend Ruff and all 97 backend tests passed on the completed environment. The initial run overlapped dependency installation and hit a transient TZif read error, which passed on isolated retry and full rerun.

# Integration plan

> Stage 6 supersedes the separate demo launcher and mode settings. Use `pwsh -NoProfile -File scripts/dev.ps1` for the unified application. Earlier stage sections are historical.

## 1. Use one source for a separate demo snapshot

Use `data/synthetic/data.zip` as the canonical source for a new opt-in heat demo. ML continues to consume the original archive. A staging importer would project the same records into a separate JSON snapshot using a dedicated `DATA_DIR` and `STATE_FILE`. The existing backend demo and its seed stay independent. No verified mapping exists between the two networks.

1. Validate the source archive and schema, uniqueness, foreign keys and authoritative data coverage. Persist source archive checksum, dataset namespace, source IDs, types and relationships in a versioned import manifest. Once approved, derive a UUIDv5 for each *new* record from the dataset namespace, entity type and exact source ID, checking one-to-one uniqueness. Use the same mapping for every foreign key. This is a representation of source identity. Mapping to an existing backend UUID requires authoritative external evidence.
2. Project regions → settlements → branches → meters → readings. Resolve resource `heat` with unit `gcal`. The first native subset should contain individual heating-only meters. Keep the remaining scopes in source provenance. The backend sums meters per branch/resource and cannot represent shared-building allocation or mixed heat/DHW scope directly. In the primary archive 1,036 meters qualify by scope and 563 fall outside it. There are 37,702 numeric readings and 630 reported gaps for eligible meters. Omit absent readings from native records, retain gap status in the manifest and recover intervals from adjacent valid readings. Preserve cumulative values and apply multiplier 1. The source only records that meters were installed before 2023. Agree on a distinct opening-balance convention if required by the native schema. Keep the first actual reading distinct from synthetic installation metadata.
3. The current `BranchRecord` and snapshot validator require a unique six-digit postal code, positive area, positive floors and weekly hours. The archive lacks postal codes and authoritative time-zone assignments and contains missing area/floors/schedules. Only 366 of the 1,036 scope-eligible branches have all three observed area/floors/schedule fields. **A lossless native snapshot is blocked** pending approved postal codes and time zones plus a reviewed suitable subset, or an explicit schema change. Keep optional ML passport and weather fields in the source adapter. Establish semantic branch type, schedule and time-zone mapping with evidence. Return a dry-run rejection manifest for unsupported records and dependent rows.
4. Preserve local calendar dates. Convert date-only reading and tariff boundaries to branch-local midnight, then store the corresponding UTC instant. Treat periods as [start, end) and retain the source dates. Preserve contracts, payment scheme, fixed part and variable rate in provenance. Translate a branch/resource tariff to `TariffRecord` only when it faithfully represents the billing semantics. For two-part contracts the variable rate may support incremental excess pricing. Native total-cost analytics would omit the fixed fee, so do not project those as complete native tariffs. Keep unresolved pricing unavailable. Never infer allocation, zero consumption or a rate from a missing observation. Verify reconstructed deltas and tariff boundaries against the source, including gaps and rate changes.
5. Build typed records from `backend/app/domain/common.py` and use `backend/app/storage/validator.py::validate_snapshot_for_write` for validation and encoded size. Check the 25 MiB cap in `backend/app/storage/json_uow.py`. Publish an approved candidate only through `JsonUnitOfWork.write_initial_snapshot(allow_overwrite=False)`, and re-open the new snapshot with the same codec and validator. Dry-run and publication must reject dangling links and conflicts and report rejected counts. Compare against the unchanged source. Leave active state, seed and backup files untouched.

## 2. Add forecasts behind UnitOfWork after approval

| Proposed file | Responsibility |
| --- | --- |
| `backend/app/services/resource_adapters.py` | Define `prepare_batch` and `predict_batch` with typed input and output. Register adapters by resource code. |
| `backend/app/services/heat_resource_adapter.py` | Use the validated source and identity manifest, preserve frozen preprocessing and call `heat_norm.score_bundle` once per batch. Use the artifact checksum and preprocessing revision as model identity. Return unavailable status for missing coverage or invalid inputs. |
| `backend/app/services/forecasts.py` and `backend/app/forecasts/__main__.py` | Internal refresh service and explicit local CLI. Read a source snapshot, build features and infer outside the write lock. Resolve excess and tariffs separately. Publish results under `transaction(expected_revision=source_revision)`. Retry from a new snapshot on stale revision. |
| `backend/app/domain/common.py`, `backend/app/domain/repository.py` | Define forecast records, a ForecastRepository protocol and its transaction accessor. Key by branch UUID, resource, source interval identity, bounds and model version. Store the input provenance and a fingerprint of the actual inference inputs. |
| `backend/app/repositories/__init__.py`, `backend/app/repositories/json_repositories.py`, `backend/app/storage/json_uow.py`, `backend/app/storage/codec.py`, `backend/app/storage/validator.py` | Add typed forecasts to mutable and persisted snapshots, idempotent upsert, revision checks, codec and validation. Plan explicit schema compatibility. Current v1 decode expects an exact collection set. An older snapshot must still read with an empty forecast collection. |
| `backend/app/forecast_import/` | Proposed offline validator and isolated snapshot staging tool for the source archive and identity manifest. |

Result fields are `branch_id`, `resource`, `period_start`, `period_end`, `unit`, `actual`, `forecast`, `alert_threshold`, `excess`, `tariff`, `excess_cost`, `currency`, `forecast_status`, `anomaly_status` and `model_version`. Retain source interval ID, source digest and input fingerprint internally. Use decimal strings for persisted quantities and null for unavailable values. Units are Gcal for heat, kWh for electricity and m³ for water and gas. Forecast states are `available`, `insufficient_data`, `unsupported` and `failed`. Anomaly states are `normal`, `above_threshold` and `unknown`. Excess = max(actual − forecast, 0) when both are available. An anomaly additionally requires actual > threshold. Price excess only using a verified effective marginal rate with known period semantics.

Start with the heat adapter. Electricity, water and gas can each supply independent preprocessing, coverage rules, units and artifacts. Until an adapter exists, return `unsupported`. Retain the existing online leaderboard and exports, Frontend and public API during this stage. Any authorized forecast endpoint or model-based ranking metric requires a separate design decision.

Acceptance checks: identity collision and dangling-FK rejection, period and time-zone round trips, reading gap and meter scope cases, tariff changes and unmapped pricing, forecast parity against direct `score_bundle` calls, unchanged training split, unchanged-input reruns without duplicate rows or revision churn, stale-revision rejection, decoding v1 snapshots, and unchanged leaderboard regression tests.

## Stage 3 delivery and local commands

Run from the repository root using the existing venv and staged archive. Choose a fresh state filename for import.

```powershell
$env:PYTHONPATH = "backend"
$python = ".\backend\.venv\Scripts\python.exe"
New-Item -ItemType Directory -Force .venv/ml-demo | Out-Null
& $python -m app.forecasts --state-file .venv/ml-demo/state.json import --archive data/synthetic/data.zip --created-at 2026-11-27T00:00:00Z
& $python -m app.forecasts --state-file .venv/ml-demo/state.json refresh --resource heat
```

The import refuses an existing state or backup. The CLI refuses the configured active state and the default active path and their backups. Omitting `--created-at` records the current UTC creation time. Supplying it makes the imported snapshot reproducible at the same runtime and archive bytes. `--bundle` defaults to `heat_results/heat_norm`. A repeated refresh with the same fingerprint performs no write. A new fingerprint is calculated before inference, checked again after inference, and published as one batch using the existing revision-checked UnitOfWork and atomic JSON replace. The codec checks forecast identity, source interval coverage, result consistency and payload integrity. The v1 codec path retains existing seed and leaderboard behavior.

Implemented paths are `backend/app/forecast_import/__init__.py`, `backend/app/forecasts/__main__.py`, `backend/app/services/{resource_adapters,heat_resource_adapter,forecasts}.py`, `backend/app/domain/forecasts.py` and `backend/app/storage/forecast_codec.py`. Forecast repository writes are exposed through `UnitOfWorkTransaction.forecasts`. Integration acceptance is covered by `backend/tests/test_forecast_integration.py`.

The remaining native-data decision is to obtain authoritative required fields or agree on a schema that represents their absence, then implement a reviewed projection into the application registry. Public API and Frontend work require a separate decision.

### Verified local result

- Staging imported 2,000 source branches, 1,599 meters, 59,163 readings, 2,000 contracts, 5,002 tariffs, 56,586 intervals, 100 locations and 109,600 daily weather rows. Native application branch count is zero.
- The 2025 batch contains 18,855 results. There are 11,074 available forecasts, 1,143 with insufficient data and 6,638 with incompatible scope. The published snapshot is 16,203,436 bytes, within the existing 25 MiB limit.
- The second refresh preserved the revision and bytes. An absent adapter publishes no rows. A changed model fingerprint hides prior results, and a failed adapter or partial or duplicate batch leaves the published file intact. The source ZIP, original demo state and original backup retained their hashes.
- Ruff, all 97 backend regression tests, all 37 ML regression tests and the three new integration tests passed. The existing v1 snapshot also round-tripped byte for byte through the updated codec.

## Stage 4. Prepare and serve the ML demo

Use the repository-root PowerShell command with the existing backend and ML dependencies:

```powershell
pwsh -NoProfile -File scripts/ml-demo.ps1
```

Add `-PrepareOnly` to create or refresh the snapshots without starting Uvicorn. The script prepares `.ml-demo/ml-state.json` from the existing source archive and an independent `.ml-demo/auth/demo-state.json` from the unchanged seed. Existing files are reused. The default endpoint is `http://127.0.0.1:8000/api/v1`. `BACKEND_PORT` can select a different loopback port.

To run Uvicorn manually, set `DEMO_MODE=true`, `ML_DEMO_MODE=true`, `ML_DEMO_STATE_FILE` to the prepared ML state and `STATE_FILE` to the separate demo login snapshot. `ML_DEMO_BUNDLE_DIR` defaults to the checked-in heat model bundle. The regular application uses its normal configuration with `ML_DEMO_MODE=false`.

Use `GET /auth/demo-users` and `POST /auth/demo-session` with the configured Origin and a cookie session. Then read `/ml-demo/branches`, `/branches/{branch_id}/resource-forecasts?resource=heat&from=2025-03-01&to=2025-04-01` and `/leaderboard/ml?month=2025-03`. The optional ranking query `metric=ml_excess_cost` is explicit. The ML leaderboard has its own response with nullable postal code. The existing leaderboard and exports keep their response schemas.

Verified over loopback HTTP: all 2,000 distinct ML branches were paged, the existing registry had 64 branches, and a regional account saw 72 branches in Yaroslavl Region. Anonymous registry read returned 401, cross-region forecast access returned 404, and a registry PATCH returned 405. In March 2025, OPS-1285 had actual 3.852 Gcal, forecast 1.303520360572225 Gcal, threshold 1.3869689406859418 Gcal and excess cost 6207.97 RUB. It ranked first among 24 entries. The source archive, original Backend state and served ML snapshot retained their hashes. The next stage is UI consumption of these endpoints.
Regression checks passed: 103 Backend tests, 37 ML tests, Ruff, and generated API type parity. The normative OpenAPI operations and schemas already present before this stage are unchanged.

## Stage 5. Run the full site

From the project root with the existing Python, Node 24 and pinned dependencies:

```powershell
pwsh -NoProfile -File scripts/ml-demo.ps1
```

Open `http://127.0.0.1:5173` and select the network manager or administrator demo role to see the full registry. Choose **ML-реестр** or **ML-лидерборд** in the sidebar. The same command prepares the archive snapshot, creates an isolated demo login state, and starts both services through `scripts/dev.ps1`. Ctrl+C stops both services. `-PrepareOnly` and `-BackendOnly` retain preparation-only and API-only workflows. `-DemoDataDir` selects a separate runtime directory when needed. Use `pwsh -NoProfile -File scripts/dev.ps1` for the standard site.

The ML ranking shows priced exceedances for one selected calendar month. Its historical months and geographic filters come from the API. Regions remain constrained by server authorization. Heat is the sole supported ML resource. Electricity, water and gas display the API's unsupported status.

Acceptance passed in Chromium for both the standard application and the ML launcher. The ML test selected March 2025, opened OPS-1285 from the live ranking, verified 3.852 Gcal actual, 1.30352 Gcal displayed forecast and RUB 6207.97 against the real API, then verified unsupported resources and an inapplicable heat forecast. No unexpected browser console errors, page exceptions or HTTP 5xx responses were observed. Frontend lint, typecheck, build, API type parity and 46 unit tests passed, as did 103 Backend tests, 37 ML tests and the PowerShell launcher regression.

## Stage 6. Unified startup and data limits

From the repository root:

```powershell
pwsh -NoProfile -File scripts/dev.ps1
```

Open `http://127.0.0.1:5173`. Setup on a fresh checkout uses `scripts/bootstrap.ps1`, including the existing pinned ML dependencies. The launcher imports and validates the archive into `.app-data/demo-state.json`, creates deterministic demo account scopes, refreshes the existing LightGBM batch and starts Uvicorn and Vite. `-PrepareOnly` prepares the state, `-BackendOnly` runs the API, and `-DataDir` selects another runtime directory. Previously generated legacy backups are left in place and the launcher does not select them. The production seed module and the separate ML launcher were retired. The legacy generator and its fixtures remain available to automated tests.

The default snapshot contains 2,000 source branches and five demo roles. All 18,855 heat interval results, including 11,074 available forecasts, compare equal to the previous isolated ML snapshot. The public payload, source identifiers, historical dates, model files and algorithms are unchanged. Heat forecast selection uses the saved historical periods. Unknown passport fields, absent readings and undefined prices remain null. The UI keeps unsupported resources explicit. Maintenance history, visitor-based metrics, unsupported historical export formats and registry edits require their own valid sources and write workflows.

Verification: 103 Backend tests, 46 Frontend unit tests, 37 ML tests, Ruff, lint, typecheck, build, OpenAPI type parity and the launcher regression passed. Two Chromium journeys passed, covering the unified application and the legacy regression fixture. The unified browser test verified the 2,000-branch registry, OPS-1285 in March 2025, original readings and tariffs, peer ranking, CSV download, missing maintenance data and administrative read access.

## Stage 7. Run source analytics

From the repository root, run `pwsh -NoProfile -File scripts/dev.ps1` and open `http://127.0.0.1:5173`. The network manager demo role can inspect the full registry. Use Analytics to select a resource, month, region, settlement or individual office. Reports reuse the archive and existing export renderers. The browser acceptance suite covers the unified app and the separate regression fixture through `npm run test:e2e` in `frontend`.

Further coverage requires authoritative inputs by branch, resource and period.

| Missing feature or coverage | Required inputs |
| --- | --- |
| Electricity, water and gas analytics | Resource and unit per meter, branch or validated allocation, reading date and value or measured period volume, and quality flags. Separate billing additionally needs a rate and its validity interval and fee structure. Resource models can be added independently after observations are available. |
| Heat totals for shared, mixed, incomplete and rent-inclusive periods | Meter/accounting boundary and branch allocation, separation of heating from other uses, boundary readings or contractual allocation, applicable tariff transitions, and independently itemized heat charges. |
| Per-visitor metrics and full branch passports | Actual visitor counts by reporting period, verified postal code and time zone for each branch, and equipment, photos and documents where relevant. |
| Maintenance and operational export | Equipment records, maintenance schedules and rules, work orders, assignees, dates, statuses and work history linked to the source branch. |
| Verified savings and payback | Installed measures, dates and costs, and comparable, weather-adjusted before/after observations with valid rates. |
| Registry editing and import | Validated write storage and audit, controlled links to source IDs, and forecast invalidation and refresh after input changes. |

Verification covered 104 Backend tests, 37 ML tests, 46 Frontend unit tests, Ruff, Frontend lint, typecheck, production build and generated API type parity. Both Chromium journeys passed. The unified journey covered all primary navigation pages, source and forecast values for OPS-1285, region and office filters, exports and demo authorization. It reported no unexpected console errors or HTTP 5xx responses.

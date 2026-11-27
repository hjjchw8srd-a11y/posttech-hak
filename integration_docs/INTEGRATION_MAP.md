# Integration map

> Stage 6 supersedes the separate demo launcher and mode settings. Use `pwsh -NoProfile -File scripts/dev.ps1` for the unified application. Earlier stage sections are historical.

## Existing data paths

| Stage | Entry point | Inputs and outputs |
| --- | --- | --- |
| ML source | `data/synthetic/data.zip`, `heat_features.table`, `tools/energy_dataset/` | The archive's `public/` has locations, branches, meters, readings, contracts, tariffs, daily weather and derived heat intervals. `raw_import/` and `evaluation/` are outside the runtime input. |
| Backend source | `backend/app/seed/generator.py`, `backend/app/seed/config.py`, `backend/app/config.py` | Separate synthetic topology and calendar. `DATA_DIR` and `STATE_FILE` select a JSON snapshot. The inspected existing snapshot was `.venv/smoke-data/demo-state.json`, seed 20261125 as of 2026-11-25. |
| Heat preprocessing | `heat_features.prepare` → `tune_heat.make_split` → `heat_norm.enrich` / `periods` | Select individually comparable heating-only intervals, estimate heated area when eligible, and derive weather and historical features. The output is one prepared row per interval. |
| Forecast and review | `heat_norm.score_bundle` → `export_heat_cards.build_cards`, `estimate_cost` | Forecast and thresholds in Gcal. Cards compare with actual consumption, classify alerts and price the excess where supported. |
| Offline ranking | `heat_leaderboard.leaderboard`, `score_branches`, `score_territories` | Branch, location and region CSVs. The reference is peer median intensity × area × HDD. The December 2025 demo reads `leaderboard-demo.zip`. |
| Online ranking | `backend/app/api/routes/leaderboard.py`, `backend/app/services/leaderboard.py` | `GET /api/v1/leaderboard` builds `LeaderboardDTO` from the authorized JSON snapshot. Query includes resource, month, level, metric and cohort branch. The methodology route documents the ranking rules. |
| Frontend | `frontend/src/features/leaderboard/leaderboardApi.ts`, `LeaderboardSection.tsx`, `LeaderboardPage.tsx` | Reads the live ranking via REST. Saved ML forecasts and the offline CSVs currently have no input path into this endpoint. |

## Identity and period audit

The snapshot holds 64 branches, 8 settlements and 4 regions, with 64 heat meters, 832 heat readings and 64 heat tariffs. The primary ML archive has 2,000 branches, 100 locations, 1,599 meters, 59,163 readings, 2,000 contracts, 5,002 tariffs and 56,586 intervals. Identifiers are generated independently. Backend branch postal codes are required and unique. The ML branch schema lacks postal codes and IANA time zones. ML meter IDs also have zero exact matches against backend heat-meter serial numbers.

Region, town and address text was normalized with NFKC, case folding, ё/е equivalence and punctuation removal. Numeric area and floors were compared by exact value where available. The geography intersection in each archive was Yaroslavl Region, Yaroslavl and Rybinsk. Each geography check covers 16 backend branches. Counts for attributes are candidate pairs in the same region and town.

| ML archive | Exact branch / meter / reading / tariff ID matches | ML branches in shared towns | Address pairs | Area pairs | Floors pairs | Area + floors pairs |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `data.zip` | 0 / 0 / 0 / 0 | 50 | 0 | 0 | 44 | 0 |
| `leaderboard-demo.zip` | 0 / 0 / 0 / 0 | 43 | 0 | 0 | 80 | 0 |
| `seed-43.zip` | 0 / 0 / 0 / 0 | 46 | 0 | 0 | 58 | 0 |
| `seed-44.zip` | 0 / 0 / 0 / 0 | 43 | 0 | 1 | 68 | 0 |

No branch link is supported by the evidence. A town, floor count or coincident area is insufficient. Backend heat readings span 2025-11-01 to 2026-11-01 in branch-local dates (2025-10-31 to 2026-10-31 UTC). ML reading and interval boundaries span 2023-01-01 to 2026-01-01. Weather ends on 2025-12-31, so the final reading closes December. The common local reading dates for `data.zip` are 2025-11-01, 2025-12-01 and 2026-01-01. Comparing UTC dates directly to ML calendar dates yields zero shared reading dates. The shared calendar window covers November and December 2025 without any verified branch identity. `heat_norm.periods` returned 11,081 training, 11,056 calibration and 11,074 demonstration rows for 2023, 2024 and 2025 respectively.

## Heat bundle contract

`heat_norm.score_bundle(frame, directory=BUNDLE)` accepts a prepared pandas DataFrame. The default bundle is `heat_results/heat_norm/{model.json,point.txt,upper.txt}`. Metadata schema version 1 selects `family=lgb` and `mode=specific`, stores the reference and cohort corrections, and is distinct from a deployable model version. Both text boosters must retain LF. The function loads the pair once per call.

- Required input includes a unique, non-null string `interval_id` and 21 feature columns before the function adds `weather_reference_gcal`. Preserve `branch_id`, `meter_id`, `location_id`, `start_date` and `end_date` as context for joins and downstream persistence. The actual `branch_attributed_gcal` is used for prior history and downstream scoring. Current actual consumption is outside the input matrix of the two boosters.
- Numeric columns are `heated_area_used`, `duration_days` (integer), `hdd_18`, `area_hdd`, `hdd_per_day`, `cold_share`, `month_cos`, `month_sin`, `past_intensity`, `past_heat_estimate`, `cold_hdd`, `smooth_cold_hdd`, `degree_days_12`, `degree_days_15`, `avg_ceiling_height_m`, `build_year` and `building_floors`. Float missingness in optional history and passport features is part of the current preprocessing. Valid duration, usable heated area and weather coverage are prerequisites.
- Categorical columns are `placement_type`, `wall_material`, `insulation_level` and `window_type`. Use pandas categories and preserve the reference vocabulary and missing-category behavior from `make_split` and the saved boosters. The feature order is defined by `inputs` and the booster metadata.
- `prepare` uses a passport value or the existing KNN method for heated area. `make_split` freezes history and donors at 2024-01-01 for this bundle. Its expanding median is shifted to exclude the current row. `enrich` sums daily weather over local calendar [start, end) and rejects gaps and missing boundary keys. Reference = historical intensity (or saved training median) × heated area × cold HDD. In specific mode both boosters predict a residual scaled by area × duration / 3000. `predict` adds the reference and clips to zero.
- The result preserves the input context with `interval_id` as index and adds `expected_gcal`, `weather_reference_gcal`, `model_adjustment_gcal`, `raw_q95_gcal`, `cohort`, `q95_raw`, `point_cal95`, `q95_cal95`, `point_cal99` and `q95_cal99`. Cohorts are `long` (>31 days), `one_month_cold` (cold share ≥ 0.5) and `one_month_other`. Calibrated Q95 is the greater of point forecast and raw Q95 plus the cohort correction scaled by max(point, 1). `export_heat_cards.build_cards` uses `q95_cal95` as the alert threshold and actual > threshold for an alert. `score_bundle` has no row status, anomaly flag or tariff result. An adapter must represent validation failures, unavailable results and missing actuals explicitly.
- `evaluate_heat_alerts.per_gcal_rate` requires an exact cost status and a single full-interval rate for metered or two-part pricing. `export_heat_cards.estimate_cost` handles fixed rent separately. Tariff gaps, changes within the interval and unsupported or unallocated terms must keep pricing unavailable when a reliable incremental price cannot be calculated.

Verification on unchanged `data.zip`: 12 rows scored, first point 2.542320 Gcal and first calibrated Q95 2.677429 Gcal. After normalizing dates and masking missing previous ends in `validate_intervals`, all eight focused tests and the full 37-test ML suite passed. December 2025 ranked 1,064/2,000 branches, 100/100 locations and 30/30 regions. The three output CSVs match the checked-in CSVs after newline normalization.

## Stage 3 implementation

The internal CLI imports the eight public CSVs into an isolated schema-v2 JSON snapshot. The embedded public ZIP preserves the CSV bytes, original IDs, local dates, missing markers, meter boundary and scope, contract terms and tariff semantics. The snapshot records the input archive SHA-256, public payload SHA-256, row counts and an explicit branch-ID manifest. Use `app.domain.forecasts.source_uuid(source_sha256, entity, source_id)` for the UUIDv5 encoding of any source ID. The same original reference always resolves to the same UUID within that archive namespace. Source IDs from different archives remain separate.

`app.forecast_import.import_archive` runs the existing public dataset validator. Projection into native application entities is blocked by absent postal codes, time-zone assignments and incomplete passports. The staging snapshot therefore contains source records and forecasts with no native branch, meter, reading or tariff records. The app continues to use its ordinary v1 state. The public archive and original demo state are independent of the staging snapshot.

`HeatResourceAdapter.predict_batch` reads the immutable public payload and uses `heat_norm.periods` and `score_bundle` on the closed 2025 cohort. It uses `q95_cal95` as `upper_bound` and the existing `export_heat_cards.estimate_cost` for marginal pricing. A forecast is available when the existing preprocessing and bundle produce finite bounds. Individually comparable heating-only rows outside the prepared feature frame are `insufficient_data`. Rows with incompatible scope are `not_applicable`. Electricity, water and gas have no registered adapters and return `unsupported` without generated rows. A model, validation or publication error is a failed command and publishes no partial batch.

Stored results use ISO local dates and decimal strings. Unit code for heat is `gcal`. `source_interval_id` joins each result to the original row. `available` includes actual, forecast and upper bound when their sources are available, with anomaly unknown when actual is missing. Unknown cost is null, distinct from explicit zero cost. The model digest covers the artifact files, preprocessing implementation and relevant package versions. The input fingerprint also pins the source and embedded public payload. The service returns a batch as current only for the matching fingerprint.

## Stage 4. Read-only ML Demo Mode

With `ML_DEMO_MODE=true`, the application opens the separate v2 snapshot selected by `ML_DEMO_STATE_FILE`. The native JSON state and its authorization remain in use. The ML snapshot is opened separately through the existing `JsonUnitOfWork`. Reproduction uses `scripts/ml-demo.ps1`, which writes both demo files under ignored `.ml-demo/` and uses a separate native seed for demo login. See [Integration plan](INTEGRATION_PLAN.md).

| Endpoint | Data and access |
| --- | --- |
| `GET /api/v1/ml-demo/branches` | Paginated read-only registry of 2,000 source branches for global roles. Region and settlement filters apply after authorization. |
| `GET /api/v1/ml-demo/branches/{branch_id}` | Source passport and its meters. Branch, meter, location, region and resource identifiers use the same archive namespace. Missing source fields are null. |
| `GET /api/v1/branches/{branch_id}/resource-forecasts` | Resource plus optional ISO `from` and `to` bounds. Returns full source intervals within the requested bounds. The Forecast Service resolves availability against the current artifact and source fingerprint. Values come from the persisted batch. |
| `GET /api/v1/leaderboard/ml?month=YYYY-MM&metric=ml_excess_cost` | Attention ranking in RUB for positive, priced heat exceedances above the calibrated threshold. A branch must have one matching forecast for the exact requested calendar month. Unpriced, ambiguous, stale and multi-month entries are excluded. Ties share competition ranks. |

All routes require existing session authentication and branch or leaderboard read permission. The access check combines the native regional scope with a unique exact region-name match after Unicode normalization and case folding. Unmapped or ambiguous regions grant no access. Employee scope cannot widen to the whole region. The API uses 404 for inaccessible branch IDs, and the registry exposes only GET routes. The regular branch, leaderboard and export endpoints retain their contracts and calculations.

Forecast response status is `available`, `missing`, `stale`, `failed`, `unsupported`, `not_applicable` or `insufficient_data`. Missing, stale, failed and unsupported responses carry empty items. Stored rows retain Decimal values as strings and null values as null. No on-request inference or financial recalculation is performed. `forecast_status` and `anomaly_status` are independent.

## Stage 5. Frontend

The ML launcher supplies `VITE_ML_DEMO_MODE=true` to Vite and enables the matching backend setting. React adds the read-only `/ml-demo/branches`, `/ml-demo/branches/:branchId` and `/ml-demo/leaderboard` routes and navigation. Standard routes such as `/branches` and `/rating` remain available.

`frontend/src/features/mlDemo/mlDemoApi.ts` uses the existing authenticated API client, generated OpenAPI types and user-scoped query keys. The registry response includes region and settlement choices and historical months derived from the persisted intervals visible to the authenticated user. Filters and pagination use API requests. Leaderboard links carry the selected month and resource into the branch card. The card displays backend values and status. Null values use a dash, and genuine zero values remain numeric. The ML views expose no mutation controls.

## Stage 6. Unified runtime

`data/synthetic/data.zip` is the only runtime source for the network. The v2 JSON state stores the lossless public payload, the source UUIDv5 manifest, published model batches, and the demo roles, users and sessions. Its native branch, meter, reading and tariff collections must stay empty. Source geography and resource IDs back the read-only catalogs and authorization. Regional accounts receive a source region UUID, employees receive one source branch UUID, and global roles can read the full registry.

The default registry is `GET /api/v1/branches` and `GET /api/v1/branches/{id}`. Source readings and tariff schedules are read through `GET /api/v1/branches/{branch_id}/source-data`. They retain local dates and do not convert date-only fields to invented UTC instants. Source analytics uses `GET /api/v1/analytics/source-heat` and sums only branches with one comparable whole-month forecast and recorded actual. ML ranking and its CSV use `/api/v1/leaderboard/ml` and `/api/v1/leaderboard/ml.csv`. `/api/v1/leaderboard/peers` runs the existing peer calculator against the unified archive. Scoped users receive only rows for their allowed branches. The peer calculation uses the full synthetic network as the comparison pool and exposes no peer IDs.

Existing page and navigation paths now use those APIs. The retired ML registry alias and dataset-mode flags were removed. Mutation requests against the unified registry are denied. Operations or indicators without source data are shown as unavailable. Original v1 regression support and the moved `backend/tests/fixtures/legacy_seed/` generate legacy data only inside tests.

## Stage 7. Analytics from the unified archive

Comparing `0d1c559` with the stage 6 routes identified reduced network KPIs, missing consumption and cost charts, analytics tables, territorial comparisons, exports and administrative reads. The primary routes use the same page locations and authenticated scope. The earlier UI and 64-branch fixture remain available in isolated tests.

| Site area | Primary inputs and behavior |
| --- | --- |
| Overview and analytics | `GET /api/v1/analytics/source-resource` reads `heat_intervals.csv` from the validated archive. It returns authorized branch counts, actuals, separately known charges, six monthly points, same-branch comparisons, intensity, anomaly coverage and paginated detail. It accepts month, resource, geography, branch, search, view and sort filters. |
| Branch and readings | `branches.csv` supplies archived building attributes. `/branches/{id}/source-data` supplies dated cumulative readings and tariff history. The card shows meters and their accounting boundaries alongside the observed monthly trend. Missing passport and meter fields stay null. |
| Heat forecasts and financial ranking | Published Forecast Repository rows join to observations by source interval ID. The heat adapter, LightGBM artifacts, eligibility policy, calibrated upper limit and ML ranking remain in use. A stale or missing batch leaves actuals and charges readable. |
| Peers | `GET /api/v1/leaderboard/peers` and `GET /api/v1/leaderboard/peers/territories` use `heat_leaderboard.leaderboard`. Branches, settlements and regions show comparable results for supported months. A territorial result is visible only to a scope covering every branch in the territory. |
| Reports | `/analytics/source-resource/export` offers consumption, registry, dated readings and branch peer rankings as CSV/XLSX. Consumption also accepts the anomaly and recommendation views. The ML excess CSV remains available through its existing route. |
| Administration and maintenance | Administration reads the existing users, resource/region catalogs, roles and audit APIs. Maintenance retains the calendar, request and journal areas with an explicit missing-source state. |

The archive covers 36 months from January 2023 through December 2025. `backend/app/services/source_analytics.py::observed_months` selects 36,049 unambiguous branch-month heat observations with an exact calendar interval, individual accounting, a heating-only meter and an attributed amount. It keeps a recorded zero and excludes partial, shared, mixed-use and ambiguous intervals from monthly totals. For March 2025, the whole-network sample covers 987 of 2,000 branches and totals 2865.508 Gcal. Separate charges are known for 908 branches and total RUB 7317190.24. Paired forecast series use the same qualifying branch intervals on both sides. Month-over-month and year-over-year changes compare the intersection of branches and leave percentage change null when the baseline is zero. Intensity is total qualifying consumption divided by qualifying heated area, or by the sum of heated area multiplied by recorded base-18 heating degree days. The original peer methodology retains its heated-area estimate where the peer calculation allows it.

Charges include only archived exact metered or two-part heat charges, with a separate coverage count. Rent-inclusive heat, unallocated shared accounting and uncertain tariff transitions cannot contribute to the separate heat charge total. Known ML excess cost is based on persisted anomaly rows and remains a separate metric. For OPS-1285 in March 2025 the observed 3.852 Gcal cost RUB 9383.28. The saved forecast is 1.303520360572225 Gcal with an upper bound of 1.3869689406859418 Gcal and a priced threshold exceedance of RUB 6207.97. Recommendations are checks prompted by an observed threshold exceedance and available automation metadata.

The public archive contains heat meters, readings and tariffs. Electricity and water files generated separately by `export_resource_usage.py` use assumed usage, visitor counts and tariffs. The archive has no comparable electricity, water or gas readings and charges. Those resources have independent observed-data and forecast availability indicators.

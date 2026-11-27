# Integration map

| Stage | Entry point | Inputs and outputs |
| --- | --- | --- |
| Synthetic data | `tools/energy_dataset/`, `data/synthetic/*.zip` | Public CSVs include branches, readings, meters, daily weather, heat intervals and tariffs. ML reads the ZIP public tables via `heat_features.table`. |
| Heat preprocessing | `heat_features.prepare`, `tune_heat.make_split`, `heat_norm.periods` | Select comparable heating-only intervals. Use observed or KNN-estimated heated area. Build HDD, building features, weather and shifted historical features. Output pandas frames keyed by branch and interval. |
| Model inference | `heat_norm.score_bundle`, `inputs`, `predict` | Load versioned `heat_results/heat_norm/model.json`, `point.txt` and `upper.txt` via LightGBM Booster. Return expected heat and a calibrated alert threshold in Gcal. The older `heat_results/lightgbm/model.txt` is also present. |
| Excess and pricing | `export_heat_cards.build_cards`, `estimate_cost` | Excess is max(actual − expected, 0). Eligible excess is priced at the applicable variable rate. An unavailable rate leaves cost unavailable. Outputs are cards and the review queue CSV. |
| Offline ranking | `heat_leaderboard.leaderboard`, `score_branches`, `score_territories` | Monthly consumption and peer median intensity × area × HDD determine expected use and rank. Outputs are branch, location and region CSVs in `heat_results/leaderboard/`. |
| Online ranking | `backend/app/api/routes/leaderboard.py`, `backend/app/services/leaderboard.py` | `GET /api/v1/leaderboard` builds `LeaderboardDTO` from the authorized JSON snapshot. Queries specify resource, month, level, metric and cohort branch, with optional region, settlement, direction and pagination. `GET /api/v1/leaderboard/methodology` describes the rules. |
| Frontend | `frontend/src/features/leaderboard/{leaderboardApi.ts,LeaderboardSection.tsx,LeaderboardPage.tsx}` | The API client reads the live leaderboard and methodology. Generated API types come from `contracts/openapi.json`. |

The backend and the offline ranking compute separate peer-based scores. The LightGBM bundle is exercised by the ML card exporter and has no path into the live leaderboard. The application seed uses branch UUIDs and a 2026 demo calendar. ML synthetic exports use source branch identifiers and 2023–2025 intervals. Integration needs a verified identity mapping and compatible data periods. The available resource-usage CSV is an aggregate export. A complete model bundle is available for heat.

The offline ranking currently fails in `validate_intervals` on pandas 2.2.3. The group shift introduces a missing previous end, and the comparison mixes string dates with a float NaN. Normalize both boundaries to dates and compare previous ends only for rows with a predecessor in a separately approved change. The same failure is covered by the existing overlap test. The online endpoint and the ML card exporter have independent execution paths.

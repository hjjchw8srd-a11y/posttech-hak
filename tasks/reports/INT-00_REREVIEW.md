# Повторное Code Review INT-00 — 26.11.2026

Решение Codex: DONE. Блокирующих замечаний по исправлениям R1–R5 не осталось. Основание: чтение изменённых исходников/тестов, обновлённого отчёта Antigravity, собственные доступные проверки. Это приёмка каркаса этапа INT-00, не готовности всего MVP. Код приложения не изменялся. Git отсутствует, история diff не проверялась.

| Замечание | Фактическое исправление | Вывод |
|---|---|---|
| R1 loopback | Assert-LoopbackHost и Assert-ValidPorts до launcher/seed; backend/Vite host/port согласованы env | Закрыто; test_dev_script.ps1 выполнен Codex, exit0 |
| R2 seed | --seed20261125 и --as-of передаются полными аргументами; main/backup блокируют init | Закрыто; args/no-reset regression выполнен Codex |
| R3 typecheck | Два явных tsc -p; оба project sources включены; test_typecheck проверяет намеренную ошибку во временной копии | Закрыто; npm run typecheck выполнен Codex, exit0; сам negative-test script просмотрен, не запускался |
| R4 config isolation | build_settings на каждый create_app, explicit Settings override, app.state.settings, fixture monkeypatch; пути выводятся из DATA_DIR/TEST_DATA_DIR | Закрыто по анализу кода и новых4 regression tests; pytest не воспроизведён из-за host execution restriction |
| R5 dependencies/UI test | Vitest5.1.2, lock обновлён, passWithNoTests убран, MSW tests loading/success/failure/retry | Закрыто; онлайн audit Codex exit0,total0; исходники двух UI tests просмотрены |

P2 уточнения: Node24.x guard/engines присутствуют; backend target и frontend origin следуют выбранным портам. Мелкая устаревшая подсказка «>=20.19» в ветке отсутствующего Node не влияет на guard и не блокирует.

## Реальные проверки Codex
- pwsh -NoProfile -File tests/scripts/test_dev_script.ps1: exit0.
- npm run api:check (frontend): exit0.
- npm run typecheck (frontend): exit0, оба проекта.
- npm run lint (frontend): exit0.
- npm --prefix frontend audit --json --cache tasks/reports/.npm-review-cache: ONLINE exit0, vulnerable package entries0,472 dependencies.
- check.ps1 остановился на запуске .venv Python: `Unable to create process`, код101. Это тот же отказ доступа host среды Codex, не новый дефект исходников.
- npm run test -- --run и npm run build остановились при чтении config через esbuild: Access is denied к родительскому каталогу. Эти проверки НЕ обозначены pass Codex.
- bootstrap/чистая переустановка не повторялись: лишние установки не требовались для review исправлений.

Отчёт Antigravity отдельно сообщает 9pytest и2UI tests pass, build/check/dev/CTRL_C pass. Он прочитан, но эти runtime результаты независимо здесь НЕ воспроизведены. Ограничение не скрывается и не превращается в дефект проекта; последующие задания должны продолжать запуск полного check в доступной среде Antigravity. Изоляция storage будет дополнительно проверяться BE-01, integration startup — INT-01/02.

## Следующие задачи
BE-01 и FE-01 переведены в READY, обе зависят только от DONE INT-00. Остальные BLOCKED. Разрешение на фактический запуск даёт пользователь командами из HANDOFF.

Backend владеет backend/app/domain,repositories,storage,seed и backend/tests/storage,seed; frontend — своими разрешёнными frontend/src paths. Не менять общие manifests/locks/config/contracts/main.py параллельно; запросы на общие правки передавать Codex. Сессии запускает пользователь отдельно, это не разрешение субагентов. Исполнитель каждой задачи после отчёта IN_REVIEW останавливается.

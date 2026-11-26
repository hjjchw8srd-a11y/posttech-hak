# Code Review INT-00 — 26.11.2026

Решение Codex: CHANGES_REQUESTED. Основание — фактические файлы, критерии INT-00, чтение отчёта разработчика и целевые команды. Код не исправлялся. Git отсутствует: diff/история недоступны; сравнивались текущие исходники и требования. TXT и HTML-прототип совпадают с ранее сохранёнными SHA-256.

## Замечания для Antigravity

### R1 [P1] Ограничение loopback обходится параметром запуска
scripts/dev.ps1:2,113–117,141–145: BindHost без проверки передаётся прямо в uvicorn и Vite. Settings.validate_loopback_host проверяет BACKEND_HOST, но не это CLI значение. Команда с -BindHost 0.0.0.0 может запустить backend на внешнем интерфейсе до ошибки health check, что нарушает localhost-only. Исправить: валидировать фактический bind ДО запуска любого child; разрешить только поддержанные loopback адреса или закрепить127.0.0.1. Недопустимый host должен отклоняться до появления listener. Тест не должен открывать внешний интерфейс: подменить launcher и проверить, что он не вызван.

### R2 [P1] Первый запуск после BE-01 не соответствует seed CLI
scripts/dev.ps1:97 вызывает `-m app.seed --seed` без значения; BE-01 требует `--seed 20261125 --as-of 2026-11-25T09:00:00Z`. После появления seed __main__ первый dev будет падать при argparse parsing. Согласовать точную команду с уже заданным BE-01, передав seed/as-of. До BE-01 проверить аргументы через тестовый launcher вне production app; не создавать production seed-заглушку. При main ИЛИ backup не делать seed, повреждённый main не сбрасывать.

### R3 [P2] typecheck даёт ложный успех без проверки исходников
frontend/package.json:10 и frontend/tsconfig.json:2–6: `tsc --noEmit` применяется к solution config с files:[]; project references не проверяются без build mode. В review `tsc --noEmit --listFiles` вывел ноль файлов. При этом `tsc -p tsconfig.app.json --noEmit` и node config проходят. Исправить script на явную проверку обоих проектов либо корректный build-mode check. Проверка должна падать на временном намеренном нарушении типов в включённом source; fixture создаётся только в temp/test контексте и удаляется, production-код не ломать. Vite build уже запускает tsc -b, это не делает самостоятельный typecheck корректным.

### R4 [P1] Тестовая конфигурация не изолирует будущий JSON store
backend/tests/conftest.py:8,16–25 импортирует app.main до установки переменных; backend/app/config.py:45 уже создал Settings singleton. create_app использует импортированный settings и не перечитывает env. Кроме того, STATE_FILE остаётся data/demo-state.json, даже если DATA_DIR изменён. Текущий health не пишет файлы, но эта fixture не обеспечивает заявленную изоляцию следующего этапа. Исправить явную передачу тестового Settings в app factory или эквивалентный override; все data/state/media пути обязаны быть внутри tmp_path. Восстановить DEMO_MODE через monkeypatch, а не оставлять глобальную os.environ мутацию. Добавить тест двух приложений с разными temp dirs, без записи в реальную data. При изменении app factory сохранить совместимость create_app() для uvicorn/будущих задач.

### R5 [P1] Зафиксированы уязвимые test dependencies
frontend/package-lock.json:6188–6189,6538–6539: tinypool1.1.1 и vitest3.2.7. Повторный ONLINE npm audit подтвердил3 vulnerable package entries:1 moderate,2 critical (vitest наследует critical через tinypool; это не три независимые critical атаки). Это dev-tree; удалённая эксплуатация приложения не доказана. Официальные advisories указывают prerequisites, поэтому не заявлять безусловное RCE.

Согласованное исправление: обновить совместимый набор Vitest/mocker/tinypool и lock, выполнить npm ci/api:check/typecheck/lint/test/build. Не применять `npm audit fix --force` вслепую и не ставить несовместимый transitive override. Цель — отсутствие high/critical и перечисленных advisory во всём дереве тестовой среды; если остаются другие warnings, перечислить reachability/меры отдельно. Tests должны реально запускаться; `No test files found` не доказательство совместимости обновлённого runner. Добавить один осмысленный regression test текущего bootstrap health loading→ready/error+retry или иной тест INT-00, проверить, что runner исполняет его.

Источники:
- https://github.com/tinylibs/tinypool/security/advisories/GHSA-85c8-ppgw-ccpr (patched2.1.2, exploitation requires prototype pollution/options).
- https://github.com/advisories/GHSA-5gmw-xhrv-c9v3
- https://github.com/vitest-dev/vitest/security/advisories/GHSA-82fw-gwwq-j7x9
- https://github.com/advisories/GHSA-qxg6-89mg-rqv8

## Повторные проверки Codex

- `npm run api:check` из frontend: PASS, generated types совпадают.
- `npm run lint`: PASS.
- `npm run typecheck`: exit0, но source files не проверялись — R3.
- `node ./node_modules/typescript/bin/tsc -p tsconfig.app.json --noEmit --pretty false`: PASS.
- То же для tsconfig.node.json: PASS.
- ONLINE `npm --prefix frontend audit --json --cache .\tasks\reports\.npm-review-cache`: exit1, подтверждены R5. Offline audit показал пустой набор, но это не доказательство безопасности и не использовано как pass.
- `pwsh -NoProfile -File .\scripts\check.ps1`: остановился на Ruff из-за невозможности запуска Python executable в среде Codex (101/Access denied). Прямой запуск установленного Python также Access denied. Не классифицировано как дефект исходников; заявленные5pytest pass здесь не воспроизведены.
- `npm run test -- --run`, `npm run build`: остановились на esbuild `Access is denied` при чтении родительского каталога/конфига. Это ограничение среды review; не приписано приложению, pass не подтверждён. tsc -b часть build дошла до Vite без type errors.
- bootstrap с переустановкой45/397 пакетов, удалением venv и установками инструментов повторно не запускался: это лишнее для целевого review. Live dev/CTRL_C повторно не подтверждены из-за запуска Python. Отчёт Antigravity сохранён как утверждение разработчика, не как результат Codex.

## Необязательные уточнения (P2)

scripts/bootstrap.ps1:52 принимает Node21/22.0/23, несмотря на зависимости и целевой Node24. Упростить guard до Node24.x по ARCHITECTURE или точно реализовать поддерживаемые диапазоны; engine policy зафиксировать в manifest/README.

scripts/dev.ps1 позволяет менять BackendPort/FrontendPort, но Vite proxy target8000 и allowlisted frontend Origin5173 фиксированы. Либо убрать неподдерживаемые параметры/отказывать заранее, либо синхронно передавать target/origin во все процессы. Не оставлять режим, где health backend успешен, а UI API не работает.

## Область исправлений и повторная сдача

Разрешены прежние INT-00 файлы, дополнительно тесты `backend/tests/contracts/test_bootstrap_config.py`, `frontend/src/tests/bootstrap.test.tsx`, при необходимости `frontend/src/tests/setup.ts`, `tests/scripts/*` для regression проверки PowerShell. Общие manifests/locks принадлежат INT-00 до её приёмки. Дизайн/нормативный OpenAPI/бизнес-модули не менять. Сохранить отчёт о выполнении в tasks/reports/INT-00.md, добавив раздел исправлений R1–R5 и реальные результаты; историю первоначальных проверок не стирать. После исправлений статус IN_REVIEW, не DONE.

Команды Antigravity из корня: `pwsh -NoProfile -File .\scripts\bootstrap.ps1`, `pwsh -NoProfile -File .\scripts\check.ps1`, `npm --prefix frontend audit --json`, целевые regression tests, `pwsh -NoProfile -File .\scripts\dev.ps1` + проверка health/proxy/CTRL_C. Чистую установку выполнять при изменении lock, без опасных удалений произвольных каталогов.

BE-01 и FE-01 остаются BLOCKED до принятия INT-00. Они уже разделены по файлам и могут стать двумя независимыми потоками после DONE; текущие команды запускают только исправления. Новые архитектурные обсуждения для R1–R5 не нужны.

Текущая версия для alex017: датасет energy_v2 и интеграция DS-02–DS-06. Итог: [DATASET_V2_FINAL](tasks/reports/DATASET_V2_FINAL.md); запуск: [DATASET_V2_USAGE](docs/DATASET_V2_USAGE.md); полный архив: [energy-v2-complete.zip](outputs/energy-v2/energy-v2-complete.zip). Все данные синтетические. Статусы реализации IN_REVIEW. Ниже сохранена история предыдущих передач.

# Передача ветки molget

Для продолжения разработки на другом компьютере начните с [краткой передачи molget](docs/molget_handoff.md). Записи по этапам интеграции ниже относятся к истории сайта, на котором собран нынешний сценарий.

Актуальное решение Codex: INT-01 DONE, R1/R2/R3 закрыты; tasks/reports/INT-01_ACCEPTANCE.md. INT-02 READY — реальная E2E/приёмка по tasks/integration/INT-02.md, запуск только по разрешению владельца. Прежние CHANGES_REQUESTED/BLOCKED ниже исторические.

Последнее решение Codex: INT-01 CHANGES_REQUESTED; R1/R3 закрыты, только R2 (ужесточение request boundaries и глобальный maxLength=2000 bypass). См. tasks/reports/INT-01_REREVIEW_2.md. INT-02 BLOCKED. Прежние замечания исторические.

Актуальное review Codex: INT-01 CHANGES_REQUESTED; R1 закрыто, R2 schema comparator и R3 notification Empty body требуют исправления. Точечное расширение владения разрешено в tasks/reports/INT-01_REREVIEW.md. INT-02 BLOCKED. Старые решения ниже исторические.

Последнее решение Codex: INT-01 CHANGES_REQUESTED (R1 test helper, R2 schema parity), см. tasks/reports/INT-01_REVIEW.md. Точечная правка helper в test_exports.py разрешена. BE-05 остаётся DONE, INT-02 BLOCKED. Более ранние статусы исторические.

Актуальное решение Codex 26.11.2026: BE-05 DONE, R1/R2 закрыты; tasks/reports/BE-05_ACCEPTANCE.md. Все зависимости INT-01 приняты, INT-01 READY. Запуск только по явному разрешению владельца; INT-02 BLOCKED. Старые блокировки BE-05 и INT-01 ниже исторические.

Последнее решение Codex: BE-05 CHANGES_REQUESTED; R1 закрыто, R2 — XML CR assertion остаётся непереносимым. См. tasks/reports/BE-05_REREVIEW.md. INT-01 BLOCKED. Предыдущие решения исторические.

Последнее решение Codex: BE-05 CHANGES_REQUESTED (R1 revision, R2 падающий XLSX test), см. tasks/reports/BE-05_REVIEW.md. INT-01 BLOCKED до повторной приёмки. Более ранние указания исторические.

Последнее решение: BE-07 DONE, test module collision устранён; tasks/reports/BE-07_REREVIEW.md. Старую команду исправления BE-07 больше не выполнять. Для INT-01 ещё требуется приёмка BE-05, её статус этим review не меняется.

Последний review: BE-07 CHANGES_REQUESTED, исправить test module collision по tasks/reports/BE-07_REVIEW.md. BE-05 IN_PROGRESS по сообщению владельца; её файлы/статус не менять. INT-01 пока не начинать.

Актуальное решение: BE-06 DONE, R1 закрыто. BE-04 DONE; BE-05 и BE-07 READY, могут выполняться независимо. См. tasks/reports/BE-06_REREVIEW.md. Прежние команды исправлений BE-06 и блокировки BE-05/07 исторические. INT-01 пока не начинать, обе backend задачи завершить и сдать на review.

Последний backend review: BE-06 CHANGES_REQUESTED, исправить R1 по tasks/reports/BE-06_REVIEW.md. BE-05/BE-07 пока BLOCKED. Старые указания READY BE-06 исторические; frontend статусы не меняются.

Последнее frontend решение: FE-04 DONE; все FE-01–FE-04 приняты как модули. См. tasks/reports/FE-04_REVIEW.md (включая таймаут admin test в общем параллельном прогоне и успешный последовательный повтор). INT-01 не начинать до завершения backend зависимостей и команды владельца. Backend статусы не изменялись.

Актуальное backend решение: BE-04 DONE, R1 закрыто; tasks/reports/BE-04_REREVIEW.md. Старую команду исправления BE-04 больше не выполнять. Для BE-05/BE-07 нужна также приёмка BE-06; её статус здесь не меняется.

Следующий независимый frontend поток: FE-04 READY, задание tasks/frontend/FE-04.md. FE-01/02/03 приняты; ждать BE-04/BE-06 для разработки UI не требуется. MSW только в тестах; production integration остаётся INT-01. Запуск по команде владельца, остановка на IN_REVIEW.

Последнее frontend review: FE-03 DONE, R1–R3 закрыты. См. tasks/reports/FE-03_REREVIEW.md. Старую команду исправлений FE-03 больше не выполнять. Backend статусы не менялись, следующие задачи без разрешения не начинать.

Последний backend review: BE-04 CHANGES_REQUESTED; исправить R1 по tasks/reports/BE-04_REVIEW.md. Старые указания READY BE-04 исторические. Независимую BE-06 это решение не меняет.

Актуальный backend статус: BE-03 DONE, C1 закрыто. BE-04 и BE-06 READY, запуск только по команде владельца. См. tasks/reports/BE-03_REREVIEW.md. Прежнюю команду исправления C1 больше не выполнять.

Актуальное frontend решение: FE-02 DONE; см. tasks/reports/FE-02_REREVIEW.md. Прежние команды исправлений FE-02 больше не выполнять. Следующие задачи без команды владельца не начинать.

Актуальное решение 26.11.2026: FE-01 DONE, FE-02 READY; BE-03 CHANGES_REQUESTED — исправить C1 из tasks/reports/BE-03_REVIEW.md. Предыдущие prompts исправлений FE-01 и начала BE-03 ниже больше не актуальны. Независимые следующие потоки: FE-02 и только C1 BE-03. После отчёта IN_REVIEW остановиться; без субагентов/БД/Docker/push.

Актуально после review BE-02/FE-01 (26.11.2026): BE-02 DONE, BE-03 READY; FE-01 CHANGES_REQUESTED, FE-02 BLOCKED. Сначала читать tasks/reports/BE-02_REVIEW.md или tasks/reports/FE-01_REVIEW.md по своему потоку. Более ранние prompts BE-01/BE-02 ниже повторно НЕ выполнять.

Разрешённые следующие независимые потоки после команды владельца: backend BE-03 (строго своё задание) и frontend исправления F1/F2 FE-01. Общие main/config/contracts/manifests/locks не трогать, субагентов не создавать. Каждый поток остановить на IN_REVIEW. Это не разрешение начать следующие задачи автоматически.

Текущий backend статус 26.11.2026: BE-01 DONE (B1–B5 закрыты), BE-02 READY. Решение: tasks/reports/BE-01_REREVIEW.md. Более ранние стартовые инструкции BE-01 ниже теперь исторические; повторно BE-01 не запускать. FE-01 независима, её статус этим review не меняется.

Следующий backend prompt после разрешения владельца:
```powershell
Set-Location -LiteralPath 'C:\Users\Алексей\Desktop\Postcode'
agy -i 'Прочитай AGENTS.md, актуальное начало HANDOFF.md и tasks/backend/BE-02.md. Разрешаю выполнить только BE-02. Используй готовое JSON UnitOfWork, соблюдай область файлов; main.py, config.py, contracts, lockfiles и frontend не меняй. Выполни целевые проверки, предоставь отчёт IN_REVIEW и остановись. BE-03 не начинай. Без субагентов, БД, Docker и push.'
```

# HANDOFF — Google Antigravity

Актуально 26.11.2026: INT-00 принята Codex (DONE), R1–R5 закрыты. [Решение review и ограничения](tasks/reports/INT-00_REREVIEW.md). BE-01 и FE-01 READY; остальные задания BLOCKED. Реализация этих задач начинается только по команде владельца.

## Порядок чтения
[AGENTS.md](AGENTS.md) → своё задание → только относящиеся к нему документы. Полный план: [BACKLOG](tasks/BACKLOG.md). Стек/слои/владение: [ARCHITECTURE](docs/ARCHITECTURE.md). Зафиксированные patch версии — текущие lockfiles, не обновлять самостоятельно в feature задаче.

- Backend: [BE-01](tasks/backend/BE-01.md), [DATA_MODEL](docs/DATA_MODEL.md), [STORAGE](docs/STORAGE.md), [SYNTHETIC_DATA](docs/SYNTHETIC_DATA.md), [TEST_PLAN](docs/TEST_PLAN.md).
- Frontend: [FE-01](tasks/frontend/FE-01.md), [DESIGN_CONCEPT](docs/DESIGN_CONCEPT.md), [DESIGN_SYSTEM](docs/DESIGN_SYSTEM.md), [утверждённый прототип](docs/design-preview/index.html), [API_CONTRACT](docs/API_CONTRACT.md), [OpenAPI](contracts/openapi.json), [ROLE_MATRIX](docs/ROLE_MATRIX.md).
- Следующие этапы: [CALCULATIONS](docs/CALCULATIONS.md), [LEADERBOARD](docs/LEADERBOARD.md), [DATABASE_MIGRATION_PLAN — не выполнять](docs/DATABASE_MIGRATION_PLAN.md), [PROJECT](docs/PROJECT.md), [PAGE_MAP](docs/PAGE_MAP.md), [USER_FLOWS](docs/USER_FLOWS.md).

## Два независимых запуска после разрешения владельца
В двух терминалах/сессиях, пользователь запускает каждую явно; субагентов не создавать. Сначала cd в обоих: Set-Location -LiteralPath 'C:\Users\Алексей\Desktop\Postcode'.

Backend:
```powershell
agy -i 'Прочитай AGENTS.md, HANDOFF.md и tasks/backend/BE-01.md. Разрешаю выполнить только BE-01. Соблюдай разрешённые файлы; frontend, общие manifests/config/lockfiles и main.py не меняй. Без субагентов, БД, Docker и push. Представь отчёт IN_REVIEW и остановись.'
```

Frontend:
```powershell
agy -i 'Прочитай AGENTS.md, HANDOFF.md и tasks/frontend/FE-01.md. Разрешаю выполнить только FE-01 по утверждённому дизайну. Соблюдай разрешённые файлы; backend, общие manifests/config/lockfiles и main/bootstrap не меняй. Backend auth ещё не готов: MSW только в tests, production без mocks. Без субагентов, БД, Docker и push. Представь отчёт IN_REVIEW и остановись.'
```

Если agy не установлен, открыть Postcode в Antigravity и отправить соответствующий текст в две отдельные сессии либо выполнять последовательно. Открытие независимых потоков не разрешает дальнейшие задачи или правку общих файлов. По конфликту области — сообщить Codex, не редактировать соседний модуль.

## Проверки
Повторять команды своего задания, фиксировать фактический результат. Backend/frontend изменения файлов разделены; полный check безопаснее запускать после завершения обеих задач, не одновременно с записью файлов соседней сессией. Не переустанавливать окружение и не менять lockfiles в параллельных сессиях. Runtime backend/UI часть review Codex ограничена Access denied среды; отчёт Antigravity о полном прогоне хранится отдельно, см. REREVIEW.

Локальный запуск приложения: pwsh -File .\scripts\dev.ps1. Установка по lockfiles при необходимости: pwsh -File .\scripts\bootstrap.ps1. БД/ORM/Docker/VPS/публикация/push запрещены. Исходный TXT и утверждённые дизайн-файлы не менять.





Последнее review FE-02: CHANGES_REQUESTED. Актуальны исправления tasks/reports/FE-02_REVIEW.md, а не повторный старт задания с нуля.



Последнее frontend review: FE-03 CHANGES_REQUESTED; исправить R1–R3 по tasks/reports/FE-03_REVIEW.md. Backend статусы не изменялись.

















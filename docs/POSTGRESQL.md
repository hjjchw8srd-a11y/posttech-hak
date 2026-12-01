# Рабочий Postcode на PostgreSQL

PostgreSQL-режим использует две отдельные базы одного сервера: `postcode_auth` и `postcode_ops`. JSON и SQLite сохраняются для отдельной файловой демонстрации и чтения старых источников импортёром. При ошибке PostgreSQL сервер возвращает `503 POSTGRES_UNAVAILABLE`; автоматического перехода к прежним файлам нет. `/api/v1/health` проверяет обе базы.

Локально 1 декабря 2026 года создан отдельный PostgreSQL 18.6 на `127.0.0.1:55432`, каталог `outputs/postgres-local`. Существующий сервер на порту 5432 не изменялся. После отдельного разрешения пользователя в `postcode_auth`/`postcode_ops` импортирован демонстрационный набор из 4 019 ОПС и перенесены два демо-устройства ZONT со связанной историей и заявками. Прежние 64 ОПС исключены. В локальном `.env` включены `DEMO_MODE=true`, `ZONT_MODE=demo`; реальные рабочие источники не импортировались. [Состав набора, выбор Санкт-Петербурга и результаты](POSTGRESQL_DEMO_IMPORT.md).

## Карта источников и идентификаторов

| Источник | Таблицы | Ключи |
|---|---|---|
| JSON `users` | `auth.accounts`, `auth.credential_versions`, `ops.employees` | Исходный `users.id` сохраняется: `accounts.id = accounts.employee_id = employees.id` |
| `users.branch_ids`, аудит изменения пользователя | `ops.assignments` | `ops_id → branches.id`, `assigned_to_employee_id → employees.id`, автор/отзыв → employees.id |
| `users.region_ids`, роли | `ops.employee_regions`, `ops.roles`, `employees.role_code` | UUID региона; код роли |
| JSON `networks`, `branches`, география | `ops.networks`, `ops.branches`, `ops.regions`, `ops.settlements` | Исходный `branches.id` является `ops_id`; сеть и география связаны FK |
| Справочники, приборы, оборудование, показания, тарифы, квитанции, посещения | Одноимённые предметные таблицы `ops.*` | Сохранённые UUID; показание → meter → branch/equipment |
| `branches.responsible_user_ids`, `photo_ids` | `ops.branch_responsibles`, `ops.branch_photos`, `ops.media` | ОПС, сотрудник/фото, порядок |
| JSON заявки и эксплуатационные работы | `ops.service_requests`, `ops.request_events`, `ops.maintenance_tasks`, `ops.maintenance_logs` | ОПС, автор, исполнитель, задача, инцидент и время события |
| Инженерные записи, аудит, уведомления, пользовательские поля, идемпотентность | `ops.engineering_records`, `ops.audit_logs`, `ops.notifications`, `ops.custom_field_*`, `ops.idempotency_records` | Типизированные идентификаторы; расширяемые данные в JSONB |
| Старые SQLite `devices`, `samples`, `incidents` и связанные таблицы | `ops.devices`, `ops.samples`, `ops.gateway_readings`, `ops.incidents`, `ops.acknowledgements`, `ops.incident_details` | Исходные device/event/incident ID; устройство → оборудование и ОПС |
| SQLite ZONT `monitor_*` | `ops.monitor_devices`, `ops.monitor_readings`, `ops.monitor_runs`, `ops.monitor_leases` | Устройство/источник/remote ID; устройство + канал + показатель + время |
| Индекс поставки 2.1 | `ops.dataset_metadata`, `ops.dataset_branch_details`, `ops.dataset_monthly_values`, `ops.dataset_cost_rounding` | ОПС, код, месяц, ресурс; паспорта и история в JSONB, количества и стоимости в NUMERIC |
| Перенос демо-ZONT на другой ОПС | `ops.import_entity_mappings` | Исходный/целевой UUID сущности и ОПС, причина переноса |
| Новые cookie-сессии | `auth.sessions` | FK на `auth.accounts.employee_id`; при импорте старые сессии и previews исключаются, требуется повторный вход |
| Расчётный кэш | `ops.forecast_cache`, `ops.expectation_cache` | Ключ расчёта, ОПС; рабочая запись в SQLite отключена |

В исходной модели сотрудник, инженер и владелец уже были одним `UserRecord`, отдельного employee ID не существовало. Поэтому владелец получает рабочий профиль с тем же UUID, его `network_id` и роль сохраняются. Смена роли и назначений не создаёт человека заново. Представления `ops.employee_profiles` и `ops.post_offices` явно показывают `employee_id` и `ops_id`.

## Схема и согласованность

```mermaid
erDiagram
    AUTH_ACCOUNTS ||--o{ AUTH_CREDENTIAL_VERSIONS : employee_id
    AUTH_ACCOUNTS ||--o{ AUTH_SESSIONS : employee_id
    OPS_EMPLOYEES ||--o{ OPS_ASSIGNMENTS : assigned_to_employee_id
    OPS_EMPLOYEES ||--o{ OPS_REQUEST_EVENTS : actor_employee_id
    OPS_NETWORKS ||--o{ OPS_BRANCHES : network_id
    OPS_BRANCHES ||--o{ OPS_ASSIGNMENTS : ops_id
    OPS_BRANCHES ||--o{ OPS_EQUIPMENT : branch_id
    OPS_EQUIPMENT ||--o| OPS_DEVICES : equipment_id
    OPS_DEVICES ||--o{ OPS_MONITOR_READINGS : device_id
    OPS_DEVICES ||--o{ OPS_SAMPLES : device_id
    OPS_SAMPLES ||--o{ OPS_GATEWAY_READINGS : event_id
    OPS_DEVICES ||--o{ OPS_INCIDENTS : device_id
    OPS_INCIDENTS |o--o| OPS_SERVICE_REQUESTS : incident_id
    OPS_EMPLOYEES |o--o{ OPS_SERVICE_REQUESTS : assigned_to_employee_id
    OPS_SERVICE_REQUESTS ||--o{ OPS_REQUEST_EVENTS : request_id
```

Между auth и ops нет внешнего ключа. Приложение связывает `accounts.employee_id` с `employees.id`. При создании или смене пароля сначала сохраняется версия реквизитов в auth, затем транзакция ops публикует её UUID в `employees.auth_version`. Вход принимает только совпавшую версию существующего рабочего профиля. Сбой ops не активирует новую учётную запись и не заменяет прежний пароль/логин. Повтор очищает неподтверждённую привязку и завершает операцию; для HTTP создания сохраняется действующий Idempotency-Key. Хеши Argon2id копируются без повторного хеширования, логины нормализуются прежними `strip().lower()` и проверкой уникальности.

Действующее назначение имеет `state='active'`, отозванное — `state='revoked'`. История восстанавливается из доступного аудита `user.create/update/archive`. Неизвестные авторы, даты выдачи и даты исторического отзыва остаются NULL; состояние отделено от известности даты. Новые изменения получают автора и время из аудита операции. Отключение учётной записи сохраняет её назначения; вход блокирует существующая серверная проверка. Ответственность за заявку хранится отдельно от права обслуживать ОПС. Завершение заявки не закрывает инцидент.

Основные поля имеют SQL-типы UUID, TIMESTAMPTZ, DATE, BOOLEAN, NUMERIC, BIGINT/TEXT. Заявки имеют отдельные колонки исполнителя, задачи, статусов, приоритета, срока, сумм и инцидента; события — отдельную таблицу. В JSONB остаются расширяемые документы, настройки, расписания и вложенные детали. Существующие сервисы продолжают работать через Unit of Work; на чтении он собирает совместимый снимок из таблиц, на записи обновляет изменившиеся строки. Нагрузочное испытание на большом реальном наборе не проводилось.

Миграция `006_demo_dataset` добавляет явную политику происхождения. По умолчанию `ops.dataset_policy.allow_demo=false`: ограничения запрещают демонстрационные устройства, показания и состояние. Отдельный импортёр демонстрации включает разрешение только для пустой базы. Приложение также требует `DEMO_MODE=true` и `ZONT_MODE=demo`; обычный режим отказывается читать демонстрационную базу, а демонстрационная конфигурация отказывается открывать базу с рабочими профилями или ОПС. Пустая база доступна для первоначального импорта. Простое переключение флагов не превращает импорт в реальные данные. Для промышленного набора используются отдельные пустые базы и обычный подтверждённый импорт.

Большой снимок кэшируется по ревизии; реквизиты и сессии обновляются из auth при каждом чтении. Это сохраняет отзыв сессии даже при сбое записи ops. Месячная аналитика и паспорта читаются из PostgreSQL через совместимый адаптер, включая кадровые данные и исходное округление стоимости.

`ops.telemetry_readings` объединяет показания ZONT и шлюза с временем измерения, каналом, значением, единицей и источником. NULL сохраняется. `ops.incident_status` показывает состояние, ОПС и время обнаружения. Индексы поддерживают историю устройства за период и запросы по ОПС/исполнителю/сроку. Дедупликация: `(device_id,event_id)` для шлюза, `(device_id,metric,channel,at)` для ZONT, уникальная активная пара `(device_id,rule)` для инцидента, уникальный `service_requests.incident_id` и прежний детерминированный UUID заявки. ZONT по-прежнему использует только методы чтения.

## Настройка и запуск

Команды PowerShell выполняются из корня `C:\Users\Алексей\Desktop\Postcode-github`.

```powershell
$env:PYTHONPATH = 'backend'
$env:PYTHONUTF8 = '1'
backend/.venv/Scripts/python.exe -m pip install -r backend/requirements.lock
backend/.venv/Scripts/python.exe scripts/setup_local_postgres.py
backend/.venv/Scripts/python.exe -m app.storage.postgres_cli migrate
backend/.venv/Scripts/python.exe -m app.storage.postgres_cli init-empty
backend/.venv/Scripts/python.exe -m app.storage.postgres_cli check
pwsh -File scripts/dev.ps1
```

`init-empty` нужен только для нового пустого состояния. Уже импортированный локальный стенд запускается через `pwsh -File scripts/dev.ps1`; если PostgreSQL остановлен, сначала выполните `setup_local_postgres.py`. Скрипт настройки повторяемый, использует SCRAM, слушает loopback, сохраняет случайные секреты только в игнорируемых `.env` и `.env.postgres.local`. DSN не печатаются. Обычный `dev.ps1` при PostgreSQL не запускает синтетический seed. Холодная загрузка полного демонстрационного набора занимает около 16 секунд на этой машине; ожидание готовности увеличено до минуты. Пример ниже предназначен для отдельного реального окружения:

```dotenv
STORAGE_BACKEND=postgres
DEMO_MODE=false
ZONT_MODE=real
AUTH_DATABASE_DSN=postgresql://<user>:<password>@<host>:<port>/postcode_auth
OPS_DATABASE_DSN=postgresql://<user>:<password>@<host>:<port>/postcode_ops
ZONT_TOKEN=<local-token>
ZONT_CLIENT=<local-client-id>
ZONT_NETWORK_ID=<existing-network-uuid>
```

Две DSN должны указывать на разные базы одного сервера. Сервер БД должен быть уже запущен, схемы применяются командой `migrate`. `OPS_METADATA_RUNTIME` отключён. Миграции находятся в `backend/app/storage/migrations/auth` и `ops`; журнал проверяет контрольные суммы, повторное применение ничего не меняет. Новому окружению нужны права владельца схем при миграции. У рабочего пользователя локального экземпляра нет роли superuser.

Обновление схем выполняется при остановленных API и фоновой синхронизации, после резервирования согласованной пары баз.

Для существующего владельца после импорта доступны прежние команды `python -m app.seed.credentials list-owners` и `set-owner --user-id <uuid> --login <login>`: они используют PostgreSQL без требования JSON-файла. Пароль вводится скрыто. Пустая рабочая база не содержит владельца и не получает демонстрационные реквизиты.

## Подтверждение рабочего источника и импорт

Этот раздел относится к реальным данным. Разрешённый пользователем демонстрационный импорт выполняется отдельной командой `app.storage.demo_import`; [порядок и отчёт](POSTGRESQL_DEMO_IMPORT.md). Ограничения обычного импортёра на демонстрационные источники сохранены.

Нужны экспорт рабочего состояния прежнего Postcode в JSON и, при наличии истории, соседний `<имя>.telemetry.sqlite3`. Нужен отдельный манифест происхождения с SHA-256 файлов, подтверждением источника и явными UUID допущенных записей. Название файла и `is_demo=false` сами по себе недостаточны. Формат манифеста:

```json
{
  "source_sha256": "<sha256 of JSON export>",
  "provenance": {"kind": "production", "evidence": "<export origin and confirmation>"},
  "collections": {"networks": ["<uuid>"], "roles": ["<uuid>"], "users": ["<uuid>"], "branches": ["<uuid>"]},
  "telemetry_sha256": "<sha256 of SQLite export, when used>",
  "device_ids": ["<confirmed real device UUID>"]
}
```

`collections` должен перечислять все переносимые коллекции и их ID, включая справочники и зависимости; сокращённый пример выше не является готовым манифестом. Ссылки проверяются валидатором приложения и FK. Пути `synthetic`, `zont-demo`, `tests`, `fixtures`, состояния `is_demo=true`/seed 21, показания `source=seed`, известные demo-логины и записи с маркерами демонстрации исключаются. Неизвестное происхождение остаётся неоднозначным. Устройства с `simulated=true`/demo-источником исключаются вместе с историей и инцидентами. Заявки от исключённых инцидентов, связанные задачи, уведомления и аудит также исключаются. Смешанный источник требует подтверждения каждой выбранной записи.

```powershell
backend/.venv/Scripts/python.exe -m app.storage.postgres_cli inventory --root . --report outputs/postgres-inventory.json
backend/.venv/Scripts/python.exe -m app.storage.postgres_cli dry-run --source <export.json> --manifest <provenance.json> --report outputs/import-preview.json
backend/.venv/Scripts/python.exe -m app.storage.postgres_cli import --source <export.json> --manifest <provenance.json> --report outputs/import-result.json
backend/.venv/Scripts/python.exe -m app.storage.postgres_cli check
```

Перед импортом остановите старое приложение и синхронизацию. Импортёр сохраняет исходный JSON, манифест и согласованную SQLite-копию в `outputs/postgres-backups`, не удаляя источники. Перенос предназначен для первичного заполнения пустой рабочей базы; уже выполненный импорт определяется по хешам JSON и манифеста и не перезаписывает последующие изменения приложения. Для старых `pgref:` задайте локально `LEGACY_AUTH_DATABASE_DSN` к прежнему хранилищу хешей; перед переключением сохраните также резервную копию этой прежней БД. Отчёты содержат количества и причины, без реквизитов пользователей.

## Проверки

```powershell
Push-Location backend
.venv/Scripts/python.exe -m pytest -q --junitxml=../outputs/postgres-backend-tests.xml
.venv/Scripts/python.exe -m pytest tests/storage/test_postgres_runtime.py -q
Pop-Location
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend run test -- --run
pwsh -NoProfile -File tests/scripts/test_dev_script.ps1
```

PostgreSQL-тесты создают базы `postcode_test_auth_<random>` и `postcode_test_ops_<random>`, после проверки удаляют только их. Административное подключение читается из `TEST_POSTGRES_ADMIN_DSN` или игнорируемого `.env.postgres.local`. Проверяются старый пароль/смена, повтор создания после частичного сбоя, назначения и история, два ОПС и запрет постороннего, полный импорт телеметрии/инцидента/заявки, синхронизация тестовым адаптером, дедупликация, NULL, отсутствие fallback, откат/повтор миграций, парный backup/restore и сохранение демо-изоляции. Проверка полного импортированного набора дополнительно сверяет API, права трёх ролей, месячную аналитику, повтор импорта и перезапуск. Браузерная проверка выполнена на демонстрационном PostgreSQL-наборе. Живой аккаунт ZONT без токена не проверялся.

## Резервирование и откат

```powershell
backend/.venv/Scripts/python.exe -m app.storage.postgres_backup backup --directory outputs/postgres-backups/<new-pair-directory>
```

Копия содержит `auth.dump`, `ops.dump`, `pair.json` с ревизией и контрольными суммами. На время копирования приложение удерживает обе рабочие блокировки; новые записи ждут либо получают явную ошибку занятости. На локальном стенде сохранены пустая пара `outputs/postgres-backups/empty-working-pair`, копия перед демонстрационным импортом `outputs/postgres-backups/before-2000-import` и проверенное состояние после импорта `outputs/postgres-backups/after-2000-import`. Не передавайте дампы как отчёт: после заполнения они содержат реквизиты.

Для восстановления остановите API и фоновые процессы. Создайте **две новые пустые базы** на одном сервере, например `postcode_auth_recovery` и `postcode_ops_recovery`, с владельцем приложения. SQL администратора:

```sql
CREATE DATABASE postcode_auth_recovery OWNER postcode_app;
CREATE DATABASE postcode_ops_recovery OWNER postcode_app;
```

Задайте локальные `AUTH_DATABASE_DSN`/`OPS_DATABASE_DSN` на эти новые базы и выполните:

```powershell
backend/.venv/Scripts/python.exe -m app.storage.postgres_backup restore --directory outputs/postgres-backups/<pair-directory>
backend/.venv/Scripts/python.exe -m app.storage.postgres_cli check
pwsh -File scripts/dev.ps1
```

Восстанавливается только проверенная пара, затем применяются недостающие миграции и сверяются `employee_id`, версии реквизитов и ревизия. Проверено восстановление текущей схемы и копии до миграции `006_demo_dataset`. Для демонстрационной копии оставьте `DEMO_MODE=true`, `ZONT_MODE=demo`; для прежней реальной/пустой копии используйте соответствующую локальную конфигурацию. Не запускайте приложение между восстановлением auth и ops. `restore` отказывается перезаписывать существующие рабочие схемы. Схемные `*.down.sql` применяются в обратном порядке только на пустом тестовом стенде; демонстрационные записи не позволяют снять отметку происхождения обратной миграцией. Для заполненных баз нужен парный дамп. После новых записей простое включение старого JSON потеряет новые изменения, поэтому требуется парное восстановление или отдельный обратный перенос.

Остановить созданный локальный сервер после остановки приложения:

```powershell
& 'C:/Program Files/PostgreSQL/18/bin/pg_ctl.exe' -D outputs/postgres-local -m fast -w stop
```

Файловое демо запускается отдельно командой `pwsh -File scripts/zont_demo.ps1`. Подготовка выбирает JSON, demo ZONT и каталог `outputs/zont-demo`. При импорте демонстрационного набора в PostgreSQL встроенные роли получают тот же пароль `Postcode-Demo-2026`. При запуске приложения в деморежиме общим паролем заменяются прежние пароли активных профилей со стандартными логинами `demo-owner`, `demo-engineer` и `demo-employee`. В PostgreSQL сохраняются хеши паролей Argon2id.

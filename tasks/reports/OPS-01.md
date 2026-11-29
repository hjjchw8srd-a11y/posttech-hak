# OPS-01. Две роли и область доступа сети

**Статус — IN_REVIEW.** Рабочая ветка `alex017`, базовый коммит `e2e33ec`. Для интеграции поставки владелец согласовал одну синтетическую сеть на 2 000 ОПС. Эта задача определяет роли и область доступа. Фактический импорт поставки относится к OPS-02.

## Реализованные критерии

- Публичные роли и штатные профили входа — `employee` и `network_owner`. Сотрудник получает одно назначенное отделение. Владелец получает отделения с идентификатором его сети. Регион и сеть проверяются отдельно.
- Сервер назначает новому отделению сеть владельца. Созданное отделение доступно владельцу при следующем запросе. Чужое отделение возвращает `404`, даже когда оно находится в том же населённом пункте. Сотрудник получает `403` при попытке создать отделение.
- Владелец управляет сотрудниками своей сети и назначает им одно ОПС. Назначение чужого ОПС отклоняется. Создание другого владельца и изменение общих справочников закрыты для обеих ролей. Смена назначения сотрудника аннулирует его сессии и действующие предпросмотры импорта.
- Сотрудник вводит показания и посещаемость, импортирует показания и завершает назначенные работы. Владелец управляет приборами, тарифами и работами в своей сети. Интерфейс отражает эти права.
- Прежние JSON-снимки читаются. Исторические идентификаторы и роли сохраняются, а старый профиль и его сессия не дают права входа. Новый владелец получает права через явное назначение сети. В прежнем снимке без такого назначения доступен действующий сотрудник.

## Изменённые файлы

| Область | Файлы |
| --- | --- |
| Модель и область доступа | `backend/app/domain/{common,access,access_scope}.py`, `backend/app/repositories/__init__.py`, `backend/app/storage/{codec,validator}.py` |
| Роли, реестр и работы | `backend/app/schemas/auth.py`, `backend/app/seed/generator.py`, `backend/app/services/{auth,branches,maintenance,users}.py` |
| Контракт и документация | `contracts/openapi.json`, `frontend/src/shared/api/schema.d.ts`, `docs/{DATA_MODEL,ROLE_MATRIX}.md` |
| Интерфейс | `frontend/src/shared/lib/roles.ts`, `frontend/src/features/admin/{AdminPage,UsersTab}.tsx`, `auth/RequireAuth.tsx`, `analytics/RecommendationCard.tsx`, `branches/{BranchDetailPage.tsx,branchesApi.ts}`, `maintenance/{MaintenancePage.tsx,maintenanceApi.ts}`, `resources/{ResourcesPage.tsx,TariffsVisitorsTab.tsx,resourcesApi.ts}`. Пути модулей после `admin` относятся к `frontend/src/features/`. |
| Backend-проверки | `backend/tests/api/test_{analytics,auth,custom_fields,exports,imports,maintenance,media,registry,resources,scope}.py`, `backend/tests/contracts/test_{acceptance,runtime_parity}.py`, `backend/tests/domain/test_{analytics_domain,calculations,leaderboard}.py`, `backend/tests/seed/test_seed_generator.py`, `backend/tests/storage/test_json_uow.py` |
| Frontend-проверки | `frontend/src/tests/admin/admin.test.tsx`, `analytics/analytics.test.tsx`, `auth/authFlow.test.tsx`, `branches/branches.test.tsx`, `leaderboard/leaderboard.test.tsx`, `maintenance/maintenance.test.tsx`, `reports/reports.test.tsx`, `resources/resources.test.tsx`, `shared/queriesAndStates.test.tsx`. Пути относятся к `frontend/src/tests/`. |
| Браузерные сценарии | `tests/e2e/acceptance.spec.ts`, `tests/scripts/check_alim05_bugs.cjs` |

## Выполненные проверки

| Команда | Результат |
| --- | --- |
| `./backend/.venv/Scripts/python.exe -m pytest backend/tests -q --tb=line` | 100 прошли, один тест импорта упал. В тесте вход второй учётной записи происходил после предпросмотра и менял ревизию JSON. Обе учётные записи теперь входят до предпросмотра. |
| `./backend/.venv/Scripts/python.exe -m pytest backend/tests/api/test_imports.py -q --tb=short` | После исправления прошли все 3 теста импорта, включая оставшийся сценарий из полного прогона. |
| `./backend/.venv/Scripts/python.exe -m ruff check` и `-m ruff format --check` по изменённым Python-файлам | 29 файлов без замечаний. |
| `npm.cmd --prefix frontend run api:generate` и `npm.cmd --prefix frontend run api:check` | Типы обновлены и совпадают с OpenAPI. Для `api:check` использован временный путь без спецсимволов в имени. |
| `npm.cmd --prefix frontend test -- run --configLoader runner --maxWorkers 2 --reporter dot` | 48 тестов в 13 файлах прошли. |
| `npm.cmd --prefix frontend run lint`, `run typecheck`, `run build` | Все три команды завершились успешно. Vite сообщил о размере одного чанка сверх 500 кБ. |
| `git -c core.safecrlf=false diff --check` | Замечаний нет. |

Backend-тесты выполнялись с доступом к локальным сокетам Windows. В песочнице `TestClient` останавливался при создании пары сокетов для цикла `asyncio`. Чтение `data/demo-state.json` через `decode_snapshot_bytes` дополнительно проверено без записи. Снимок содержит 64 ОПС, среди старых профилей право входа осталось только у действующего сотрудника.

## Ограничения этапа

Рабочий `data/demo-state.json` и публичный ZIP сохранены. Синтетические тестовые снимки с двумя сетями используются для проверки изоляции. В обычной поставке будет одна согласованная сеть. Браузерные сценарии обновлены, Playwright не запускался. Подключение архива, расширенная форма ОПС, месячные квитанции, ролевой калькулятор и сравнительный лидерборд входят в следующие задачи.

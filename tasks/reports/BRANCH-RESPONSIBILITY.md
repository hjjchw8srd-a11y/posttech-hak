# Назначение ответственного за отделение

Дата: 29 ноября 2026. Статус: IN_REVIEW. Рабочая копия: .run-alim_05.

## Реализовано

Карточка показывает имя и статус ответственного, позволяет руководителю/региональному руководителю/администратору назначить одного действующего пользователя, изменить или снять назначение. Кандидаты вычисляются сервером из действующих прав доступа. Для сотрудника и эксплуатации — просмотр без изменения.

Использовано существующее поле responsible_user_ids, существующий PATCH с If-Match и журнал branch.update. Новая ручка GET responsible-users возвращает текущих ответственных и минимальные сведения о допустимых кандидатах. Прямой запрос с неподходящим, неизвестным или отключённым пользователем отклоняется. Нельзя создать новое назначение нескольких разных людей. Роль, branch_ids, region_ids, версия и активность пользователей не изменяются. После сохранения обновляются карточка, реестр, блок ответственного и производная аналитика.

Сохранена совместимость старой демокарточки с двумя ответственными: без миграции или удаления исходных значений. Новые назначения одиночные, а редактирование остальных полей старой карточки не блокируется. Это обнаружено существующим регрессионным тестом и учтено в реализации.

## Изменённые файлы

- backend/app/schemas/branches.py: два DTO чтения.
- backend/app/api/routes/branches.py: GET ответственного/кандидатов.
- backend/app/services/branches.py: фильтрация кандидатов и ограничение нового назначения, сохранение старого API и аудита.
- contracts/openapi.json и frontend/src/shared/api/schema.d.ts: синхронизированный контракт.
- frontend/src/features/branches/BranchResponsibilityPanel.tsx: форма, просмотр, снятие, обработка 412 без потери выбора; интеграция в BranchDetailPage.tsx.
- backend/tests/api/test_registry.py: реальные назначения, снятие, аудит, JSON-перечитывание, неизменность пользователей/области, запреты ролей и областей, inactive, неизвестный UUID, несколько людей, устаревшая версия.
- frontend/src/tests/branches/branches.test.tsx: назначение/снятие и повтор после 412; frontend/src/tests/admin/admin.test.tsx: mock нового GET для существующих сценариев.
- tests/scripts/check_branch_responsibility.cjs: браузерная проверка назначения, снятия, восстановления исходного значения и просмотра сотрудником.
- docs/BRANCH_RESPONSIBILITY.md и этот отчёт.

## Реальные проверки

- Реестр и runtime OpenAPI parity: 10 passed. Новые security-кейсы входят в этот прогон.
- Полный frontend: 51 passed, 13 файлов (`vitest --run --configLoader runner --maxWorkers=2 --testTimeout=15000`). Старая комплексная проверка администрирования при стандартном таймауте 5 секунд нестабильна под нагрузкой; отдельно 3 admin-теста прошли, полный набор с увеличенным временем тоже прошёл. Проверки поведения не отключались.
- typecheck, lint, api:check, build, ruff backend, git diff --check — PASS.
- Браузер `node tests/scripts/check_branch_responsibility.cjs` — PASS. Исходное назначение восстановлено, полные записи пользователей в JSON до/после равны. В живом снимке остались штатные сессии и записи аудита этих действий; версия проверенной карточки увеличилась, сброса данных не было.

Полный backend-прогон: 105 passed, 1 предупреждение зависимости TestClient/httpx; время 264,85 с. Команда: backend/.venv/Scripts/python.exe -B -m pytest -c backend/pyproject.toml backend/tests --basetemp ../outputs/local-alim_05/pytest-responsibility-all -q --tb=short.

Логи: Postcode/outputs/local-alim_05/responsibility-backend.log, responsibility-backend-all.log, responsibility-frontend-final.log, responsibility-admin.log, responsibility-build.log, responsibility-browser.log.

Исправленная версия доступна на http://127.0.0.1:15175. GitHub не обновлялся. БД и инфраструктура не добавлялись. Последующие этапы не запускались.

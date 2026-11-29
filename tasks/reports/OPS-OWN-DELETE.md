# Удаление собственных ОПС и анимации действий

Дата: 30.11.2026. Статус: IN_REVIEW.

Основа: последняя версия удалённой `alex017`, коммит `d1c86bce5cc22c10f4900365bb4256d787da2741`, полученная и сверенная через `FETCH_HEAD`. Изменения внесены локально в `.run-denis`; имя текущей локальной ветки осталось `denis`. Коммит и push не выполнялись.

## Результат и правила доступа

- Создание ОПС остаётся доступным только роли `network_owner` — руководителю/владельцу сети.
- В карточке собственного добавленного ОПС появилась кнопка «Удалить ОПС» с подтверждением.
- Используется существующий `DELETE /branches/{id}`: выполняется архивирование, а не физическое удаление. ОПС исчезает из рабочих списков, история остаётся в JSON.
- Автор создания фиксируется сервером в неизменяемом через API поле `created_by_user_id`. В ответах API поле доступно только для чтения; POST/PATCH с попыткой назначить автора отклоняются.
- При удалении backend сначала проверяет роль и область доступа, затем автора, версию паспорта и зависимости. Другой руководитель той же сети получает 403. Назначение ответственным не даёт права удаления и не расширяет доступ.
- Для старых ОПС без поля автора используется однозначная запись `branch.create` из серверного журнала аудита. Если автора установить нельзя, удаление запрещено. Исходные отделения датасета с `dataset_code` удалить нельзя.
- Существующие ограничения сохранены: действующий счётчик или незавершённая работа блокирует архивирование с 409. Устаревшая версия возвращает 412, в интерфейсе предлагается обновить паспорт.
- После успеха обновляются кэши списков ОПС, приборов, показаний, тарифов, посещаемости, работ и аналитики. Пользователь возвращается в реестр и видит подтверждение удаления.

## Анимации и доступность

- Появление формы нового ОПС, окна подтверждения и сообщения об успехе — 160 мс, прозрачность и смещение на 6 px.
- Отклик кнопок в группах действий и вкладок — 120 мс, изменение цвета и небольшое нажатие.
- Затухание карточки после подтверждённого сервером удаления — 140 мс, затем возврат в реестр.
- `prefers-reduced-motion: reduce` отключает эффекты и задержку перехода.
- Подтверждение использует нативный `dialog`: начальный фокус на «Отмена», Escape отменяет действие, после закрытия фокус возвращается на исходную кнопку. Пока запрос выполняется, повторное подтверждение и отмена заблокированы.
- Проверены настольное окно 1440×1000 и мобильное 360×800; окно помещается, горизонтального переполнения страницы нет.

## Изменённые файлы

- `backend/app/domain/common.py`, новый `backend/app/domain/branch_ownership.py`.
- `backend/app/schemas/branches.py`, `backend/app/services/branches.py`.
- `backend/app/storage/codec.py`, `backend/app/storage/validator.py`.
- `backend/tests/api/test_registry.py`.
- `contracts/openapi.json`, сгенерированный `frontend/src/shared/api/schema.d.ts`.
- `frontend/src/features/branches/branchesApi.ts`.
- `frontend/src/features/branches/BranchDetailPage.tsx`.
- `frontend/src/features/branches/BranchesRegistryPage.tsx`.
- Новый `frontend/src/features/branches/DeleteBranchDialog.tsx`.
- `frontend/src/final.css`, `frontend/src/tests/branches/branches.test.tsx`.

## Реальные проверки

Команды из `.run-denis`, backend с `PYTHONPATH=backend`:

- `backend/.venv/Scripts/python.exe -B -m pytest -c backend/pyproject.toml backend/tests/api/test_registry.py backend/tests/api/test_auth.py backend/tests/api/test_scope.py backend/tests/contracts/test_runtime_parity.py backend/tests/storage/test_json_uow.py backend/tests/storage/test_dataset_overlay.py --basetemp ../outputs/local-denis/fixes/pytest-branch-delete-verified -q --tb=short` — **45 passed**, 58.01 с. Предупреждение существующей библиотеки Starlette/httpx.
- `npm --prefix frontend run test -- run --configLoader runner --maxWorkers=2 --testTimeout=15000` — **65 passed**, 15 файлов.
- `npm --prefix frontend run lint` — PASS.
- `npm --prefix frontend run build -- --configLoader runner` — PASS, включая TypeScript. Существующее предупреждение о JS-чанке больше 500 kB.
- `npm --prefix frontend run api:check` — PASS.
- Ruff F-проверка изменённых Python-файлов — PASS.
- `git diff --check` — PASS.

Регрессионные проверки включают запрет подмены автора, повтор создания с Idempotency-Key, второго руководителя, сотрудника, смену ответственного, устаревшую версию, перезапуск с прежним JSON без нового поля, блокировки по счётчику и работе, скрытие кнопки у чужого и исходного ОПС, отмену и обработку 412 в интерфейсе.

Проверка Playwright на `http://127.0.0.1:15177`: создание синтетического ОПС через интерфейс с серверным автором; подтверждение и отмена через Escape; возврат фокуса; удаление с 204; исчезновение из реестра и 404 при повторном чтении; наличие архивной записи и автора в локальном JSON; запрет удаления исходного ОПС с 403; мобильное окно; отключение анимации при reduced motion. Ошибок JavaScript: 0.

Артефакты в основном каталоге `Postcode/outputs/local-denis/fixes`: `branch-delete-verified-backend.log`, `branch-delete-all-frontend.log`, `branch-delete-build.log`, `branch-delete-browser.json`, `branch-delete-dialog-desktop.png`, `branch-delete-dialog-mobile.png`.

## Ограничения и состояние среды

Реальная БД не использовалась, новые таблицы и инфраструктура не добавлялись. Backend перезапущен с `OPS_METADATA_RUNTIME=false`, существующие JSON-данные сохранены. Тестовые синтетические ОПС, созданные браузерной проверкой, архивированы; активных тестовых ОПС не оставлено. Старые записи без подтверждаемого автора не назначаются текущему пользователю автоматически.

Работа завершена и передана на визуальную проверку. Последующие задачи не запускались.

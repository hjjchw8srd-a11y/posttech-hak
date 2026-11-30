# Локальный запуск molget

Дата: 30.11.2026. Статус: IN_REVIEW.

- Получена ветка `molget` с GitHub, коммит `a1b54b35014c8b070458c9e4f0c2438b31ab52a3`.
- Создана отдельная рабочая копия `.run-molget` с detached HEAD. Исходники не изменены, `git status --short` пуст.
- Подключены существующие зависимости: lockfile frontend совпадает с подготовленным окружением, необходимые Python-модули доступны. Зависимости не обновлялись.
- Командой `python -B -m app.seed.dataset --synthetic-dir data/synthetic --data-dir ../outputs/local-molget/data` подготовлен отдельный JSON-снимок и индекс: 2 000 основных ОПС и 2 019 синтетических аналогов.
- Backend: `http://127.0.0.1:18053`. Frontend: `http://127.0.0.1:15178`. Используется отдельное имя cookie `postcode_molget_session`, PostgreSQL отключён.
- Первоначальный запуск Vite в ограниченном процессе завершился ошибкой доступа esbuild к зависимостям. Frontend запущен с необходимым доступом и отдельным кэшем через `outputs/local-molget/start-frontend.mjs`; файлы конфигурации ветки не менялись.
- Healthcheck backend и прокси frontend: 200. Проверка Playwright: вход 200, обзор 200, реестр показывает 20 строк первой страницы, ошибок JavaScript нет. Новые пользовательские ОПС и показания не создавались.
- Результаты, снимок экрана, PID процессов и журналы: `outputs/local-molget/{smoke.json,site.png,run.json,seed.log,backend.stdout.log,backend.stderr.log,frontend.stdout.log,frontend.stderr.log}`.
- Рабочая копия и пользовательские данные `alex017` сохранены. Коммит и push не выполнялись.

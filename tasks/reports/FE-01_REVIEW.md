# Code Review FE-01 — 26.11.2026

Решение Codex: CHANGES_REQUESTED. Основные компоненты и14 штатных тестов работают, но воспроизведены два дефекта жизненного цикла сессии. Production-код не менялся. Отдельные доказательные probes сохранены рядом с этим review, вне frontend/src и штатной тестовой конфигурации.

## F1 [P1] Ошибка logout скрывается локальным выходом, server cookie остаётся действующей
frontend/src/features/auth/AuthProvider.tsx:178–195; frontend/src/app/shell.tsx:41–59.

logout() очищает QueryClient и ставит unauthenticated в finally независимо от ответа сервера. При network/503/429 сервер мог не отозвать HttpOnly session. AppShell пытается показать logoutError, но уже потерял user и размонтирован/return null; пользователь видит вход, а при reload /auth/me снова авторизует его по прежней cookie. Нельзя выдавать неизвестный результат отзыва сессии за завершённый logout.

Воспроизведение: авторизован A; client.logout reject ApiClientError503; AuthProvider.status становится unauthenticated, при этом следующий getCurrentUser всё ещё возвращает A. Proof test успешно подтвердил этот дефект.

Исправить: successful logout204 или достоверный401 очищает локальную сессию/cache. При network/server/429 сохранять состояние сессии и показывать видимую ошибку/повтор; не прятать её за redirect. Если выбран режим локального скрытия чувствительных данных, это должно быть отдельное явное состояние «выход на сервере не подтверждён», а не успешный выход. Нельзя сохранять token в Web Storage или пытаться удалить HttpOnly cookie из JS.

Regression:503/network/429 logout → ошибка остаётся видимой, автоматического redirect как после успеха нет; server session остаётся активной до успешного retry. Повтор204 очищает cache и переводит на login; logout401 корректно очищает. Проверить реальный AppShell, а не только вызов callback.

## F2 [P1] Запоздалый bootstrap/refresh ответ заменяет новую личность
frontend/src/features/auth/AuthProvider.tsx:85–113,117–175; frontend/src/features/auth/DemoLoginPage.tsx:51–78; frontend/src/shared/api/client.ts unauthorized handler.

bootstrap /auth/me — прямой client request вне QueryClient; queryClient.clear() на login его не отменяет. AbortController effect отменяется только при unmount или смене client. /login доступен во время auth loading; можно войти B до завершения bootstrap A. Запоздалый ответ A затем бесконтрольно вызывает setAuthState и отображает A вместо B. Аналогично late401 может сбросить успешно начатую новую сессию; refreshUser не защищён от устаревших результатов. Backend права не повышаются, но frontend identity/role/nav/cache scope неверны.

Воспроизведение с deferred getCurrentUser: mount → login B успешно, UI user=B → resolve старого bootstrap с A → UI user=A. Proof test подтвердил смену. Это не тестовая случайность: тот же порядок возможен при медленной сети.

Исправить auth lifecycle generation/epoch или эквивалентную защиту, отменять устаревшие запросы и игнорировать результаты/401 из предыдущей сессии. Auth bootstrap, refresh, login/logout/expiry должны иметь согласованный порядок; cache reset не заменяет эту защиту. Контролы входа блокировать, когда это нужно для целостного сценария, но защита только кнопки не решает все гонки refresh/late401.

Regression с управляемым порядком promise: старые200 и401 после нового login не меняют B; refresh A после logout/смены пользователя не восстанавливает A; поздний unauthorized от предыдущей session не сбрасывает новую; текущий401 по-прежнему завершает актуальную сессию и чистит scoped cache. Полезны session-generation checks и AbortSignal; transport/HTTP contract менять не требуется.

## Независимые проверки Codex
- `npm run typecheck`: exit0.
- `npm run lint -- --max-warnings=0`: exit0.
- `npm run test -- --run src/tests/auth src/tests/shared --configLoader runner`: **3 files,14 tests passed**. Runner loader выбран для среды Codex вместо проблемного esbuild config bundling; исходный config не менялся.
- Отдельные доказательные probes: **1 file,2 tests passed** — они утверждают наличие НЕПРАВИЛЬНОГО текущего поведения, это не regression gate и после исправлений должны перестать подтверждаться.
- Repro files: tasks/reports/FE-01_REVIEW_PROBES.test.tsx и FE-01_REVIEW_PROBES.config.ts. Запуск из frontend: `npm run test -- --run --config ../tasks/reports/FE-01_REVIEW_PROBES.config.ts --configLoader runner`.
- Подготовка внешнего proof harness потребовала внешней загрузки React plugin и alias React из frontend; ранние ошибки resolution относились к review harness и не классифицировались как ошибки приложения. Конечный результат2 выполненных proof tests подтверждён.
- Vite build/full check и визуальный browser E2E не повторялись: frontend ещё не подключён к main/bootstrap по границам INT-01, модульные проверки и два дефекта достаточны для текущего review. Геометрия360/768/1440 здесь не подтверждена визуально. Полный check из отчёта Antigravity не записан как pass Codex.

## Область исправлений
Оставить FE-01 scope: AuthProvider/auth feature, AppShell/shared API при необходимости, tests/auth и tests/shared. Не менять backend/main.tsx/bootstrap.tsx/contracts/manifest/locks. Добавить нормальные regression tests внутри существующей области, которые ожидают корректное поведение; proof files не подключать к штатным scripts. После targeted checks/typecheck/lint/build обновить tasks/reports/FE-01.md, поставить IN_REVIEW и остановиться. FE-02 до повторной приёмки не начинать.

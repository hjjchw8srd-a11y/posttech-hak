Последняя приёмка backend: BE-03 DONE, C1 закрыто; BE-04 и BE-06 READY. Предыдущие статусы BE-03 CHANGES_REQUESTED исторические.

Последнее frontend review: FE-02 DONE, R1/R2 закрыты. Прежние записи о FE-02 CHANGES_REQUESTED исторические.

Текущий review: FE-01 DONE; FE-02 READY; BE-03 CHANGES_REQUESTED (C1 timezone). BE-04/BE-06 остаются BLOCKED. Более ранние статусы ниже исторические.

Актуальный review 26.11.2026: BE-02 DONE; BE-03 READY; FE-01 CHANGES_REQUESTED (F1/F2), FE-02 BLOCKED. Более ранние строки со стартовыми статусами — история.

Актуально после review BE-01 26.11.2026: BE-01 DONE, BE-02 READY. Статусы остальных задач не менялись; предыдущие записи о BE-01 CHANGES_REQUESTED исторические.

# Backlog и порядок выполнения

Все задачи P0, исполнитель Google Antigravity, review Codex. Реализация разрешается только отдельной командой владельца. READY — готовность задания. INT-00 принята (DONE); BE-01 и FE-01 READY; остальные BLOCKED до DONE зависимостей. Независимые потоки не разрешают субагентов.

| ID | Работа | Зависимости | Статус | Критерии |
|---|---|---|---|---|
| INT-00 | Основа, окружение и типы контракта | — | DONE | K6,K7 |
| BE-01 | JSON UnitOfWork и seed | INT-00 | DONE | K4,K6,K7 |
| BE-02 | Demo-session, RBAC и scope | BE-01 | DONE | K1,K6 |
| FE-01 | Оболочка, вход и API-клиент | INT-00 | DONE | K2,K7 |
| BE-03 | Реестр, справочники, поля, фото | BE-02 | DONE | K1,K3,K4,K6 |
| FE-02 | Реестр/карточка, администрирование | FE-01 | DONE | K2,K3,K4 |
| BE-04 | Ресурсы, тарифы и расчёты | BE-03 | DONE | K1,K5,K6 |
| BE-06 | Эксплуатация и напоминания | BE-03 | DONE | K1,K3,K6 |
| FE-03 | Ресурсы, импорт и работы UI | FE-01 | DONE | K1,K2,K3 |
| BE-05 | Импорт и экспорт | BE-04,BE-06 | DONE | K1,K4,K6 |
| BE-07 | Аналитика, рекомендации, рейтинги | BE-04,BE-06 | DONE | K4,K5,K6 |
| FE-04 | Обзор, аналитика, рейтинг, отчёты | FE-01 | DONE | K2,K4,K5 |
| INT-01 | Реальное API wiring и композиция | BE-05,BE-07,FE-02,FE-03,FE-04 | DONE | K1,K4,K6,K7 |
| INT-02 | Контрактная и E2E приёмка | INT-01 | READY | K1–K7 |

K1 польза20%; K2 UX20%; K3 гибкость15%; K4 масштаб15%; K5 аналитика15%; K6 корректность10%; K7 запуск5%.

Волны: INT-00 → BE-01 + FE-01 → BE-02 и FE-02/03/04 → BE-03 → BE-04 + BE-06 → BE-05 + BE-07 → INT-01 → INT-02. Один исполнитель идёт последовательно. FE02/03/04 владеют разными feature directories, backend не нужен для их компонентных тестов (MSW только в tests). Production UI всегда вызывает реальный API и отображает error, не скрытый mock.

BE-05 formatters exports consumption/leaderboard используют ReportingService protocol; конечное wiring BE-07 выполняет INT-01. Только INT-00 и затем INT-01 владеют общими composition roots, manifests, locks и генерируемыми types. Feature tasks экспортируют router/route objects, не меняют чужую регистрацию.

P1 после обязательного MVP и отдельного выбора: улучшения UX и дополнительные аналитические разрезы. Базовые mobile360/a11y/error states входят в P0. P2 OCR/LLM/прогнозы/планы не назначены. Этап4 БД/Docker/VPS и этап5 публикация/сдача требуют разрешений. Отчёты tasks/reports/<ID>.md, исполнитель ставит IN_REVIEW; DONE — только после review Codex.

Review 26.11.2026: INT-00 CHANGES_REQUESTED, см. tasks/reports/INT-00_REVIEW.md. Следующий запуск — исправления INT-00, а не BE-01/FE-01.


Актуальное решение 26.11.2026 после повторного review: INT-00 DONE; BE-01 и FE-01 READY. Предыдущая запись CHANGES_REQUESTED историческая. См. tasks/reports/INT-00_REREVIEW.md.


Review BE-01 26.11.2026: CHANGES_REQUESTED по tasks/reports/BE-01_REVIEW.md; BE-02 остаётся BLOCKED. Состояние независимой FE-01 не изменено.






















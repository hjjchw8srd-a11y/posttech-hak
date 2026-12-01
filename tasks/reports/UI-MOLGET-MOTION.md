# UI-MOLGET-MOTION

Статус IN_REVIEW. База molget 1abe93c, актуальность проверена git fetch origin molget 30.11.2026.

Изменены frontend/src/features/analytics/BenefitCalculator.tsx, OverviewCharts.tsx, frontend/src/final.css. Добавлен frontend/src/shared/lib/useReducedMotion.ts.

Исправлена причина смещения ОПС — обычный input без field-input и подписи без field-group. Все поля калькулятора используют единый шаблон, высоту 44 px и радиус 12 px. Добавлены плавное появление карточек, результатов, раскрываемых блоков и подсказок, динамические тени по hover/focus. Линия Recharts строится за 700 мс при получении данных. Изменение системного prefers-reduced-motion отслеживается подпиской, анимации отключаются.

Проверки выполнены

- npm run typecheck — exit 0.
- npm run lint — exit 0.
- npm run build — exit 0 после разрешения чтения зависимостей через junction. Предупреждение Vite о чанке свыше 500 kB сохраняется.
- npm test -- --run src/tests/analytics/analytics.test.tsx src/tests/analytics/monthInput.test.tsx — 7 passed.
- git diff --check — exit 0.
- Playwright visual-check.mjs — обзор, калькулятор, отделения, ресурсы, эксплуатация и рейтинг на 1440/768/360 px, без pageerror и переполнения документа. В первом проходе часть снимков калькулятора захватила загрузку сессии. responsive-check.mjs повторно дождался формы и подтвердил 5 полей на всех трёх ширинах, без переполнения. Верхние четыре поля на 1440 px имеют одинаковую координату Y и высоту 44 px.
- В браузере проверен график обзора после загрузки данных. Снимки outputs/local-molget/calculator-1440.png, calculator-768.png, calculator-360.png, overview-updated.png просмотрены.
- При reduced motion CSS animation-name равен none.

Результат доступен http://127.0.0.1:15178/. Анимация показывает получение существующих данных и смену фильтров. Поток телеметрии не подключался. Backend и данные не менялись, commit/push не выполнялись.

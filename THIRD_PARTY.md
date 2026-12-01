# Сторонние зависимости и лицензии (THIRD_PARTY)

Все зависимости проекта «Почта. Энергоконтроль» используют свободные OSI-совместимые лицензии. Проприетарные и copyleft (GPL/AGPL) пакеты не используются.

## Backend (Python 3.12, `backend/requirements.lock`)

| Пакет | Версия | Назначение | Лицензия |
|---|---|---|---|
| fastapi | 0.165.0 | REST API фреймворк | MIT |
| uvicorn | 0.54.0 | ASGI-сервер | BSD-3-Clause |
| pydantic | 2.14.4 | Валидация схем и DTO | MIT |
| pydantic-settings | 2.16.3 | Конфигурация из окружения | MIT |
| portalocker | 3.2.0 | Межпроцессная блокировка JSON | BSD-3-Clause |
| openpyxl | 3.1.5 | Чтение и экспорт XLSX | MIT |
| python-multipart | 0.0.34 | Обработка multipart/form-data | Apache-2.0 |
| pillow | 12.3.0 | Безопасная обработка изображений | MIT-CMU |
| pytest | 9.2.0 | Тестирование backend | MIT |
| httpx | 0.28.1 | HTTP-клиент для тестов | BSD-3-Clause |
| ruff | 0.17.6 | Линтер Python | MIT |
| openapi-spec-validator | 0.9.0 | Валидация OpenAPI 3.1 | Apache-2.0 |
| jsonschema | 4.26.0 | Валидация JSON Schema | MIT |

Транзитивные пакеты Python (`annotated-doc`, `annotated-types`, `anyio`, `attrs`, `certifi`, `click`, `colorama`, `et_xmlfile`, `h11`, `httpcore`, `idna`, `iniconfig`, `jsonschema-path`, `jsonschema-specifications`, `lazy-object-proxy`, `openapi-schema-validator`, `opentelemetry-api`, `packaging`, `pathable`, `pluggy`, `pydantic_core`, `pygments`, `python-dotenv`, `pywin32`, `PyYAML`, `referencing`, `rfc3339-validator`, `rpds-py`, `six`, `starlette`, `typing-inspection`, `typing_extensions`) используют лицензии MIT, BSD-2-Clause, BSD-3-Clause, Apache-2.0, MPL-2.0, PSF / PSF-2.0.

## Frontend (Node.js 24, `frontend/package-lock.json`)

| Пакет | Версия | Назначение | Лицензия |
|---|---|---|---|
| react | 19.3.1 | UI-библиотека | MIT |
| react-dom | 19.3.1 | DOM-рендеринг React | MIT |
| react-is | 19.3.1 | Утилиты React для Recharts | MIT |
| react-router | 7.18.7 | Маршрутизация SPA | MIT |
| @tanstack/react-query | 5.108.4 | Серверное состояние и кэш | MIT |
| recharts | 3.11.1 | Графики и диаграммы | MIT |
| lucide-react | 0.468.0 | Иконки интерфейса | ISC |
| clsx | 2.1.1 | Композиция CSS-классов | MIT |
| tailwind-merge | 2.6.2 | Объединение Tailwind-классов | MIT |
| tailwindcss | 4.3.5 | Утилитарные стили | MIT |
| @tailwindcss/vite | 4.3.5 | Плагин Tailwind для Vite | MIT |
| typescript | 5.7.3 | Статическая типизация | Apache-2.0 |
| vite | 7.3.8 | Сборщик и dev-сервер | MIT |
| @vitejs/plugin-react | 5.2.0 | Поддержка React в Vite | MIT |
| vitest | 5.1.2 | Модульные и компонентные тесты | MIT |
| @testing-library/react | 16.3.3 | Тестирование компонентов React | MIT |
| @testing-library/jest-dom | 6.9.1 | DOM-матчеры для тестов | MIT |
| @testing-library/user-event | 14.6.13 | Симуляция действий пользователя | MIT |
| jsdom | 25.0.1 | Среда DOM для Vitest | MIT |
| @playwright/test | 1.65.1 | E2E-тестирование | Apache-2.0 |
| openapi-typescript | 7.13.0 | Генерация TypeScript-типов из OpenAPI | MIT |
| msw | 2.15.0 | Моки API только для тестов | MIT |
| eslint | 9.39.5 | Линтер JS/TS | MIT |
| @eslint/js | 9.39.5 | Базовые правила ESLint | MIT |
| typescript-eslint | 8.74.0 | Поддержка TypeScript в ESLint | MIT |
| eslint-plugin-react-hooks | 5.2.0 | Правила React Hooks | MIT |
| eslint-plugin-react-refresh | 0.4.26 | Правила React Refresh | MIT |
| globals | 17.14.0 | Глобальные переменные ESLint | MIT |

Проверка всех установленных транзитивных зависимостей в `frontend/node_modules` (380 уникальных записей лицензий) подтвердила использование только свободных лицензий (`MIT`, `ISC`, `BSD`, `Apache-2.0`, `0BSD`, `BlueOak-1.0.0`, `CC0-1.0`, `CC-BY-4.0`, `MPL-2.0`, `Python-2.0`, `Unlicense`).

## Карта сети

- Leaflet 1.9.4 — BSD-2-Clause; @types/leaflet 1.9.21 и @types/geojson — MIT. Библиотека поставляется локально через сборку, внешние тайлы и API-ключи не используются.
- Границы регионов: [geoBoundaries gbOpen](https://www.geoboundaries.org/api/current/gbOpen/RUS/ADM1/), OpenStreetMap / Wambacher, `RUS-ADM1-28173009`, ODbL 1.0. Локальная производная база `frontend/public/geo/russia-regions.geojson` распространяется на условиях [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Сохранены атрибуция на карте, исходная метаинформация и параметры упрощения. Центры восьми населённых пунктов из OpenStreetMap также распространяются по ODbL; ссылки на объекты сохранены в `frontend/public/geo/legacy-city-sources.json`.
- Источники и точность координат описаны в [NETWORK_MAP.md](docs/NETWORK_MAP.md). Компоненты авторской карты и географические данные имеют раздельные условия лицензирования.

## Типографика

Используется системный стек шрифтов `Arial, sans-serif` в соответствии с `docs/DESIGN_SYSTEM.md`; сторонние шрифты в текущем пакете не распространяются.

## Логотип интерфейса
frontend/public/brand/russian-post.svg — АО Почта России. Источник: https://commons.wikimedia.org/wiki/File:Russian_Post_wordmark.svg (PD-textlogo по карточке источника). Сохранён локально для демонстрационного интерфейса.

# INT-01 — окончательная приёмка Codex, 26.11.2026

Решение: DONE. R1/R2/R3 закрыты в рамках согласованного review. Production-код в этом review не изменялся.

## Проверка последнего R2

Request minimum/maximum теперь сравниваются в обе стороны, response — по направленной совместимости. Regression раздельно проверяет minimum=2 и maximum=99 у limit. Глобальный пропуск maxLength=2000 удалён; исключения отсутствующих metadata перечислены по method/path/field, добавлены негативные проверки удаления maxLength у sort, ImportErrorDTO.message и незарегистрированных полей request/response. Добавлены поведенческие проверки custom validators адреса, оборудования и задачи.

Приёмка не означает побайтовую идентичность OpenAPI: явно перечисленные различия metadata custom validators/сериализованных response остаются. Схемы не заменяют поведенческую приёмку всех сценариев; её выполняет INT-02. Не расширять списки исключений автоматически ради зелёного теста.

## Независимые результаты Codex

- pytest -c backend/pyproject.toml backend/tests/contracts/test_runtime_parity.py backend/tests/api/test_maintenance.py -q --tb=short -p no:cacheprovider с отдельным basetemp: 7 passed, 1 warning in 18.52s.
- backend/.venv/Scripts/ruff.exe check backend: All checks passed.
- AST/tokenize test_runtime_parity.py: 0 comments/docstrings.

Запуск bundled Python 3.12 с зависимостями backend/.venv через site.addsitedir из-за sandbox. Полный scripts/check.ps1 в этом review не повторялся. 93 backend / 44 frontend passed и build — результаты исполнителя; целевые результаты выше проверены Codex. Оставшееся предупреждение Starlette TestClient/httpx не блокирует эту приёмку.

## Следующий этап

INT-02 READY, запуск только после явной команды владельца. Следовать tasks/integration/INT-02.md и docs/TEST_PLAN.md: реальный браузер, изолированный временный JSON, 5 ролей и scope negatives, import/restart, пользовательские поля, 3 уровня рейтинга/экспорты, screenshots 360/768/1440, keyboard/zoom. Production-дефекты возвращать Tech Lead, не чинить соседние features и не менять контракт. Остановиться на IN_REVIEW с реальными доказательствами и честным списком непроверенного. Без БД, Docker, VPS, push и субагентов.

# INT-01 — повторная проверка R2/R3, 26.11.2026

Решение: CHANGES_REQUESTED. R1 и R3 закрыты. Осталась только доработка R2 в test_runtime_parity.py. Production-код не менялся; INT-02 BLOCKED.

## R3 принято

read_notification получает обязательный строгий EmptyDTO, прежнее исключение KNOWN_BE06_EMPTY_REQUEST_BODY_GAP удалено. Проверки отсутствующего/пустого/лишнего тела и успешного {} присутствуют. Изменения maintenance test ограничены json={} для существующих вызовов.

## R2 — два оставшихся пропуска (P2)

1. _compare_constraints проверяет числовые границы только на ослабление. Для request ужесточение также несовместимо: ранее допустимые входы перестают приниматься. Подтверждено полным вызовом _assert_openapi_schema_parity: в копии runtime GET /api/v1/branches параметр limit изменён с minimum=1/maximum=100 на minimum=2/maximum=99 — assertion НЕ срабатывает. При is_request=True сравнивать границы на эквивалентность (после нормализации) в обе стороны. Для response допустимо сохранять направленную совместимость.

2. Ветка `if spec_max_len != 2000` молча разрешает исчезновение maxLength=2000 для любого входа/выхода. Диагностический вызов _compare_schemas со строковым request, maxLength=2000 в spec и отсутствующим maxLength в runtime возвращает []. Убрать глобальное исключение. Если runtime metadata не публикует ограничения custom validator, зафиксировать конкретные schema/route/field и поведенческую проверку соответствующего ограничения; не разрешать все поля только по совпадению числа 2000. Для уже публикуемого maxLength его удаление должно обнаруживаться regression-тестом.

Объём исправления: только comparator, его негативные проверки и необходимые точные поведенческие доказательства в уже разрешённом test_runtime_parity.py. Новая бизнес-логика, изменение контрактов и расширение production-области не требуются. Добавить regression на limit minimum=2 и maximum=99 раздельно и на maxLength=2000.

## Фактические проверки

- test_runtime_parity.py + test_maintenance.py: 7 passed, 1 warning in 18.86s.
- ruff check backend: All checks passed.
- Отдельная диагностическая мутация полного runtime-документа: сужение limit 1..100 → 2..99 пропущено parity.
- Backend запускался bundled Python 3.12 с зависимостями backend/.venv через site.addsitedir. Полный check.ps1 не повторялся; 93 backend / 44 frontend passed — отчёт исполнителя.

После исправления только оставшегося R2 выполнить целевые проверки и check.ps1, обновить отчёт, остановиться на IN_REVIEW. Не начинать INT-02.

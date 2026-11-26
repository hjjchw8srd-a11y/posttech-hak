# Будущий переход на PostgreSQL — не выполнять

Триггер: отдельное разрешение владельца после этапа3; сейчас не устанавливать драйверы/ORM/БД/Docker. Repository Protocols, UnitOfWork и DTO не меняются. JsonUnitOfWork меняется на транзакционный SQL адаптер; Decimal→NUMERIC, UUID→UUID, даты→timestamptz, версии→optimistic lock, unique/FK→constraints. Dynamic values — типизированные rows; snapshot revision — monotonic revision table в той же транзакции.

План: backup JSON и media; validate schema/FK; dry-run importer preserve IDs/versions/audit; import transaction; сверить counts, суммы и контрольные расчёты/рейтинги на одинаковой clock/methodology; dual-adapter repository conformance tests; maintenance window freeze writes; финальный импорт; переключение config; smoke/restart. Никаких dual writes. Rollback до новых SQL mutations — старый JSON backup; после новых mutations сначала экспорт согласованного snapshot, без потери данных. Формат API/permissions и domain неизменны.

1С: будущий adapter использует документированный REST с external_id/idempotency и отдельной авторизацией; наличие REST сейчас не означает работающую интеграцию.

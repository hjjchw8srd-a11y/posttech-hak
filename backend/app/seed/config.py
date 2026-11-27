from decimal import Decimal
from uuid import UUID, uuid5

DEFAULT_SEED = 20261125
SEED_VERSION = 1
METHODOLOGY_VERSION = "1"
DEFAULT_AS_OF_ISO = "2026-11-25T09:00:00Z"
SEED_UUID_NAMESPACE = UUID("7f3b8c2a-4d5e-5a1b-9c3d-8e2f4a6b7c9d")
DEFAULT_TIMEZONE = "Europe/Moscow"

SEED_MONTHS: tuple[str, ...] = (
    "2025-11",
    "2025-12",
    "2026-01",
    "2026-02",
    "2026-03",
    "2026-04",
    "2026-05",
    "2026-06",
    "2026-07",
    "2026-08",
    "2026-09",
    "2026-10",
)

HEAT_SEASONAL_FACTORS: tuple[Decimal, ...] = (
    Decimal("1.2"),
    Decimal("1.4"),
    Decimal("1.5"),
    Decimal("1.4"),
    Decimal("1.1"),
    Decimal("0.7"),
    Decimal("0.3"),
    Decimal("0.2"),
    Decimal("0.2"),
    Decimal("0.3"),
    Decimal("0.7"),
    Decimal("1.0"),
)


def deterministic_uuid(entity_type: str, stable_key: str) -> UUID:
    return uuid5(SEED_UUID_NAMESPACE, f"{entity_type}:{stable_key}")

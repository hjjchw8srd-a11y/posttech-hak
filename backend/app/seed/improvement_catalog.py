import json
from functools import lru_cache
from pathlib import Path

from app.schemas.improvements import CatalogParameter, ImprovementItem

CATALOG_VERSION = "2026-12-01.1"

PARAMETERS = {
    "power": (
        ("before_w", "Мощность в текущем (или обычном новом) режиме", "Вт"),
        ("after_w", "Мощность после меры", "Вт"),
        ("hours", "Часы работы за год до меры", "ч"),
        ("after_hours", "Часы работы за год после меры (по умолчанию прежние)", "ч"),
    ),
    "flow": (
        ("before_lpm", "Расход до меры", "л/мин"),
        ("after_lpm", "Расход после меры", "л/мин"),
        ("minutes", "Время подачи на точку за год", "мин"),
    ),
    "boiler": (
        ("heat_kwh", "Годовая полезная тепловая нагрузка на котёл", "кВт·ч"),
        ("before_eff", "Сезонный КПД до меры на выбранной базе", "доля"),
        ("after_eff", "Сезонный КПД после меры на той же базе", "доля"),
        ("gas_kwh_m3", "Теплота сгорания газа на той же базе", "кВт·ч/м³"),
    ),
    "infiltration": (
        ("before_m3h", "Входящий воздух до меры", "м³/ч"),
        ("after_m3h", "Входящий воздух после меры", "м³/ч"),
        ("degree_hours", "Сумма разностей температур за рабочие часы отопления", "°C·ч/год"),
        ("eff", "Сезонный КПД источника (для газа или электричества)", "доля"),
        ("gas_kwh_m3", "Теплота сгорания газа", "кВт·ч/м³"),
    ),
}


@lru_cache(maxsize=1)
def improvement_catalog() -> dict[str, ImprovementItem]:
    path = Path(__file__).with_suffix(".json")
    return {
        row["id"]: ImprovementItem(
            **row,
            parameters=tuple(
                CatalogParameter(key=key, label=label, unit=unit)
                for key, label, unit in PARAMETERS.get(row["method"], ())
            ),
        )
        for row in json.loads(path.read_text(encoding="utf-8"))
    }

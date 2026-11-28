import json
from pathlib import Path

from tools.energy_dataset_v2.config import DatasetV2Config, V2_PUBLIC_TABLE_SCHEMAS
from tools.energy_dataset_v2.validate import ValidationV2Report


def write_data_dictionary_v2(output_dir: Path, config: DatasetV2Config) -> None:
    lines = [
        "# Словарь данных эталона `energy_v2`",
        "",
        "Все таблицы и сущности данного набора полностью **синтетические** (`is_synthetic = true`).",
        f"Горизонт наблюдений: `[{config.start_date.isoformat()}, {config.end_date.isoformat()})` (1 096 дней, 36 месяцев).",
        f"Координаты населённых пунктов заданы на уровне центроидов (`coord_precision = {config.coord_precision_label}`).",
        "",
        "## Маркеры неприменимости",
        "- `not_applicable` — атрибут не применим к данному типу объекта, инженерной системе или схеме оплаты.",
        "- `no_roof` — у встроенного помещения нет крыши в тепловом контуре (`roof_in_thermal_envelope = false`).",
        "- `no_tambour` — на входе отсутствует тамбур (`has_vestibule = false`).",
        "- `0` / `0.00` — физически применимый числовой показатель равен нулю (например, нет ворот или отсутствует тепловая завеса).",
        "",
        "## Публичные таблицы (`public/`)",
    ]
    for table_name, columns in V2_PUBLIC_TABLE_SCHEMAS.items():
        lines.append(f"### `{table_name}`")
        lines.append("Поля: " + ", ".join(f"`{col}`" for col in columns))
        lines.append("")

    lines.extend(
        [
            "## Таблицы оценки (`evaluation/`)",
            "- `branches_full_truth.csv` — скрытые истинные множители эффективности, предельной мощности котла/системы и базовых параметров.",
            "- `admissible_universe.csv` — допустимость ОПС и интервалов для задач прогнозирования и peer-сравнений с кодами исключения (`electric_heating`, `no_heat_meter`, `shared_meter`, `heat_and_dhw`, `branch_inactive`).",
            "- `missing_readings_truth.csv` — истинные значения умышленно скрытых показаний счётчиков.",
            "- `scenarios_truth.json` — эталонные контрольные сценарии и результаты парных физических проверок `ceteris paribus`.",
        ]
    )
    (output_dir / "DATA_DICTIONARY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_assumptions_v2(
    output_dir: Path,
    config: DatasetV2Config,
    scenarios_truth: dict[str, object],
) -> None:
    sc_names = ", ".join(sorted(scenarios_truth.keys()))
    lines = [
        "# Допущения и физическая модель эталона `energy_v2`",
        "",
        "1. Набор сгенерирован полностью синтетически без использования реальных персональных, договорных или коммерческих данных.",
        f"2. Чистый эталон `energy_v2` содержит 0% пропусков в обязательных (`core`, `core_flag`) и чистых вторичных полях паспортов для {config.total_branches} ОПС в {config.total_locations} населённых пунктах.",
        "3. Склады (`object_type = warehouse`) не разбиваются на комнаты в `rooms.csv`; для них телеметрия температуры фиксируется в `heat_room_temperatures.csv` с `room_id = WAREHOUSE_MAIN`.",
        "4. Для не-складов характеристики `total_area_m2`, `heated_area_m2`, `total_volume_m3`, `heated_volume_m3`, `avg_ceiling_height_m` и `heater_units_count` строго согласованы с суммой записей `rooms.csv`.",
        "5. Недотоп (`underheating`) не снижает уставку `target_indoor_temp_c` — снижается только фактическая температура воздуха (`actual_work_temp_c`, `actual_nonwork_temp_c`).",
        "Материалы крыши, пола и утеплителя дополнительно меняют коэффициент теплопотерь небольшими множителями из physics.py. Это экспертные допущения синтетической модели при условно одинаковых прочих характеристиках, без заявления нормативных характеристик конкретных изделий.",
        "Потребность при перетопе ограничивается доступной суточной мощностью до расчёта поставленного тепла и фактической температуры.",
        "6. Неработающая тепловая завеса (`has_heat_curtain = true`, `curtain_operational = false`) сохраняет установленную мощность `curtain_installed_power_kw > 0`, но не снижает теплопотери от открытых дверей и ворот.",
        "7. Для новых отделений (`active_from > 2023-01-01`) прибор учёта имеет `installed_before_2023 = false`, а договора, показания, часы работы и температуры ведутся начиная с `active_from`.",
        f"8. Заложенные сценарии и парные проверки: `{sc_names}`.",
    ]
    (output_dir / "ASSUMPTIONS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_validation_report_v2(
    output_dir: Path,
    report: ValidationV2Report,
    seed: int,
    paired_checks: dict[str, object],
    manifest_info: dict[str, object] | None = None,
) -> None:
    status_str = "PASS" if report.passed else "FAIL"
    lines = [
        f"# Отчёт валидации `energy_v2` — {status_str}",
        "",
        f"- Seed генерации: `{seed}`",
        f"- Итого нарушений: `{report.total_violations}`",
        "",
        "## Проверки правил",
    ]
    for rule_name, count in report.rule_violations.items():
        lines.append(f"- `{rule_name}`: `{count}`")

    lines.extend(["", "## Метрики покрытия и масштаба"])
    for key, val in report.metrics.items():
        lines.append(f"- `{key}`: `{val}`")

    lines.extend(["", "## Парные физические проверки (`ceteris paribus`)"])
    for name, payload in paired_checks.items():
        lines.append(f"- `{name}`: `{json.dumps(payload, ensure_ascii=False)}`")

    if manifest_info is not None:
        lines.extend(
            [
                "",
                "## Воспроизводимость и архив",
                f"- Архив: `{manifest_info.get('archive_filename', '')}`",
                "- Итоговый SHA-256 архива указан во внешнем `manifest.json`.",
            ]
        )

    (output_dir / "VALIDATION_REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    report_payload = report.to_dict()
    report_payload["input_dir"] = "energy_v2"
    (output_dir / "validation_report.json").write_text(
        json.dumps(report_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

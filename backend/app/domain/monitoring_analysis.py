from collections import defaultdict
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from statistics import median

from app.domain.clock import resolve_timezone
from app.schemas.zont import FindingDetail, MonitorRules, Observation


def daily_consumption(readings: list[Observation], timezone: str):
    zone = resolve_timezone(timezone)
    points = sorted(
        (r for r in readings if r.quality == "good" and r.value is not None), key=lambda r: r.at
    )
    boundaries = {}
    for point in points:
        local = point.at.astimezone(zone)
        if local.hour == 0 and local.minute == 0 and local.second == 0:
            boundaries[local.date()] = point
    result = []
    for day, start in sorted(boundaries.items()):
        end = boundaries.get(day + timedelta(days=1))
        if end is None or end.value < start.value:
            continue
        interval = [p for p in points if start.at <= p.at <= end.at]
        if any(
            right.value < left.value or (right.at - left.at).total_seconds() > 7200
            for left, right in pairwise(interval)
        ):
            continue
        result.append((day, end.value - start.value, end.at))
    return result


def analyze_readings(
    readings: list[Observation],
    rules: MonitorRules,
    timezone: str,
    now: datetime,
    last_reading: float | None,
    registered: float,
    schedule=(),
):
    latest = {}
    grouped = defaultdict(list)
    for row in sorted(readings, key=lambda r: r.at):
        if row.at <= now:
            key = (row.metric, row.channel)
            grouped[key].append(row)
            latest[key] = row
    findings = {}
    evaluated = set()

    def add(
        key,
        metric,
        title,
        severity,
        actual,
        expected=None,
        lower=None,
        upper=None,
        unit="",
        cause="Возможное отклонение режима оборудования.",
        recommendation="Сверьте показания и выполните осмотр оборудования.",
        deviation=None,
        method="Правило оборудования",
    ):
        findings[key] = (
            title,
            severity,
            FindingDetail(
                metric=metric,
                actual=actual,
                expected=expected,
                lower=lower,
                upper=upper,
                deviation_pct=deviation,
                unit=unit,
                possible_cause=cause,
                recommendation=recommendation,
                method=method,
                analysis_at=now,
            ),
        )

    age = max(0, now.timestamp() - (last_reading if last_reading is not None else registered))
    evaluated.add("monitor:connection")
    if age > rules.stale_seconds:
        add(
            "monitor:connection",
            "connection",
            "Нет свежих показаний контроллера",
            "critical" if age > 2 * rules.stale_seconds else "warning",
            round(age),
            upper=rules.stale_seconds,
            unit="с",
            cause="Возможен сбой связи или питания шлюза.",
            recommendation=(
                "Проверьте связь, питание и время последнего пакета. Не считайте расход нулевым."
            ),
        )

    for (metric, channel), row in latest.items():
        prefix = f"monitor:{metric}:{channel}"
        fresh = (now - row.at).total_seconds() <= rules.stale_seconds
        missing_key = prefix + ":missing"
        evaluated.add(missing_key)
        if not fresh or row.quality != "good" or row.value is None:
            add(
                missing_key,
                metric,
                "Нет достоверного показания датчика",
                "warning",
                None,
                cause="Датчик не передаёт свежие достоверные данные.",
                recommendation="Проверьте подключение датчика и его отметку времени.",
            )
            continue
        value = row.value
        key = prefix + ":range"
        evaluated.add(key)
        if metric == "room_c" and not rules.room_min <= value <= rules.room_max:
            add(
                key,
                metric,
                "Падение температуры помещения" if value < rules.room_min else "Перегрев помещения",
                "critical"
                if value < rules.room_min - 3 or value > rules.room_max + 5
                else "warning",
                value,
                lower=rules.room_min,
                upper=rules.room_max,
                unit="°C",
                cause="Возможно изменение отопления, открытое окно или ошибка датчика.",
                recommendation="Сверьте температуру независимым прибором и проверьте отопление.",
            )
        if metric == "supply_c" and value > rules.supply_max:
            add(
                key,
                metric,
                "Перегрев теплоносителя",
                "critical",
                value,
                upper=rules.supply_max,
                unit="°C",
                recommendation=(
                    "Действуйте по инструкции оборудования; проверьте циркуляцию и датчик."
                ),
            )
        if metric == "boiler_error" and value != 0:
            add(
                key,
                metric,
                "Сигнал ошибки котла",
                "critical",
                value,
                expected=0,
                cause="Контроллер передал признак аварии; причина требует проверки.",
                recommendation="Проверьте код на котле и следуйте инструкции изготовителя.",
            )
        target = latest.get(("target_c", ""))
        target_key = prefix + ":target"
        if (
            metric == "room_c"
            and target
            and target.value is not None
            and (now - target.at).total_seconds() <= rules.stale_seconds
        ):
            evaluated.add(target_key)
            if abs(value - target.value) > rules.target_tolerance:
                add(
                    target_key,
                    metric,
                    "Температура отличается от заданной",
                    "warning",
                    value,
                    expected=target.value,
                    unit="°C",
                    recommendation="Проверьте уставку, режим отопления и размещение датчика.",
                )
        jump_key = prefix + ":jump"
        evaluated.add(jump_key)
        valid = [
            p for p in grouped[(metric, channel)] if p.quality == "good" and p.value is not None
        ]
        if metric.endswith("_c") and len(valid) >= 2:
            previous = valid[-2]
            if (row.at - previous.at).total_seconds() <= 3600 and abs(
                value - previous.value
            ) > rules.jump_c:
                add(
                    jump_key,
                    metric,
                    "Резкий скачок температуры",
                    "warning",
                    value,
                    expected=previous.value,
                    unit="°C",
                    cause="Возможен скачок режима или ошибка датчика.",
                )
        if metric in {"burner_running", "heating_active"}:
            work_key = prefix + ":duration"
            evaluated.add(work_key)
            continuous = []
            for point in reversed(valid):
                if point.value != 1 or (
                    continuous
                    and (continuous[-1].at - point.at).total_seconds() > rules.stale_seconds
                ):
                    break
                continuous.append(point)
            hours = (row.at - continuous[-1].at).total_seconds() / 3600 if continuous else 0
            if hours > rules.heating_hours:
                add(
                    work_key,
                    metric,
                    "Продолжительная работа отопления",
                    "warning",
                    hours,
                    upper=rules.heating_hours,
                    unit="ч",
                )
        if metric == "gas_total":
            totals = daily_consumption(grouped[(metric, channel)], timezone)
            after_hours_key = prefix + ":after_hours"
            if schedule and len(valid) >= 2 and len(totals) >= 4:
                previous = valid[-2]
                hours = (row.at - previous.at).total_seconds() / 3600
                local = row.at.astimezone(resolve_timezone(timezone))
                working = any(
                    s.weekday == local.weekday() and s.open <= local.strftime("%H:%M") < s.close
                    for s in schedule
                )
                if 0 < hours <= 1 and value >= previous.value:
                    evaluated.add(after_hours_key)
                    expected_hour = median(total for _, total, _ in totals[-15:-1]) / 24 * hours
                    actual_hour = value - previous.value
                    if (
                        not working
                        and expected_hour > 0
                        and actual_hour > expected_hour * (1 + rules.warning_pct / 100)
                    ):
                        add(
                            after_hours_key,
                            metric,
                            "Повышенный расход вне рабочего времени",
                            "warning",
                            actual_hour,
                            expected=expected_hour,
                            unit="м³",
                            cause="Возможно изменение режима отопления вне графика ОПС.",
                            recommendation="Сверьте график отделения и режим отопления.",
                        )
            gas_key = prefix + ":consumption"
            if (
                len(totals) >= 4
                and (now - totals[-1][2]).total_seconds() < 86400 + rules.stale_seconds
            ):
                evaluated.add(gas_key)
                baseline = median(total for _, total, _ in totals[-15:-1])
                actual = totals[-1][1]
                if baseline > 0:
                    deviation = (actual - baseline) / baseline * 100
                    if deviation > rules.warning_pct:
                        add(
                            gas_key,
                            metric,
                            "Повышенный суточный расход газа",
                            "critical" if deviation > rules.critical_pct else "warning",
                            actual,
                            expected=baseline,
                            unit="м³",
                            deviation=deviation,
                            cause=("Возможны изменение нагрузки, режима отопления "
                                   "или ошибка счётчика."),
                            recommendation=(
                                "Сверьте счётчик и режим отопления; выполните осмотр. "
                                "Причина не подтверждена."
                            ),
                            method="Медиана предыдущих полных суток; накопительные показания",
                        )
    return findings, evaluated


def observation_from_row(row):
    return Observation(
        at=datetime.fromtimestamp(row["at"], UTC),
        metric=row["metric"],
        channel=row["channel"],
        value=row["value"],
        unit=row["unit"],
        quality=row["quality"],
    )

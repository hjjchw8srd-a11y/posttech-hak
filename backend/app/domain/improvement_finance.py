from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache

from app.domain.common import HeatingKind, ValidationDomainError
from app.schemas.improvements import (
    Estimate,
    EstimateInput,
    FinancialScenario,
    ImprovementItem,
    MeasureCost,
    MeasureInput,
    MonthlyEffect,
    MonthlyTariff,
    QuoteLine,
    QuoteStatus,
    Resource,
    ResourceEffect,
)
from app.seed.improvement_catalog import CATALOG_VERSION, improvement_catalog

D = Decimal
ZERO = D(0)
DEFAULT_PROFILE = [D(1)] * 12
HEATING_RESOURCES: dict[HeatingKind, Resource] = {
    HeatingKind.GAS: "gas",
    HeatingKind.CENTRAL: "heat",
    HeatingKind.ELECTRIC: "electricity",
}
PARAMETER_OPTIONAL = {"after_hours", "eff", "gas_kwh_m3"}
ACTION_TITLE = {
    "maintain": "Обслуживание",
    "replace": "Замена",
    "install": "Установка",
    "observe": "Наблюдение",
}


@dataclass
class PhysicalChange:
    resource: Resource
    before: list[Decimal]
    after: list[Decimal]


@dataclass
class PreparedMeasure:
    measure: MeasureInput
    item: ImprovementItem | None
    cost: MeasureCost
    changes: list[PhysicalChange]
    reasons: list[str]
    applicable: bool

    @property
    def target(self):
        return str(self.measure.equipment_id or self.measure.target).strip().casefold()

    @property
    def title(self):
        if self.item:
            return self.item.title
        return f"{ACTION_TITLE[self.measure.action]} · {self.measure.target}"


def month_at(start: str, offset: int) -> str:
    year, month = map(int, start.split("-"))
    return f"{year + (month - 1 + offset) // 12:04d}-{(month - 1 + offset) % 12 + 1:02d}"


def catalog_applicability(item: ImprovementItem, heating: HeatingKind) -> str | None:
    if item.gas_required and heating == HeatingKind.OTHER:
        return "Уточните систему отопления и наличие газового оборудования."
    if item.gas_required and heating != HeatingKind.GAS:
        return "Для меры требуется газовое оборудование в ОПС."
    if item.electricity_required and heating != HeatingKind.ELECTRIC:
        return "Для этого сценария нужно действующее электроотопление."
    if item.id == "28" and heating != HeatingKind.CENTRAL:
        return "Для меры нужен ввод покупного тепла."
    return None


def measure_cost(measure: MeasureInput, item: ImprovementItem | None) -> MeasureCost:
    budget = measure.budget
    equipment = budget.equipment_rub
    install = budget.installation_rub
    if equipment is None:
        equipment = (item.equipment_rub.low + item.equipment_rub.high) / 2 if item else ZERO
    if install is None:
        install = (item.installation_rub.low + item.installation_rub.high) / 2 if item else ZERO
    equipment *= measure.quantity
    install *= measure.quantity
    annual_service = budget.annual_service_rub
    if annual_service is None:
        annual_service = (item.annual_service_rub or ZERO) * measure.quantity if item else ZERO
    return MeasureCost(
        equipment=equipment,
        installation=install,
        related=budget.related_rub,
        annual_service=annual_service,
        total=equipment + install + budget.related_rub,
        reference=budget.reference_rub,
        life_months=budget.life_months or (item.life_years * 12 if item else 12),
        provisional=budget.equipment_rub is None
        or budget.installation_rub is None
        or budget.annual_service_rub is None
        or budget.life_months is None,
    )


def physical_change(
    measure: MeasureInput,
    item: ImprovementItem,
    heating: HeatingKind,
) -> tuple[PhysicalChange | None, list[str]]:
    params = measure.parameters
    missing = [
        f"{field.label} ({field.unit})"
        for field in item.parameters
        if field.key not in params and field.key not in PARAMETER_OPTIONAL
    ]
    method = item.method
    resource: Resource = "electricity"
    weights = measure.monthly_weights
    if method in {"infiltration", "boiler"} and (not weights or not sum(weights)):
        missing.append("Сезонный профиль на 12 месяцев")
    if method == "infiltration":
        source = measure.heating_resource or HEATING_RESOURCES.get(heating)
        if source is None:
            missing.append("Оплачиваемый ресурс отопления")
        else:
            resource = source
        if resource != "heat" and not params.get("eff"):
            missing.append("Сезонный КПД источника")
        if resource == "gas" and not params.get("gas_kwh_m3"):
            missing.append("Теплота сгорания газа")
    if missing:
        return None, missing
    if method == "power":
        hours = params["hours"]
        after_hours = params.get("after_hours", hours)
        if max(hours, after_hours) > 8784:
            return None, ["Годовые часы работы должны быть в пределах 0–8784."]
        before = params["before_w"] * hours / 1000
        after = params["after_w"] * after_hours / 1000
    elif method == "flow":
        resource = "water"
        before = params["before_lpm"] * params["minutes"] / 1000
        after = params["after_lpm"] * params["minutes"] / 1000
    elif method == "boiler":
        resource = "gas"
        if not (
            0 < params["before_eff"] <= D("1.2")
            and 0 < params["after_eff"] <= D("1.2")
            and params["gas_kwh_m3"] > 0
        ):
            return None, ["Проверьте сезонный КПД и теплоту сгорания на одной базе."]
        before = params["heat_kwh"] / (params["before_eff"] * params["gas_kwh_m3"])
        after = params["heat_kwh"] / (params["after_eff"] * params["gas_kwh_m3"])
    else:
        divisor = D("1163") if resource == "heat" else params["eff"]
        if resource == "gas":
            divisor *= params["gas_kwh_m3"]
        # volumetric heat capacity of air in kWh/(m³·K), converted to billing units
        factor = D(".000335") * params["degree_hours"] / divisor
        before, after = params["before_m3h"] * factor, params["after_m3h"] * factor
    weights = weights if weights is not None else DEFAULT_PROFILE
    if sum(weights) <= 0:
        return None, ["Сумма весов сезонного профиля должна быть больше нуля."]
    shares = [weight / sum(weights) * measure.quantity for weight in weights]
    before_months = [before * share for share in shares]
    after_months = [after * share for share in shares]
    # Carry the Decimal division residual to the last active month.
    last = max(index for index, value in enumerate(weights) if value > 0)
    before_months[last] += before * measure.quantity - sum(before_months)
    after_months[last] += after * measure.quantity - sum(after_months)
    return PhysicalChange(resource, before_months, after_months), []


def prepare(measure: MeasureInput, heating: HeatingKind) -> PreparedMeasure:
    item = improvement_catalog().get(measure.catalog_id or "")
    if measure.catalog_id and item is None:
        raise ValidationDomainError("UNKNOWN_IMPROVEMENT", "Мера отсутствует в каталоге.")
    cost = measure_cost(measure, item)
    if cost.reference > cost.total:
        raise ValidationDomainError("INVALID_BUDGET", "Обычная замена превышает смету меры.")
    if item and (mismatch := catalog_applicability(item, heating)):
        return PreparedMeasure(
            measure,
            item,
            cost,
            [],
            [mismatch],
            heating == HeatingKind.OTHER,
        )
    reasons = []
    changes = [
        PhysicalChange(
            effect.resource,
            [value * measure.quantity for value in effect.before],
            [value * measure.quantity for value in effect.after],
        )
        for effect in measure.effects
    ]
    if len({change.resource for change in changes}) != len(changes):
        raise ValidationDomainError("DUPLICATE_RESOURCE", "Введите один профиль на ресурс.")
    if item and item.method in {"power", "flow", "boiler", "infiltration"}:
        change, required = physical_change(measure, item, heating)
        expected_resource = {
            "power": "electricity",
            "flow": "water",
            "boiler": "gas",
            "infiltration": measure.heating_resource or HEATING_RESOURCES.get(heating),
        }[item.method]
        if change and change.resource not in {profile.resource for profile in changes}:
            changes.append(change)
        elif not any(profile.resource == expected_resource for profile in changes):
            reasons.extend(required)
    if item and item.method == "monitor":
        changes = []
    if item and item.method == "metered" and not changes:
        reasons.append(f"Внесите помесячный расход до и после. {item.application}.")
    if item and item.affects_other_resources and not measure.ancillary_reviewed:
        reasons.append("Укажите добавочный расход других ресурсов или подтвердите его отсутствие.")
    if (
        item
        and item.id in {"18", "19", "28", "31", "33", "34", "35", "36", "37"}
        and (not measure.compatibility_confirmed)
    ):
        reasons.append("Подтвердите техническую совместимость по результатам осмотра.")
    if measure.budget.incomplete:
        reasons.append("Дополните смету обязательными сопутствующими работами.")
    if measure.action == "observe":
        changes = []
        if not item:
            cost = MeasureCost(
                equipment=ZERO,
                installation=ZERO,
                related=ZERO,
                annual_service=ZERO,
                reference=ZERO,
                total=ZERO,
                life_months=cost.life_months,
                provisional=False,
            )
    if not item and measure.action != "observe":
        if not changes:
            reasons.append("Внесите натуральный эффект работ или показания до и после.")
        if measure.budget.installation_rub is None:
            reasons.append("Укажите стоимость работ.")
        if measure.budget.life_months is None:
            reasons.append("Укажите длительность эффекта в месяцах.")
    return PreparedMeasure(measure, item, cost, changes, reasons, True)


def bill(amount: Decimal, tariff: MonthlyTariff) -> Decimal:
    if tariff.kind == "fixed":
        return tariff.fixed_rub
    if tariff.kind == "linear":
        return amount * (tariff.unit_price or ZERO) + tariff.fixed_rub
    cost = tariff.fixed_rub
    lower = ZERO
    for tier in tariff.tiers:
        upper = amount if tier.up_to is None else min(amount, tier.up_to)
        cost += max(ZERO, upper - lower) * tier.price
        if upper >= amount:
            break
        lower = upper
    return cost


def tariff_at(estimate: EstimateInput, resource: Resource, month: int) -> MonthlyTariff | None:
    tariff = estimate.tariffs.get(resource)
    return (tariff.months.get(month + 1) or tariff.rate) if tariff else None


def monthly_effects(
    measures: list[PreparedMeasure],
    elapsed: list[int],
    month: int,
    performance: Decimal,
) -> dict[Resource, tuple[Decimal, Decimal]]:
    # Measures of the same kind at the same physical target act on its remaining load.
    groups: dict[tuple[str, str, Resource], list[tuple[Decimal, Decimal]]] = defaultdict(list)
    for row, age in zip(measures, elapsed, strict=True):
        if age < 0 or (age >= row.cost.life_months and not row.measure.budget.repeat):
            continue
        interaction = (
            "" if row.measure.equipment_id else row.item.interaction if row.item else "maintenance"
        )
        for change in row.changes:
            groups[(row.target, interaction, change.resource)].append(
                (change.before[month], change.after[month])
            )
    result: dict[Resource, tuple[Decimal, Decimal]] = {}
    for (_, _, resource), values in sorted(groups.items()):
        baseline = max(before for before, _after in values)
        remaining = baseline
        added = ZERO
        for before, after in values:
            if after > before:
                added += (after - before) / performance
            elif before:
                remaining *= max(ZERO, 1 - (before - after) / before * performance)
        whole_before, whole_after = result.get(resource, (ZERO, ZERO))
        result[resource] = (whole_before + baseline, whole_after + remaining + added)
    return result


@lru_cache(maxsize=48)
def factors(rate: Decimal, horizon: int) -> tuple[Decimal, ...]:
    return tuple((1 + rate) ** (D(offset + 1) / 12) for offset in range(horizon))


def investment_for(row: PreparedMeasure, scenario: str) -> Decimal:
    adjustment = ZERO
    item, budget = row.item, row.measure.budget
    if item and scenario != "base":
        bound = "high" if scenario == "conservative" else "low"
        if budget.equipment_rub is None:
            adjustment += (
                getattr(item.equipment_rub, bound) * row.measure.quantity - row.cost.equipment
            )
        if budget.installation_rub is None:
            adjustment += (
                getattr(item.installation_rub, bound) * row.measure.quantity - row.cost.installation
            )
    return max(ZERO, row.cost.total - row.cost.reference + adjustment)


SCENARIOS = (
    ("conservative", D(".8")),
    ("base", D(1)),
    ("optimistic", D("1.2")),
)
RESOURCE_LABELS = {
    "electricity": "электричество",
    "heat": "тепло",
    "water": "вода",
    "gas": "газ",
}


def project(
    measures: list[PreparedMeasure], estimate: EstimateInput
) -> tuple[
    list[FinancialScenario],
    list[MonthlyEffect],
    list[str],
]:
    horizon = min(estimate.horizon_months, estimate.lease_months or estimate.horizon_months)
    discount = factors(estimate.discount_rate, horizon)
    start_month = int(estimate.start_month[-2:]) - 1
    scenarios = []
    first_year = []
    missing = set()
    start_index = int(estimate.start_month[:4]) * 12 + start_month
    delays = [
        max(0, planned.year * 12 + planned.month - 1 - start_index)
        if (planned := row.measure.planned_on)
        else 0
        for row in measures
    ]
    for name, performance in SCENARIOS:
        investment = sum((investment_for(row, name) for row in measures), ZERO)
        yearly = ZERO
        yearly_known = True
        npv = balance = -investment
        known = True
        payback = None
        for offset in range(horizon):
            month = (start_month + offset) % 12
            elapsed = [offset - delay for delay in delays]
            physical = monthly_effects(measures, elapsed, month, performance)
            value: Decimal | None = ZERO
            for resource, (before, after) in physical.items():
                if before == after:
                    continue
                tariff = tariff_at(estimate, resource, month)
                if tariff is None:
                    missing.add(f"Уточните тариф · {RESOURCE_LABELS[resource]}")
                    value = None
                elif value is not None:
                    if tariff.kind == "tiers":
                        baseline = estimate.billing_baselines.get(resource)
                        if baseline is None or baseline[month] < before:
                            missing.add(
                                f"Нужна база всего счёта для ступеней · {RESOURCE_LABELS[resource]}"
                            )
                            value = None
                            continue
                        after = baseline[month] + after - before
                        before = baseline[month]
                    value += bill(before, tariff) - bill(after, tariff)
            service = sum(
                row.cost.annual_service * row.measure.budget.service_interval_months / 12
                for row, age in zip(measures, elapsed, strict=True)
                if age >= 0
                and (age + 1) % row.measure.budget.service_interval_months == 0
                and (age < row.cost.life_months or row.measure.budget.repeat)
            )
            replacement = sum(
                investment_for(row, name)
                for row, age in zip(measures, elapsed, strict=True)
                if age > 0 and age % row.cost.life_months == 0 and row.measure.budget.repeat
            )
            net = value - service - replacement if value is not None else None
            if net is None:
                known = False
                if offset < 12:
                    yearly_known = False
            else:
                if offset < 12:
                    yearly += net
                balance += net
                npv += net / discount[offset]
                if known and payback is None and balance >= 0 and (investment > 0 or net > 0):
                    payback = offset + 1
            if name == "base" and offset < 12:
                first_year.append(
                    MonthlyEffect(
                        month=month_at(estimate.start_month, offset),
                        resources=[
                            ResourceEffect(
                                resource=r,
                                before=p[0],
                                after=p[1],
                                savings=p[0] - p[1],
                            )
                            for r, p in physical.items()
                        ],
                        net_rub=net,
                    )
                )
        scenarios.append(
            FinancialScenario(
                name=name,
                investment_rub=investment,
                annual_net_rub=yearly if yearly_known else None,
                horizon_npv_rub=npv if known else None,
                payback_months=payback if known else None,
            )
        )
    return scenarios, first_year, sorted(missing)


def quote_status(
    scenarios: list[FinancialScenario],
    reasons: list[str],
    within_budget: bool | None = None,
) -> QuoteStatus:
    if reasons or any(item.horizon_npv_rub is None for item in scenarios):
        return "missing"
    values = [item.horizon_npv_rub for item in scenarios if item.horizon_npv_rub is not None]
    low, high = min(values), max(values)
    if low < 0 < high:
        return "conditional"
    if high < 0:
        return "unprofitable"
    if low == 0 or high == 0:
        return "break_even"
    if scenarios[1].payback_months is None or within_budget is False:
        return "not_within_term"
    return "profitable"


def annual_effects(first_year: list[MonthlyEffect]) -> list[ResourceEffect]:
    totals = defaultdict(lambda: (ZERO, ZERO))
    for month in first_year:
        for value in month.resources:
            before, after = totals[value.resource]
            totals[value.resource] = (before + value.before, after + value.after)
    return [
        ResourceEffect(resource=key, before=value[0], after=value[1], savings=value[0] - value[1])
        for key, value in sorted(totals.items())
    ]


def threshold_hours(row: PreparedMeasure, estimate: EstimateInput) -> Decimal | None:
    if not row.item or row.item.method != "power" or len(row.changes) != 1:
        return None
    rate = tariff_at(estimate, "electricity", int(estimate.start_month[-2:]) - 1)
    if not rate or rate.kind != "linear" or not rate.unit_price:
        return None
    hours = row.measure.parameters.get("hours", ZERO)
    change = row.changes[0]
    savings = (sum(change.before) - sum(change.after)) * rate.unit_price
    if not hours or savings <= 0 or row.measure.monthly_weights:
        return None
    term = min(estimate.horizon_months, estimate.lease_months or 360, row.cost.life_months)
    discount = factors(estimate.discount_rate, term)
    if row.measure.budget.repeat:
        return None
    interval = row.measure.budget.service_interval_months
    cost = (
        row.cost.total
        - row.cost.reference
        + sum(
            row.cost.annual_service * interval / 12 / value
            for month, value in enumerate(discount, 1)
            if month % interval == 0
        )
    )
    per_hour = savings / hours / 12 * sum(1 / value for value in discount)
    return cost / per_hour


def calculate_estimate(estimate: EstimateInput, heating: HeatingKind) -> Estimate:
    measures = [prepare(measure, heating) for measure in estimate.measures]
    seen = set()
    alternatives = set()
    conflicts = []
    for row in measures:
        key = (row.target, row.measure.catalog_id, row.measure.action if not row.item else "")
        if key in seen:
            conflicts.append(f"Повтор меры в одном узле · {row.measure.target}")
        seen.add(key)
        if row.item and row.item.alternative:
            group = (row.target, row.item.alternative)
            if group in alternatives:
                conflicts.append(f"Выберите один вариант для узла · {row.measure.target}")
            alternatives.add(group)

    lines = []
    for row in measures:
        scenarios, months, missing = project([row], estimate)
        reasons = row.reasons + missing
        lines.append(
            QuoteLine(
                title=row.title,
                catalog_id=row.measure.catalog_id,
                target=row.measure.target,
                status=quote_status(scenarios, reasons) if row.applicable else "inapplicable",
                reasons=reasons,
                cost=row.cost,
                effects=annual_effects(months),
                scenarios=scenarios,
                break_even_hours=threshold_hours(row, estimate),
            )
        )

    scenario, months, missing = project(measures, estimate)
    budget = sum((row.cost.total for row in measures), ZERO)
    within_budget = (
        None if estimate.budget_limit_rub is None else budget <= estimate.budget_limit_rub
    )
    reasons = list(
        dict.fromkeys(conflicts + [v for row in measures for v in row.reasons] + missing)
    )
    status = (
        "inapplicable"
        if conflicts or any(not row.applicable for row in measures)
        else quote_status(scenario, reasons, within_budget)
    )
    if conflicts:
        scenario, months = [], []
    if within_budget is False:
        reasons.append("Полная смета превышает лимит бюджета.")
    return Estimate(
        catalog_version=CATALOG_VERSION,
        start_month=estimate.start_month,
        horizon_months=min(estimate.horizon_months, estimate.lease_months or 360),
        discount_rate=estimate.discount_rate,
        status=status,
        reasons=reasons,
        lines=lines,
        scenarios=scenario,
        first_year=months,
        investment_rub=budget,
        within_budget=within_budget,
        tariffs=estimate.tariffs,
    )

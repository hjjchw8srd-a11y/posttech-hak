"""Screen and compare heating measures using one year of heat cards."""

import argparse
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd


DEFAULT_INVESTMENT = Path(__file__).resolve().parent / "heat_results/heat_cards/demo/investment.csv"


def add_local_context(cards):
    """Compare simultaneous alerts among other assessed branches in the same town."""
    if cards.loc[cards.report_month.notna()].duplicated(["branch_id", "report_month"]).any():
        raise ValueError("Multiple heating cards for a branch and reporting month")
    hit = cards.assessment.eq("check_heating")
    peers = hit.groupby([cards.location_id, cards.report_month])
    result = cards.copy()
    result["other_branches_scored"] = (peers.transform("size") - 1).astype("Int64")
    result["other_branches_flagged"] = (peers.transform("sum") - hit.astype(int)).astype("Int64")
    enough = result.other_branches_scored.ge(5)
    shared = result.other_branches_flagged.mul(2).ge(result.other_branches_scored)
    result["review_scope"] = np.select([
        result.assessment.eq("verify_readings"), (hit & enough & shared).fillna(False),
        (hit & ~enough).fillna(False), hit],
        ["readings", "location_and_branch", "too_few_neighbours", "branch"], default="none")
    return result


def investment_screen(cards, branches, year, *, installation=40000., annual_service=1000.,
                      recoverable_share=.5, peer_basis=False):
    if not all(map(math.isfinite, (installation, annual_service, recoverable_share))) or (
            installation <= 0 or annual_service < 0 or not 0 < recoverable_share <= 1):
        raise ValueError("Expected positive capex, nonnegative service and a recovery share in (0, 1]")
    report_months = [f"{year}-{month:02d}" for month in range(1, 13)]
    monthly = cards[cards.report_month.isin(report_months)].copy()
    if {"start_date", "end_date"}.issubset(monthly.columns):
        start = pd.to_datetime(monthly.report_month + "-01")
        end = start + pd.offsets.MonthBegin()
        monthly = monthly[monthly.start_date.eq(start.dt.strftime("%Y-%m-%d"))
                          & monthly.end_date.eq(end.dt.strftime("%Y-%m-%d"))].copy()
    if monthly.duplicated(["branch_id", "report_month"]).any():
        raise ValueError("Multiple heating cards for a branch and reporting month")
    rate = monthly.variable_rate_rub_per_gcal
    priced = monthly.excess_price_status.eq("single_variable_rate") & np.isfinite(rate) & rate.ge(0)
    local_scope = ["inspect_building", "check_operations"] if peer_basis else ["branch"]
    city_scope = ["city", "city_and_branch"] if peer_basis else ["location_and_branch"]
    threshold = "peer_threshold_gcal" if peer_basis else "alert_threshold_gcal"
    review = monthly.review_scope.isin(local_scope) & priced
    monthly["priced"] = priced
    monthly["review"] = review
    monthly["shared"] = monthly.review_scope.isin(city_scope) & priced
    monthly["few"] = monthly.review_scope.eq("too_few_neighbours") & priced
    monthly["fixed"] = monthly.excess_price_status.eq("fixed_rent")
    monthly["above_bound_rub"] = ((monthly.actual_gcal - monthly[threshold]).clip(lower=0)
                                  * monthly.variable_rate_rub_per_gcal).where(review, 0.)
    totals = monthly.groupby("branch_id").agg(months=("report_month", "nunique"),
        priced_months=("priced", "sum"), flagged_months=("review", "sum"), fixed_months=("fixed", "sum"),
        shared_alert_months=("shared", "sum"), few_neighbour_alert_months=("few", "sum"),
        observed_above_bound_rub=("above_bound_rub", "sum"))
    result = branches[["branch_id", "location_id", "weather_automation"]].join(totals, on="branch_id")
    counts = ["months", "priced_months", "flagged_months", "fixed_months", "shared_alert_months",
              "few_neighbour_alert_months"]
    result[counts] = result[counts].fillna(0).astype(int)
    result["year"] = year
    if peer_basis:
        result["investment_basis"] = "above_peer_threshold"
    result["observed_above_bound_rub"] = result.observed_above_bound_rub.where(result.priced_months.gt(0)).round(2)
    result["annual_basis_status"] = np.select([
        result.months.lt(12), result.fixed_months.eq(12),
        result.priced_months.add(result.fixed_months).lt(12),
        result.flagged_months.eq(0) & result.shared_alert_months.gt(0),
        result.flagged_months.eq(0) & result.few_neighbour_alert_months.gt(0),
        result.flagged_months.eq(0), result.flagged_months.eq(1)],
        ["incomplete_year", "fixed_rent", "check_tariff", "review_location",
         "insufficient_neighbours", "no_alerts", "inspect_one_event"], default="inspect_repeated_events")
    result["heat_bill_reduction_basis_rub"] = (
        result.observed_above_bound_rub.where(result.annual_basis_status.eq("inspect_repeated_events"))
        .mask(result.annual_basis_status.eq("fixed_rent"), 0.)
    )
    result["automation_applicability"] = np.select([
        result.weather_automation.eq("not_applicable").fillna(False),
        result.weather_automation.eq("yes").fillna(False),
        result.weather_automation.eq("no").fillna(False)],
        ["not_applicable", "already_installed", "applicable"], default="check_automation")
    basis_status = result.annual_basis_status
    applicability = result.automation_applicability
    result["status"] = basis_status.mask(applicability.isin(["already_installed", "not_applicable"]), applicability)
    result["status"] = result.status.mask(
        basis_status.eq("inspect_repeated_events") & applicability.eq("check_automation"), "check_automation")
    eligible = result.status.eq("inspect_repeated_events")
    net = (result.observed_above_bound_rub * recoverable_share - annual_service).where(eligible)
    result["annual_net_scenario_rub"] = net.round(2)
    result["max_installation_for_one_year_rub"] = net.clip(lower=0).round(2)
    result["simple_payback_years"] = (installation / net.where(net.gt(0))).round(2)
    result["pays_back_in_one_year"] = net.ge(installation).astype("boolean").where(eligible)
    result["is_synthetic"] = True
    return result.sort_values(["annual_net_scenario_rub", "branch_id"], ascending=[False, True])


def compare_measures(screen_row, horizon_years, *, regulation, automation):
    """Compare heat measures against the current operating mode using an annual screen row."""
    if not isinstance(horizon_years, int) or horizon_years <= 0:
        raise ValueError("Горизонт расчёта должен быть целым положительным числом лет.")

    if not {"annual_basis_status", "heat_bill_reduction_basis_rub", "automation_applicability"}.issubset(
            screen_row.keys()):
        raise ValueError("Обновите investment.csv командой export_heat_cards.py для сравнения мер.")
    basis_status = screen_row["annual_basis_status"]
    applicability = screen_row["automation_applicability"]
    amount = screen_row["heat_bill_reduction_basis_rub"]
    baseline = None if pd.isna(amount) else float(amount)
    if baseline is not None and (not math.isfinite(baseline) or baseline < 0):
        raise ValueError("В годовой выгрузке нет корректной суммы превышения.")

    scenarios = []
    for name, (capital, service, share) in (
        ("current_mode", (0., 0., 0.)),
        ("manual_regulation", regulation),
        ("weather_automation", automation),
    ):
        if not all(map(math.isfinite, (capital, service, share))) or (
                capital < 0 or service < 0 or not 0 <= share <= 1):
            raise ValueError("Затраты должны быть конечными и неотрицательными, доля эффекта от 0 до 1.")
        measure_status = basis_status if baseline is None else "estimated"
        gross = None if baseline is None else baseline * share
        if name == "weather_automation" and applicability != "applicable":
            measure_status = applicability
            gross = None
        if name == "current_mode":
            measure_status = "reference"
            gross = 0.
        net = None if gross is None else gross - service
        if net is not None and not math.isfinite(net * horizon_years - capital):
            raise ValueError("Результат выходит за допустимый диапазон чисел.")
        payback = capital / net if net is not None and net > 0 else None
        if payback is not None and not math.isfinite(payback):
            raise ValueError("Срок окупаемости выходит за допустимый диапазон чисел.")
        scenarios.append({
            "measure": name,
            "status": measure_status,
            "capital_rub": capital,
            "annual_service_rub": service,
            "recoverable_share": share,
            "annual_gross_scenario_rub": None if gross is None else round(gross, 2),
            "annual_net_scenario_rub": None if net is None else round(net, 2),
            "net_over_horizon_rub": None if net is None else round(net * horizon_years - capital, 2),
            "simple_payback_years": None if payback is None else round(payback, 2),
        })

    return {
        "branch_id": str(screen_row["branch_id"]),
        "year": int(screen_row["year"]),
        "is_synthetic": bool(screen_row["is_synthetic"]),
        "screen_status": screen_row["status"],
        "annual_basis_status": basis_status,
        "automation_applicability": applicability,
        "priced_months": int(screen_row["priced_months"]),
        "individual_alert_months": int(screen_row["flagged_months"]),
        "heat_bill_reduction_basis_rub": baseline,
        "horizon_years": horizon_years,
        "scenarios": scenarios,
    }


def main():
    parser = argparse.ArgumentParser(description="Сравнение мер по отоплению для одного ОПС.")
    parser.add_argument("branch_id", help="ID ОПС из годовой выгрузки, например OPS-1086")
    parser.add_argument("--investment-csv", type=Path, default=DEFAULT_INVESTMENT)
    parser.add_argument("--year", type=int, default=2025)
    parser.add_argument("--horizon-years", type=int, default=5)
    parser.add_argument("--manual-capex", type=float, default=4000.)
    parser.add_argument("--manual-service", type=float, default=1500.)
    parser.add_argument("--manual-share", type=float, default=.2)
    parser.add_argument("--automation-capex", type=float, default=40000.)
    parser.add_argument("--automation-service", type=float, default=1000.)
    parser.add_argument("--automation-share", type=float, default=.5)
    args = parser.parse_args()

    try:
        screen = pd.read_csv(args.investment_csv, dtype={"is_synthetic": "boolean"})
        rows = screen.loc[screen.branch_id.eq(args.branch_id) & screen.year.eq(args.year)]
        if len(rows) != 1:
            raise ValueError("В выгрузке должна быть ровно одна строка для указанного ОПС и года.")
        result = compare_measures(
            rows.iloc[0], args.horizon_years,
            regulation=(args.manual_capex, args.manual_service, args.manual_share),
            automation=(args.automation_capex, args.automation_service, args.automation_share),
        )
    except (OSError, KeyError, ValueError, TypeError, AttributeError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()

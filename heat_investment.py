"""Screen a weather-control investment using one complete year of heat cards."""

import math

import numpy as np
import pandas as pd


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
                      recoverable_share=.5):
    if not all(map(math.isfinite, (installation, annual_service, recoverable_share))) or (
            installation <= 0 or annual_service < 0 or not 0 < recoverable_share <= 1):
        raise ValueError("Expected positive capex, nonnegative service and a recovery share in (0, 1]")
    monthly = cards[cards.report_month.str.startswith(f"{year}-", na=False)].copy()
    if monthly.duplicated(["branch_id", "report_month"]).any():
        raise ValueError("Multiple heating cards for a branch and reporting month")
    priced = monthly.excess_price_status.eq("single_variable_rate") & monthly.variable_rate_rub_per_gcal.gt(0)
    review = monthly.review_scope.eq("branch") & priced
    monthly["priced"] = priced
    monthly["review"] = review
    monthly["shared"] = monthly.review_scope.eq("location_and_branch") & priced
    monthly["few"] = monthly.review_scope.eq("too_few_neighbours") & priced
    monthly["fixed"] = monthly.excess_price_status.eq("fixed_rent")
    monthly["above_bound_rub"] = ((monthly.actual_gcal - monthly.alert_threshold_gcal).clip(lower=0)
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
    result["observed_above_bound_rub"] = result.observed_above_bound_rub.where(result.priced_months.gt(0)).round(2)
    result["status"] = np.select([
        result.weather_automation.eq("not_applicable").fillna(False),
        result.weather_automation.eq("yes").fillna(False),
        result.fixed_months.gt(0) & result.fixed_months.eq(result.months),
        result.months.lt(12), result.priced_months.lt(12),
        result.flagged_months.eq(0) & result.shared_alert_months.gt(0),
        result.flagged_months.eq(0) & result.few_neighbour_alert_months.gt(0), result.flagged_months.eq(0),
        result.flagged_months.eq(1), result.weather_automation.isna() | result.weather_automation.eq("unknown")],
        ["not_applicable", "already_installed", "fixed_rent", "incomplete_year", "check_tariff",
         "review_location", "insufficient_neighbours",
         "no_alerts", "inspect_one_event", "check_automation"], default="inspect_repeated_events")
    eligible = result.status.eq("inspect_repeated_events")
    net = (result.observed_above_bound_rub * recoverable_share - annual_service).where(eligible)
    result["annual_net_scenario_rub"] = net.round(2)
    result["max_installation_for_one_year_rub"] = net.clip(lower=0).round(2)
    result["simple_payback_years"] = (installation / net.where(net.gt(0))).round(2)
    result["pays_back_in_one_year"] = net.ge(installation).astype("boolean").where(eligible)
    result["is_synthetic"] = True
    return result.sort_values(["annual_net_scenario_rub", "branch_id"], ascending=[False, True])

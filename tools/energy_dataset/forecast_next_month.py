"""Run a saved model for one branch after a closed month has been recorded."""

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd

from tools.energy_dataset_v2.split_training import HISTORY

from .train_ml import TARGET, predict_saved

MODEL_ROOT = Path(__file__).resolve().parents[2] / "data" / "synthetic"
RESOURCES = ("heat", "electricity", "water", "gas", "personnel")


def model_directory(resource: str) -> Path:
    bundle = (
        "energy_v2_network_gas_personnel_training"
        if resource in ("gas", "personnel")
        else "energy_v2_network_training"
    )
    return MODEL_ROOT / bundle / "forecast_ml"


def target_column(resource: str) -> str:
    metadata = json.loads((model_directory(resource) / "metrics.json").read_text())
    return metadata["resources"][resource].get("target", TARGET)


def predict_next(
    history: pd.DataFrame,
    planned: pd.DataFrame,
    *,
    branch_code: str,
    resource: str,
    as_of: str,
) -> Decimal:
    models = model_directory(resource)
    target = target_column(resource)
    history = history.loc[history.branch_id.eq(branch_code)].copy()
    planned = planned.loc[planned.branch_id.eq(branch_code)].copy()
    if len(planned) != 1:
        raise ValueError("Для ОПС необходимо передать один набор признаков целевого месяца.")

    anchor = pd.Timestamp(as_of).normalize()
    forecast_month = pd.Timestamp(planned.iloc[0]["month"])
    plan_date = pd.Timestamp(planned.iloc[0]["available_on"])
    if (
        pd.isna(plan_date)
        or pd.isna(anchor)
        or not forecast_month.is_month_start
        or plan_date > min(anchor, forecast_month)
    ):
        raise ValueError("Укажите месячный период и признаки, доступные к дате прогноза.")
    previous_month = forecast_month - pd.offsets.MonthBegin()
    if anchor < forecast_month:
        raise ValueError("Предыдущий расчётный месяц ещё открыт.")

    history["month"] = pd.to_datetime(history["month"])
    history = history.sort_values("month")
    if (
        history.empty
        or not history.month.dt.is_month_start.all()
        or history.month.duplicated().any()
        or history.month.max() > previous_month
    ):
        raise ValueError("Нужна история уникальных закрытых месяцев до целевого периода.")
    expected_months = pd.date_range(history.month.min(), previous_month, freq="MS")
    gaps = expected_months.difference(pd.DatetimeIndex(history.month))
    if len(gaps):
        missing = ", ".join(day.strftime("%Y-%m") for day in gaps)
        raise ValueError(f"Нужны данные по закрытым месяцам: {missing}.")
    actuals = pd.to_numeric(history[target], errors="coerce")
    if not np.isfinite(actuals).all() or (actuals < 0).any():
        raise ValueError("История должна содержать подтверждённые неотрицательные значения.")
    history[target] = actuals

    if target in planned and planned[target].notna().any():
        raise ValueError("В признаках для прогноза обнаружен факт целевого месяца.")
    frame = pd.concat(
        [history, planned.assign(month=forecast_month, **{target: np.nan})],
        ignore_index=True,
    )
    facts = frame[target]
    frame[HISTORY[0]] = facts.notna().cumsum().shift(fill_value=0)
    frame[HISTORY[1]] = facts.expanding().mean().shift()
    frame[HISTORY[2]] = facts.shift()
    result = predict_saved(frame, resource, models)
    predicted = result.loc[result.month.eq(forecast_month), "forecast"].item()
    if not np.isfinite(predicted):
        raise ValueError("Для модели недостаточно входных признаков.")
    return Decimal(str(predicted))


def predict_from_facts(
    features: pd.DataFrame, facts: dict[str, str], *,
    branch_code: str, resource: str, forecast_month: str, as_of: str,
) -> Decimal:
    features = features.loc[features.branch_id.eq(branch_code)].copy()
    features["month"] = pd.to_datetime(features["month"])
    target = target_column(resource)
    if target in features and features[target].notna().any():
        raise ValueError("Файл признаков содержит значения целевой переменной.")
    features = features.drop(columns=[target], errors="ignore")
    month = pd.Timestamp(f"{forecast_month}-01")
    planned = features.loc[features.month.eq(month)]
    history = features.loc[features.month.lt(month)].merge(
        pd.DataFrame({
            "month": [pd.Timestamp(f"{key}-01") for key in facts],
            target: [float(value) for value in facts.values()],
        }),
        on="month", how="inner", validate="1:1",
    )
    if len(history) != len(facts):
        raise ValueError("Для части закрытых месяцев отсутствуют признаки.")
    return predict_next(history, planned, branch_code=branch_code, resource=resource, as_of=as_of)


def main() -> None:
    parser = argparse.ArgumentParser(description="Прогноз следующего месяца для одного ОПС.")
    parser.add_argument("--branch-code", required=True)
    parser.add_argument("--resource", required=True, choices=RESOURCES)
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--history", type=Path)
    parser.add_argument("--planned", type=Path)
    parser.add_argument("--features", type=Path)
    parser.add_argument("--forecast-month")
    args = parser.parse_args()
    if args.features and args.forecast_month and not (args.history or args.planned):
        try:
            forecast = predict_from_facts(
                pd.read_csv(args.features), json.load(sys.stdin), branch_code=args.branch_code,
                resource=args.resource, forecast_month=args.forecast_month, as_of=args.as_of,
            )
        except (KeyError, ValueError, TypeError):
            print(json.dumps({"reason": "features_unavailable"}))
            return
    elif args.history and args.planned and not (args.features or args.forecast_month):
        forecast = predict_next(
            pd.read_csv(args.history), pd.read_csv(args.planned),
            branch_code=args.branch_code, resource=args.resource, as_of=args.as_of,
        )
    else:
        parser.error("Укажите --history и --planned либо --features и --forecast-month.")
    print(json.dumps({"branch_code": args.branch_code, "resource": args.resource,
                      "forecast": str(forecast)}))


if __name__ == "__main__":
    main()

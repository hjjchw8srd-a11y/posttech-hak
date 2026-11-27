"""Calculate claim candidates from measured intervals and explicit contract terms."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
import hashlib
import math

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class QualityTerms:
    contract_id: str
    branch_id: str
    customer: str
    counterparty: str
    valid_from: str
    valid_to: str
    point: str
    parameter: str
    unit: str
    curve: list
    tolerance_c: float
    minimum_hours: float
    rate_rub_per_hour: float
    episode_cap_rub: float
    accepted_source: str
    direct_claim_allowed: bool
    is_synthetic: bool
    working_hours_only: bool = False

    def __post_init__(self):
        xs = [point[0] for point in self.curve]
        numeric = [value for point in self.curve for value in point]
        rules = [self.tolerance_c, self.minimum_hours, self.rate_rub_per_hour, self.episode_cap_rub]
        if (self.unit != "C" or not xs or xs != sorted(set(xs)) or not all(map(math.isfinite, numeric + rules))
                or min(rules) < 0 or self.minimum_hours <= 0 or instant(self.valid_from) >= instant(self.valid_to)):
            raise ValueError(f"Invalid temperature obligation for {self.contract_id}")


def instant(value):
    time = pd.Timestamp(value)
    if pd.isna(time) or time.tzinfo is None:
        raise ValueError("Heat quality dates require an explicit timezone")
    return time.tz_convert("UTC")


def observed_intervals(terms, observations, as_of):
    rows = []
    limits = instant(terms.valid_from), min(instant(terms.valid_to), as_of)
    ordered = sorted(observations, key=lambda obs: instant(obs["start"]))
    for row in ordered:
        start, end = instant(row["start"]), instant(row["end"])
        if end < start:
            raise ValueError("Measurement ends before it starts")
        if not limits[0] <= start < end <= limits[1]:
            continue
        if (row["branch_id"] != terms.branch_id or row["point"] != terms.point
                or row["parameter"] != terms.parameter or row["unit"] != terms.unit
                or row["source"] != terms.accepted_source or (terms.working_hours_only and not row["during_work"])):
            continue
        measured = float(row["measured_c"])
        outdoor = float(row["outdoor_c"])
        curve_x, curve_y = zip(*terms.curve)
        if not (math.isfinite(measured) and math.isfinite(outdoor) and curve_x[0] <= outdoor <= curve_x[-1]):
            continue
        expected = float(np.interp(outdoor, curve_x, curve_y))
        if rows and start < rows[-1]["end"]:
            raise ValueError(f"Overlapping intervals in quality observations for {terms.contract_id}")
        rows.append(dict(observation_id=row["observation_id"], start=start, end=end,
                         measured_c=measured, outdoor_c=outdoor, expected_c=expected,
                         below=measured < expected - terms.tolerance_c))
    return rows


def assess_quality(agreements, observations, complaints, as_of, workflow=()):
    cutoff = instant(as_of)
    measurements = {}
    for obs in observations:
        key = obs["observation_id"]
        if key in measurements and measurements[key] != obs:
            raise ValueError(f"Conflicting measurement {key}")
        measurements[key] = obs
    agreement_ids = [a["contract_id"] for a in agreements]
    decisions = {row["episode_id"]: row for row in workflow}
    if len(set(agreement_ids)) != len(agreements) or len(decisions) != len(workflow):
        raise ValueError("Expected unique obligations and episode workflow records")
    result, drafts = [], []
    for agreement in agreements:
        terms = QualityTerms(**agreement)
        related = [m for m in measurements.values() if m["contract_id"] == terms.contract_id]
        rows = observed_intervals(terms, related, cutoff)
        complaint_times = [instant(c["observed_at"]) for c in complaints
            if c["contract_id"] == terms.contract_id and c["branch_id"] == terms.branch_id
            and instant(terms.valid_from) <= instant(c["observed_at"]) < min(cutoff, instant(terms.valid_to))]
        covered_complaint = any(row["start"] <= time < row["end"] for row in rows for time in complaint_times)
        episodes = []
        for row in rows:
            if row["below"]:
                if episodes and episodes[-1][-1]["end"] == row["start"]:
                    episodes[-1].append(row)
                else:
                    episodes.append([row])
        for episode in episodes:
            start, end = episode[0]["start"], episode[-1]["end"]
            duration = (end - start).total_seconds() / 3600
            if duration < terms.minimum_hours:
                continue
            key = f"{terms.contract_id}/{terms.point}/{terms.parameter}/{start.isoformat()}"
            episode_id = hashlib.sha256(key.encode()).hexdigest()[:24]
            nominal = Decimal(str(duration)) * Decimal(str(terms.rate_rub_per_hour))
            amount = float(min(nominal, Decimal(str(terms.episode_cap_rub))).quantize(
                Decimal(".01"), rounding=ROUND_HALF_UP))
            info = dict(contract_id=terms.contract_id, branch_id=terms.branch_id, episode_id=episode_id,
                        counterparty=terms.counterparty, period_start=start.isoformat(),
                        period_end=end.isoformat(), confirmed_hours=duration, is_synthetic=terms.is_synthetic)
            identity = [m["observation_id"] for m in episode]
            status = "prepare_claim" if terms.direct_claim_allowed else "review_contract_party"
            paid = 0.
            decision = decisions.get(episode_id)
            if decision and instant(decision["updated_at"]) < cutoff:
                updated = instant(decision["updated_at"])
                status = decision["status"]
                paid = float(decision["received_rub"])
                if (not terms.direct_claim_allowed or updated < end
                        or status not in {"counterparty_confirmed", "received"}
                        or not 0 <= paid <= amount or (status == "counterparty_confirmed" and paid != 0)):
                    raise ValueError(f"Invalid decision for episode {episode_id}")
            result.append(dict(**info, status=status, claim_rub=amount if terms.direct_claim_allowed else None,
                               received_rub=paid, observation_count=len(identity)))
            if terms.direct_claim_allowed:
                evidence = [dict(m, start=m["start"].isoformat(), end=m["end"].isoformat()) for m in episode]
                drafts.append(dict(**info, customer=terms.customer, point=terms.point, parameter=terms.parameter,
                    unit=terms.unit, tolerance_c=terms.tolerance_c, minimum_hours=terms.minimum_hours,
                    rate_rub_per_hour=terms.rate_rub_per_hour, episode_cap_rub=terms.episode_cap_rub,
                    claim_rub=amount, observation_ids=identity, measurements=evidence,
                    subject_ru=f"Проверка качества теплоснабжения по договору {terms.contract_id}",
                    draft_ru=(f"Просим проверить отклонение качества услуги по договору {terms.contract_id} "
                              f"для {terms.branch_id} за период с {start.isoformat()} по {end.isoformat()}. "
                              f"В приложенных измерениях подтверждено {duration:g} ч отклонения "
                              f"от договорного графика. Расчётная сумма требования составляет {amount:.2f} ₽.")))
        if any(r["contract_id"] == terms.contract_id for r in result):
            continue
        status = "needs_measurements"
        amount = None
        if rows and (not complaint_times or covered_complaint):
            if any(row["below"] for row in rows):
                status = "below_minimum_duration"
            else:
                status = "inspect_building" if covered_complaint else "conditions_met"
                amount = 0.
        result.append(dict(contract_id=terms.contract_id, branch_id=terms.branch_id, episode_id=None,
            counterparty=terms.counterparty, period_start=terms.valid_from, period_end=terms.valid_to,
            confirmed_hours=None, status=status, claim_rub=amount, received_rub=0.,
            observation_count=len(rows), is_synthetic=terms.is_synthetic))
    return result, drafts

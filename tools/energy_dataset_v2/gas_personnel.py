import numpy as np
import pandas as pd

from .simulate import GAS_KWH_M3, KWH_GCAL, START


SCHEMA = '2.1-network'
KEY = ['branch_id', 'month']
ROLES = ('operator', 'carrier', 'support')
PERSONNEL_TARGET = 'personnel_cost_rub'
PAY_COMPONENTS = ['regular_kopecks', 'overtime_kopecks', 'replacement_kopecks', 'bonus_kopecks']
ROLE_FIELDS = [f'{field}_{role}' for role in ROLES
               for field in ('planned_headcount', 'planned_paid_hours', 'planned_rate_rub_per_hour')]
PERSONNEL_FIELDS = ['region_code', 'planned_headcount', 'seasonal_headcount', 'planned_operations', *ROLE_FIELDS]
GAS_FIELDS = ['boiler_type', 'weather_control', 'boiler_age_years', 'boiler_condition',
              'days_since_boiler_maintenance', 'boiler_maintenance_overdue']
DIRTY_FIELDS = {'gas': ['boiler_age_years', 'days_since_boiler_maintenance'],
                'personnel': ['planned_operations', 'planned_paid_hours_operator']}
NEW_KEYS = {name: KEY for name in ('gas_equipment', 'personnel_plan', 'personnel_payroll')}


def gas_equipment(sim, drivers, rng):
    gas = sim.months.loc[sim.months.heating_type.eq('own_boiler_gas')]
    boilers = sim.boilers.loc[sim.boilers.fuel.eq('natural_gas')].set_index('branch_id')
    frame = gas[KEY].join(boilers[['boiler_id', 'boiler_type']], on='branch_id', validate='m:1')
    ages = (1 + 19 * drivers.boiler_age_draw).astype(int)
    meter_ages = (1 + 12 * drivers.meter_age_draw).astype(int)
    frame['boiler_installed_on'] = pd.Timestamp(START) - pd.to_timedelta(frame.branch_id.map(ages) * 365, unit='D')
    frame['meter_installed_on'] = pd.Timestamp(START) - pd.to_timedelta(frame.branch_id.map(meter_ages) * 365, unit='D')
    phase = pd.Series(rng.integers(0, 365, len(boilers)), index=boilers.index)
    elapsed = (frame.month - pd.Timestamp(START)).dt.days
    cycle = 365 + (frame.branch_id.map(ages) % 4 == 0).astype(int) * 90
    days_since = (elapsed + frame.branch_id.map(phase)) % cycle
    frame['last_maintenance_on'] = frame.month - pd.to_timedelta(days_since, unit='D')
    frame['next_maintenance_due_on'] = frame.last_maintenance_on + pd.Timedelta(days=365)
    verify_phase = phase.mod(120)
    frame['meter_verification_due_on'] = pd.Timestamp(START) + pd.to_timedelta(
        frame.branch_id.map(verify_phase) + (elapsed // 730) * 730 + 550, unit='D')
    frame['boiler_age_years'] = ((frame.month - frame.boiler_installed_on).dt.days / 365.25).round(2)
    frame['days_since_boiler_maintenance'] = days_since
    frame['boiler_maintenance_overdue'] = frame.month.gt(frame.next_maintenance_due_on)
    frame['gas_meter_age_years'] = ((frame.month - frame.meter_installed_on).dt.days / 365.25).round(2)
    frame['gas_meter_verification_overdue'] = frame.month.gt(frame.meter_verification_due_on)
    frame['boiler_condition'] = np.select(
        [frame.boiler_age_years.ge(16) & days_since.ge(210), frame.boiler_age_years.ge(10) | days_since.ge(260)],
        ['worn', 'serviceable'], default='good')
    frame['is_synthetic'] = True
    normal = gas.boiler_efficiency_pct.astype(float) / 100 * frame.boiler_condition.map(
        {'good': 1., 'serviceable': .975, 'worn': .94})
    active = np.flatnonzero(gas.heat_gcal.gt(0) & ~gas.demo_branch)
    incident = rng.choice(active, size=max(1, round(.008 * len(gas))), replace=False)
    efficiency = normal.copy()
    efficiency.iloc[incident] *= rng.uniform(.83, .93, len(incident))
    sim.months['effective_gas_efficiency'] = efficiency
    reference = gas.heat_gcal * KWH_GCAL / (GAS_KWH_M3 * normal)
    actual = gas.heat_gcal * KWH_GCAL / (GAS_KWH_M3 * efficiency)
    sim.months.loc[gas.index, 'gas_m3'] = actual.round(3)
    truth = frame[KEY].iloc[incident].assign(
        event='efficiency_loss', reference_m3=reference.iloc[incident].round(3),
        actual_m3=actual.iloc[incident].round(3), recovery_m3=(actual - reference).iloc[incident].round(3))
    return frame, truth


def personnel(sim, drivers, rng):
    months = sim.months
    plan = months[KEY].copy()
    region = sim.locations.set_index('location_id').region_code
    plan['region_code'] = months.location_id.map(region)
    wage_index = pd.Series(rng.uniform(.84, 1.21, len(region.unique())), index=sorted(region.unique()))
    base_headcount = np.ceil(months.employees_per_shift * months.branch_id.map(drivers.staffing_factor)).astype(int)
    peak = months.month.dt.month.isin([11, 12]) & months.planned_visitors.ge(1200)
    plan['seasonal_headcount'] = np.where(peak, np.ceil(base_headcount * .12), 0).astype(int)
    plan['planned_headcount'] = base_headcount + plan.seasonal_headcount
    plan['planned_operations'] = (
        months.planned_visitors * months.branch_id.map(drivers.operations_per_visit)
        + months.working_hours * months.branch_id.map(drivers.delivery_operations_per_hour)).round().astype(int)
    actual = months[KEY].copy()
    actual['actual_operations'] = (
        months.visitors * months.branch_id.map(drivers.operations_per_visit)
        + months.working_hours * months.branch_id.map(drivers.delivery_operations_per_hour)
        * rng.uniform(.88, 1.12, len(months))).round().astype(int)
    incident = rng.choice(len(plan), round(.008 * len(plan)), replace=False)
    replacement = np.zeros(len(plan), dtype=bool)
    replacement[incident] = True
    role_counts = {'operator': np.ceil(plan.planned_headcount * .49).astype(int),
                   'carrier': np.floor(plan.planned_headcount * .31).astype(int)}
    role_counts['support'] = plan.planned_headcount - sum(role_counts.values())
    year = plan.month.dt.year
    plan['rates_effective_from'] = pd.to_datetime(year.astype(str) + '-01-01')
    plan['rates_known_on'] = plan.rates_effective_from - pd.Timedelta(days=14)
    for field in PAY_COMPONENTS:
        actual[field] = 0
    actual['paid_regular_hours'] = 0
    actual['paid_overtime_hours'] = 0
    for role, base_rate, utilization in zip(ROLES, (270, 251, 298), (.82, .73, .63), strict=True):
        count = role_counts[role]
        hours = (count * (146 * months.working_days / 22).clip(28, 164) * utilization).round().astype(int)
        rate = (base_rate * plan.region_code.map(wage_index) * months.branch_id.map(drivers.wage_factor)
                * 1.071 ** (year - 2023)).round(2)
        plan[f'planned_headcount_{role}'] = count
        plan[f'planned_paid_hours_{role}'] = hours
        plan[f'planned_rate_rub_per_hour_{role}'] = rate
        regular = (hours * rng.normal(.998, .039, len(plan))).round().clip(lower=0).astype(int)
        overtime = np.minimum(hours, (hours * rng.gamma(1.2, .012, len(plan))) +
                              months.outside_schedule_hours * count / plan.planned_headcount).round().astype(int)
        supplement = np.rint(rate * np.minimum(16, hours) * .42 * replacement * 100).astype('int64')
        bonus = np.rint(regular * rate * rng.uniform(0, .055, len(plan)) * 100).astype('int64')
        actual['regular_kopecks'] += np.rint(regular * rate * 100).astype('int64')
        actual['overtime_kopecks'] += np.rint(overtime * rate * 1.5 * 100).astype('int64')
        actual['replacement_kopecks'] += supplement
        actual['bonus_kopecks'] += bonus
        actual['paid_regular_hours'] += regular
        actual['paid_overtime_hours'] += overtime
    actual[PERSONNEL_TARGET] = actual[PAY_COMPONENTS].sum(axis=1) / 100
    actual['is_synthetic'] = plan['is_synthetic'] = True
    truth = actual[KEY + ['replacement_kopecks']].iloc[incident].assign(event='shift_replacement')
    return plan, actual, truth


def corrupt_inputs(frame, fields, rng):
    raw = frame[KEY + fields].copy()
    raw[fields] = raw[fields].astype('str')
    raw['revision'] = 1
    indices = rng.permutation(len(raw))
    errors, missing = np.split(indices, [round(.0035 * len(raw))])
    missing = missing[:round(.015 * len(raw) * len(fields))]
    affected = np.array_split(missing, len(fields))
    log = []
    for field, selected in zip(fields, affected, strict=True):
        raw.loc[raw.index[selected], field] = ''
        log.append(raw[KEY].iloc[selected].assign(field=field, defect='missing'))
    commas, revisions, invalid = np.array_split(errors, 3)
    raw.loc[raw.index[commas], fields[0]] = raw[fields[0]].iloc[commas].map(
        lambda value: f'{float(value):.2f}'.replace('.', ','))
    backup = raw.iloc[revisions].copy()
    backup[fields[0]] = '-1'
    raw.loc[raw.index[revisions], 'revision'] = 2
    raw.loc[raw.index[invalid], fields[-1]] = '-1'
    for rows, field, defect in ((commas, fields[0], 'decimal_comma'), (revisions, fields[0], 'revision'),
                                (invalid, fields[-1], 'out_of_range')):
        log.append(raw[KEY].iloc[rows].assign(field=field, defect=defect))
    return pd.concat([raw, backup], ignore_index=True), pd.concat(log, ignore_index=True)


def clean_inputs(raw, fields):
    raw = raw.copy()
    raw['month'] = pd.to_datetime(raw.month, format='%Y-%m-%d')
    raw['revision'] = pd.to_numeric(raw.revision, errors='raise')
    if raw[KEY].isna().any().any() or raw.branch_id.eq('').any() or not raw.month.dt.is_month_start.all():
        raise ValueError('Invalid raw input key')
    if raw.duplicated(KEY + ['revision']).any():
        raise ValueError('Ambiguous raw input revision')
    clean = raw.sort_values('revision').drop_duplicates(KEY, keep='last')[KEY + fields].copy()
    for field in fields:
        numeric = pd.to_numeric(clean[field].astype('str').str.replace(',', '.', regex=False), errors='coerce')
        clean[field] = numeric.where(np.isfinite(numeric) & numeric.ge(0))
    return clean.sort_values(KEY, ignore_index=True)

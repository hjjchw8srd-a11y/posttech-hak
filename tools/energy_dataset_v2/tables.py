from datetime import datetime

import numpy as np
import pandas as pd

from .simulate import ACTION_COLUMNS, DEMO_MONTH, NA, SCHEDULE, START, working_date


UNITS = {'heat': 'Gcal', 'electricity': 'kWh', 'water': 'm3', 'gas': 'm3'}
RESOURCE_FIELDS = {'heat': 'heat_gcal', 'electricity': 'electricity_kwh', 'water': 'water_m3', 'gas': 'gas_m3'}
PAYMENT = ['gcal_metered', 'fixed_rent_all_inclusive', 'two_part_gcal']
def dates_for_year(year):
    return pd.Timestamp(year=year, month=1, day=1), pd.Timestamp(year=year+1, month=1, day=1)


def billing(sim, rng):
    branches = sim.branches[['branch_id', 'heating_type']]
    roles = sim.demo.set_index('branch_id').scenario_role.to_dict()
    contracts, tariffs, meters = [], [], []
    for b in branches.itertuples(index=False):
        scheme = rng.choice(PAYMENT, p=[.61, .19, .20])
        role = roles.get(b.branch_id)
        if role:
            scheme = PAYMENT[1] if role == 'fixed_claim' else PAYMENT[0]
        for resource in UNITS:
            if resource == 'gas' and b.heating_type != 'own_boiler_gas':
                continue
            paid = resource != 'heat' or b.heating_type == 'central_water'
            meter_id = f'M-{b.branch_id}-{resource}'
            meters.append((meter_id, b.branch_id, 'branch_individual', 'heating_only' if resource == 'heat'
                           else 'resource_total', UNITS[resource], True, resource,
                           'utility_bill' if paid else 'internal_submeter', rng.integers(100, 800) if resource == 'heat'
                           else rng.integers(500, 9000), True))
            for year in range(2023, 2026):
                start, end = dates_for_year(year)
                contract = f'C-{b.branch_id}-{resource}-{year}'
                payment = scheme if resource == 'heat' else 'unit_metered'
                if resource == 'heat' and not paid:
                    payment = 'not_applicable_electric_only' if b.heating_type == 'electric_only' else 'internal_heat_no_bill'
                if resource == 'heat' and paid:
                    variable = 1000 if role else round(rng.uniform(1450, 3150)*(1+.06*(year-2023)), 2)
                else:
                    variable = {'heat': 0, 'electricity': 7.25, 'water': 53.6, 'gas': 8.1}[resource]
                fixed = 0.
                if paid and payment == PAYMENT[1]:
                    fixed, variable = (23000. if role else round(rng.uniform(9000, 59000), 2)), 0.
                if paid and payment == PAYMENT[2]:
                    fixed = round(rng.uniform(2500, 12000), 2)
                remedy = 300. if role in {'fixed_claim', 'complaint'} else 225. if paid and resource == 'heat' else 0.
                minimum = (18. if b.heating_type == 'central_water' else 17.) if resource == 'heat' else NA
                contracts.append((contract, b.branch_id, payment, UNITS[resource], start, end, resource, paid, minimum, remedy, True))
                tariffs.append((f'T-{contract}', contract, start, end, fixed,
                                variable if resource == 'heat' else NA, variable, UNITS[resource], True))
    contracts = pd.DataFrame(contracts, columns='contract_id branch_id payment_scheme billing_unit contract_start_date contract_end_date resource direct_billing minimum_working_c claim_rub_per_confirmed_hour is_synthetic'.split())
    tariffs = pd.DataFrame(tariffs, columns='tariff_id contract_id valid_from valid_to fixed_part_rub_per_month variable_tariff_rub_per_gcal variable_tariff_rub_per_unit unit is_synthetic'.split())
    meters = pd.DataFrame(meters, columns='meter_id branch_id accounting_boundary meter_scope unit installed_before_2023 resource billing_boundary initial_value is_synthetic'.split())
    terms = contracts.drop(columns='is_synthetic').assign(year=contracts.contract_start_date.dt.year).merge(
        tariffs[['contract_id', 'tariff_id', 'fixed_part_rub_per_month', 'variable_tariff_rub_per_unit']],
        on='contract_id', validate='1:1')
    monthly = sim.months[['branch_id', 'location_id', 'month', 'duration_days', 'heated_area_m2',
                          'avg_temp_c', 'hdd_18', *RESOURCE_FIELDS.values()]].copy()
    intervals = []
    openings = []
    for resource, quantity in RESOURCE_FIELDS.items():
        selected = monthly.merge(meters.loc[meters.resource.eq(resource)].drop(columns='is_synthetic'),
                                 on='branch_id', validate='m:1')
        selected['end_date'] = selected.month + pd.offsets.MonthBegin()
        selected['year'] = selected.month.dt.year
        selected = selected.merge(terms.loc[terms.resource.eq(resource)].drop(columns='resource'),
                                  on=['branch_id', 'year'], validate='m:1').sort_values(['meter_id', 'month'])
        increments = (selected[quantity]*1000).round().astype('int64')
        end_milli = increments.groupby(selected.meter_id).cumsum() + selected.initial_value*1000
        selected['end_value'] = end_milli / 1000
        selected['start_value'] = (end_milli-increments) / 1000
        selected['quantity'] = increments/1000
        selected['cost_rub'] = (selected.fixed_part_rub_per_month + selected.quantity*selected.variable_tariff_rub_per_unit).round(2)
        selected['is_synthetic'] = True
        selected['interval_id'] = selected.meter_id + ':' + selected.month.dt.strftime('%Y-%m')
        selected['start_date'] = selected.month
        intervals.append(selected)
        first = selected.loc[selected.month.eq(START), ['meter_id', 'month', 'initial_value', 'unit', 'resource']]
        openings.append(first.rename(columns={'month': 'reading_date', 'initial_value': 'reading_value'}))
    quantities = pd.concat(intervals, ignore_index=True)
    clean_readings = pd.concat([*openings, quantities[['meter_id', 'end_date', 'end_value', 'unit', 'resource']].rename(
        columns={'end_date': 'reading_date', 'end_value': 'reading_value'})], ignore_index=True).sort_values(
            ['meter_id', 'reading_date'], ignore_index=True)
    clean_readings['reading_id'] = clean_readings.meter_id + ':' + clean_readings.reading_date.dt.strftime('%Y-%m-%d')
    clean_readings['reading_gcal'] = clean_readings.reading_value.where(clean_readings.resource.eq('heat'), NA)
    clean_readings['reading_status'] = 'valid'
    clean_readings['is_synthetic'] = True
    readings = clean_readings[['reading_id', 'meter_id', 'reading_date', 'reading_gcal', 'reading_status', 'is_synthetic', 'resource', 'unit', 'reading_value']]
    heat = quantities.loc[quantities.resource.eq('heat')].assign(
        months_spanned=1, is_individual_comparable=True, cost_status='exact', cost_uncertainty_note=NA)
    heat = heat.rename(columns={'start_value': 'start_reading_gcal', 'end_value': 'end_reading_gcal', 'quantity': 'consumption_gcal'})
    heat['branch_attributed_gcal'] = heat.consumption_gcal
    heat_columns = ('interval_id meter_id branch_id location_id contract_id start_date end_date duration_days months_spanned '
                    'accounting_boundary meter_scope is_individual_comparable heated_area_m2 avg_temp_c hdd_18 '
                    'start_reading_gcal end_reading_gcal consumption_gcal branch_attributed_gcal payment_scheme cost_rub '
                    'cost_status cost_uncertainty_note is_synthetic billing_boundary tariff_id').split()
    interval_columns = ('interval_id meter_id branch_id contract_id tariff_id resource unit start_date end_date start_value end_value '
                        'quantity billing_boundary direct_billing fixed_part_rub_per_month variable_tariff_rub_per_unit cost_rub is_synthetic').split()
    invoices = quantities.pivot(index=['branch_id', 'month'], columns='resource', values='cost_rub').fillna(0).reset_index()
    invoices = invoices.rename(columns={r: f'{r}_cost_rub' for r in UNITS})
    invoices['total_cost_rub'] = invoices[[f'{r}_cost_rub' for r in UNITS]].sum(axis=1).round(2)
    invoices['is_synthetic'] = True
    return {'contracts': contracts, 'tariffs': tariffs, 'meters': meters, 'readings': readings,
            'heat_intervals': heat[heat_columns], 'resource_intervals': quantities[interval_columns],
            'monthly_invoices': invoices}


def contractual_events(sim, contracts, rng):
    candidates = sim.months.loc[sim.months.event_code.eq('capacity_limit') & ~sim.months.demo_branch
                                & sim.months.heating_type.eq('central_water')]
    records = []
    for i, row in enumerate(candidates.sample(n=min(120, len(candidates)), random_state=sim.seed).itertuples(index=False)):
        paid = i % 3 == 0
        hours = min(int(rng.integers(2, 10)), SCHEDULE[row.weekly_schedule][1]-1)
        records.append((row.branch_id, row.month, 'confirmed_temperature', hours, 15.7, paid))
    demo = sim.demo.set_index('scenario_role')
    for role, kind, hours, observed in [('fixed_claim', 'confirmed_temperature', 6, 16.3),
                                        ('complaint', 'complaint_only', 0, NA),
                                        ('underheat', 'confirmed_temperature', 4, 16.4)]:
        records.append((demo.at[role, 'branch_id'], DEMO_MONTH, kind, hours, observed, False))
    events = pd.DataFrame(records, columns='branch_id month event_type confirmed_hours temperature_c paid'.split())
    events['event_id'] = 'E-' + events.branch_id + ':' + events.month.dt.strftime('%Y-%m')
    occupied = sim.rooms.loc[sim.rooms.include_in_comfort_average].drop_duplicates('branch_id', keep='last')
    events['room_id'] = events.branch_id.map(occupied.set_index('branch_id').room_id)
    schedules = events.branch_id.map(sim.branches.set_index('branch_id').weekly_schedule)
    events['observed_from'] = [working_date(month, schedule, 17) + pd.Timedelta(hours=10)
                               for month, schedule in zip(events.month, schedules, strict=True)]
    events['observed_to'] = events.observed_from + pd.to_timedelta(events.confirmed_hours, unit='h')
    events['evidence_source'] = np.where(events.confirmed_hours.gt(0), 'continuous_logger', 'complaint')
    events['year'] = events.month.dt.year
    terms = contracts.loc[contracts.resource.eq('heat'), ['branch_id', 'contract_id', 'contract_start_date', 'claim_rub_per_confirmed_hour']]
    events = events.merge(terms.assign(year=terms.contract_start_date.dt.year).drop(columns='contract_start_date'), on=['branch_id', 'year'], validate='m:1')
    events['claim_rub'] = (events.confirmed_hours*events.claim_rub_per_confirmed_hour).where(events.confirmed_hours.gt(0), NA)
    events['resolution_status'] = np.select([events.paid, events.confirmed_hours.gt(0)],
                                           ['paid', 'eligible_unpaid'], default='measurement_required')
    events['is_synthetic'] = True
    payments = events.loc[events.paid, ['event_id', 'branch_id', 'claim_rub', 'observed_to']].copy()
    payments = payments.rename(columns={'claim_rub': 'paid_rub'})
    payments['paid_at'] = payments.pop('observed_to') + pd.Timedelta(days=25)
    payments['payment_id'] = 'P-' + payments.event_id
    return events.drop(columns=['paid', 'year']), payments.assign(is_synthetic=True)


def create_public(sim):
    rng = np.random.default_rng(sim.seed+894)
    billed = billing(sim, rng)
    events, payments = contractual_events(sim, billed['contracts'], rng)
    initial = sim.passports.loc[sim.passports.effective_from.eq(START)].drop(columns=['effective_from', 'effective_to', 'is_synthetic'])
    branches = sim.branches.merge(initial, on='branch_id', validate='1:1')
    branches['weather_automation'] = np.where(branches.weather_control, 'yes', 'no')
    hours = ('branch_id month duration_days working_days working_hours outside_schedule_hours planned_visitors visitors '
             'planned_door_open_minutes_day door_open_minutes_day curtain_runtime_hours_day ventilation_hours_day '
             'lighting_hours_day outdoor_lighting_hours_day equipment_hours_day electric_heater_hours_day staff_person_hours '
             'person_hours average_people_during_open_hours is_synthetic').split()
    return {'locations': sim.locations, 'branches': branches, 'rooms': sim.rooms, 'boilers': sim.boilers,
            'weather_daily': sim.weather, 'heating_seasons': sim.seasons, 'heat_operation_hours': sim.months[hours],
            'heat_room_temperatures': sim.temperatures.drop(columns='true_underheat'),
            'passport_history': sim.passports, 'passport_changes': sim.changes,
            'contractual_events': events, 'claim_payments': payments, **billed}


def make_dirty(readings):
    sample = readings.loc[readings.resource.eq('heat'), ['meter_id', 'reading_date', 'reading_value']].head(10).copy()
    sample['reading_date'] = pd.to_datetime(sample.reading_date).dt.strftime('%Y-%m-%d')
    sample['reading_value'] = sample.reading_value.map(lambda x: f'{float(x):.3f}')
    clean = sample.copy()
    sample.iloc[1, 2] = sample.iloc[1, 2].replace('.', ',')
    sample.iloc[2, 1] = datetime.strptime(sample.iloc[2, 1], '%Y-%m-%d').strftime('%d.%m.%Y')
    correction = sample.iloc[[4]].copy()
    sample.iloc[4, 2] = f'{float(sample.iloc[4, 2])+0.377:.3f}'
    sample = pd.concat([sample, sample.iloc[[2]], correction], ignore_index=True)
    sample['revision'] = [1]*11+[2]
    return clean, sample


def clean_dirty(raw):
    rows, log = {}, []
    for number, record in enumerate(raw.itertuples(index=False), start=2):
        date, value = record.reading_date, str(record.reading_value)
        if '.' in date:
            date = datetime.strptime(date, '%d.%m.%Y').strftime('%Y-%m-%d')
            log.append((number, record.meter_id, date, 'normalized_date'))
        if ',' in value:
            value = value.replace(',', '.')
            log.append((number, record.meter_id, date, 'normalized_decimal'))
        from decimal import Decimal
        value = f'{Decimal(value):.3f}'
        key = record.meter_id, date
        previous = rows.get(key)
        if previous and record.revision == previous[0] and value != previous[1]:
            raise ValueError(f'Conflicting values at revision {record.revision} for {key}')
        if previous:
            log.append((number, *key, 'superseded' if previous[0] < record.revision else 'discarded_duplicate_or_old'))
        if previous is None or record.revision > previous[0]:
            rows[key] = record.revision, value
    clean = pd.DataFrame([(*key, record[1]) for key, record in sorted(rows.items())],
                         columns=['meter_id', 'reading_date', 'reading_value'])
    return clean, pd.DataFrame(log, columns=['source_row', 'meter_id', 'reading_date', 'operation'])

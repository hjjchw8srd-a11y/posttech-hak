import numpy as np
import pandas as pd

from tools.energy_dataset.config import FORBIDDEN_PUBLIC_COLUMNS, PUBLIC_TABLE_SCHEMAS

from .gas_personnel import NEW_KEYS, PAY_COMPONENTS, PERSONNEL_TARGET, ROLES
from .rating_inputs import CALCULATOR_FIELDS, RATING_FIELDS, pair_candidates
from .simulate import ACTION_COLUMNS, END, GAS_KWH_M3, KWH_GCAL, SCHEDULE, START
from .tables import UNITS


KEYS = {'locations': ['location_id'], 'branches': ['branch_id'], 'rooms': ['room_id'], 'boilers': ['boiler_id'],
        'weather_daily': ['location_id', 'date'], 'heating_seasons': ['location_id', 'year'],
        'heat_operation_hours': ['branch_id', 'month'],
        'heat_room_temperatures': ['room_id', 'month', 'observation_type'],
        'contracts': ['contract_id'], 'tariffs': ['tariff_id'], 'meters': ['meter_id'],
        'readings': ['reading_id'], 'heat_intervals': ['interval_id'], 'resource_intervals': ['interval_id'],
        'monthly_invoices': ['branch_id', 'month'], 'passport_history': ['branch_id', 'effective_from'],
        'passport_changes': ['branch_id', 'effective_from', 'field'], 'contractual_events': ['event_id'],
        'claim_payments': ['payment_id']}
PRIVATE_FIELDS = {'event_code', 'reference_load_gcal', 'entry_load_gcal', 'efficiency_factor', 'measurement_noise',
                  'capacity_factor', 'true_underheat', 'demo_branch', 'normalization_coefficient',
                  'scenario_role', 'true_saving_gcal', 'expected_leader_branch_id', 'effective_gas_efficiency'}


def verifies_relations(public):
    for name, keys in (KEYS | NEW_KEYS).items():
        if name not in public:
            continue
        table = public[name]
        assert not table[keys].isna().any().any(), name
        assert not table.duplicated(keys).any(), name
        assert table.is_synthetic.all(), name
        assert not set(table.columns) & (FORBIDDEN_PUBLIC_COLUMNS | PRIVATE_FIELDS), name
    for name, required in PUBLIC_TABLE_SCHEMAS.items():
        assert set(required).issubset(public[name[:-4]]), name
    foreign = {'branch_id': 'branches', 'location_id': 'locations', 'room_id': 'rooms',
               'contract_id': 'contracts', 'tariff_id': 'tariffs', 'meter_id': 'meters', 'event_id': 'contractual_events'}
    for name, table in public.items():
        for key, reference in foreign.items():
            if key in table and name != reference:
                assert table[key].isin(public[reference][key]).all(), (name, key)
    weather = public['weather_daily']
    assert weather.groupby('location_id').size().eq(1096).all()
    assert weather.t_min_c.le(weather.t_mean_c).all() and weather.t_mean_c.le(weather.t_max_c).all()
    assert np.allclose(weather.hdd_18, np.maximum(18-weather.t_mean_c, 0))
    assert public['heat_operation_hours'].groupby('branch_id').size().eq(36).all()


def verifies_finance(public, sim):
    meter, reads, q = [public[key] for key in ['meters', 'readings', 'resource_intervals']]
    assert not reads.duplicated(['meter_id', 'reading_date']).any()
    assert reads.groupby('meter_id').size().eq(37).all()
    assert reads.groupby('meter_id').reading_value.diff().fillna(0).ge(0).all()
    assert q.groupby('meter_id').size().eq(36).all()
    assert q.resource.map(UNITS).eq(q.unit).all()
    assert meter.resource.map(UNITS).eq(meter.unit).all()
    values = reads.set_index(['meter_id', 'reading_date']).reading_value
    for endpoint in ['start', 'end']:
        assert np.allclose(q[f'{endpoint}_value'], values.reindex(pd.MultiIndex.from_frame(q[['meter_id', f'{endpoint}_date']])).to_numpy(), rtol=0, atol=1e-6)
    assert np.allclose(q.end_value-q.start_value, q.quantity, rtol=0, atol=1e-6)
    assert np.allclose(q.cost_rub, (q.fixed_part_rub_per_month + q.quantity*q.variable_tariff_rub_per_unit).round(2))
    assigned = q.merge(public['contracts'], on='contract_id', validate='m:1', suffixes=('', '_terms')).merge(
        public['tariffs'][['tariff_id', 'contract_id', 'valid_from', 'valid_to']], on=['tariff_id', 'contract_id'], validate='m:1')
    assert len(assigned) == len(q)
    assert assigned.branch_id.eq(assigned.branch_id_terms).all() and assigned.resource.eq(assigned.resource_terms).all()
    assert assigned.direct_billing.eq(assigned.direct_billing_terms).all()
    assert assigned.start_date.ge(assigned.contract_start_date).all() and assigned.end_date.le(assigned.contract_end_date).all()
    assert assigned.start_date.ge(assigned.valid_from).all() and assigned.end_date.le(assigned.valid_to).all()
    assert q.loc[q.billing_boundary.eq('internal_submeter'), 'cost_rub'].eq(0).all()
    assert q.loc[~q.direct_billing, 'cost_rub'].eq(0).all()
    billed = q.groupby(['branch_id', 'start_date']).cost_rub.sum().sort_index()
    assert np.allclose(billed, public['monthly_invoices'].set_index(['branch_id', 'month']).sort_index().total_cost_rub)
    assert set(meter.loc[meter.resource.eq('gas'), 'branch_id']) == set(sim.branches.loc[sim.branches.heating_type.eq('own_boiler_gas'), 'branch_id'])
    gas = sim.months.loc[sim.months.heating_type.eq('own_boiler_gas')]
    efficiency = (gas.effective_gas_efficiency if 'effective_gas_efficiency' in gas
                  else gas.boiler_efficiency_pct.astype(float)/100)
    assert efficiency.between(.5, 1).all()
    assert np.allclose(gas.heat_gcal*KWH_GCAL, gas.gas_m3*GAS_KWH_M3*efficiency, rtol=0, atol=.006)
    heat = public['heat_intervals']
    assert np.allclose(heat.end_reading_gcal-heat.start_reading_gcal, heat.consumption_gcal, rtol=0, atol=1e-6)
    events = public['contractual_events']
    confirmed = events.confirmed_hours.gt(0)
    assert ((events.observed_to-events.observed_from).dt.total_seconds()/3600).eq(events.confirmed_hours).all()
    assert events.loc[~confirmed, 'claim_rub'].eq('not_applicable').all()
    assert events.loc[confirmed, 'evidence_source'].eq('continuous_logger').all()
    assert np.allclose(events.loc[confirmed, 'claim_rub'].astype(float),
                       events.loc[confirmed, 'confirmed_hours']*events.loc[confirmed, 'claim_rub_per_confirmed_hour'])
    payments = public['claim_payments'].merge(events[['event_id', 'claim_rub', 'observed_to']], on='event_id', validate='1:1')
    assert payments.paid_at.ge(payments.observed_to).all()
    assert payments.paid_rub.eq(payments.claim_rub).all()


def verifies_rooms_and_actions(sim, public, frame):
    room = public['rooms']
    totals = room.groupby('branch_id').agg(area=('area_m2', 'sum'), heated=('heated_area_m2', 'sum'),
       volume=('heated_volume_m3', 'sum'), power=('emitter_power_kw', 'sum')).reindex(sim.branches.branch_id)
    for col, passport in {'area': 'total_area_m2', 'heated': 'heated_area_m2', 'volume': 'heated_volume_m3',
                          'power': 'radiator_power_kw'}.items():
        assert np.allclose(totals[col], sim.branches[passport], atol=4e-6, rtol=0)
    assert not room.loc[room.purpose.isin(['attic', 'storage']), 'include_in_comfort_average'].any()
    snapshot = sim.temperatures
    weekdays = snapshot.branch_id.map(sim.branches.set_index('branch_id').weekly_schedule).map(
        {schedule: hours[0] for schedule, hours in SCHEDULE.items()})
    assert snapshot.measured_at.dt.dayofweek.lt(weekdays).all()
    assert snapshot.loc[snapshot.observation_type.eq('working'), 'measured_at'].dt.hour.eq(11).all()
    assert (room.area_m2*room.heated_fraction-room.heated_area_m2).abs().max() < 1e-5
    eta = sim.boilers.groupby('branch_id').nominal_power_kw.sum().reindex(sim.branches.branch_id).fillna(0)
    assert np.allclose(eta, sim.branches.boiler_capacity_kw)
    design = np.array([2., 2.])
    shortage = lambda power: np.maximum(0, 1-np.array(power)/design)
    assert shortage([2, 2]).max() < shortage([4, 0]).max()
    assert frame.effective_from.le(frame.month).all() and frame.month.lt(frame.effective_to).all()
    history = sim.passports
    close = history.groupby('branch_id').effective_from.shift(-1).fillna(pd.Timestamp(END))
    assert history.effective_to.eq(close).all()
    assert history.groupby('branch_id').effective_from.min().eq(START).all()
    for action in ACTION_COLUMNS:
        assert frame[action].any() and (~frame[action]).any()
        changed = sim.changes.loc[sim.changes.field.eq(action)]
        assert len(changed) >= 100
        recorded = frame.set_index(['branch_id', 'month'])[action]
        assert recorded.reindex(pd.MultiIndex.from_frame(changed[['branch_id', 'effective_from']])).all()
        before = changed.assign(previous_month=changed.effective_from-pd.offsets.MonthBegin())
        assert not recorded.reindex(pd.MultiIndex.from_frame(before[['branch_id', 'previous_month']])).any()
    for columns in [RATING_FIELDS, CALCULATOR_FIELDS]:
        forbidden = PRIVATE_FIELDS | {'branch_id', 'location_id', 'temperature_c', 'min_working_temperature',
                                     'eligible', 'cost_rub', 'heat_gcal', 'end_value', 'end_reading_gcal', 'visitors'}
        assert not set(columns).intersection(forbidden)
        assert not frame[columns].isna().any().any()
        assert not frame[columns].select_dtypes(include=['str', 'object']).isin(['', 'unknown']).any().any()
    assert not set(map(tuple, sim.counterfactuals[['branch_id', 'month']].to_numpy())).intersection(
        set(map(tuple, frame.loc[frame.month.le('2024-06-01'), ['branch_id', 'month']].to_numpy())))
    vestibule = sim.counterfactuals.loc[sim.counterfactuals.action.eq('has_vestibule')]
    assert vestibule.loc[vestibule.active_degree_days.eq(0), 'true_saving_gcal'].eq(0).all()
    heated = vestibule.loc[vestibule.active_degree_days.gt(0)]
    for column in ['active_degree_days', 'door_open_minutes_day']:
        assert heated.loc[heated[column].ge(heated[column].quantile(.8)), 'true_saving_gcal'].median() > heated.loc[
            heated[column].le(heated[column].quantile(.2)), 'true_saving_gcal'].median()


def verifies_demos(demo, frame):
    cases = demo.set_index('scenario_role')
    assert cases.at['leader', 'expected_gap_gcal'] == 0
    assert cases.at['same_conditions', 'expected_gap_gcal'] == 5
    assert cases.at['same_conditions', 'direct_bill_saving_rub'] == 5000
    assert cases.at['ten_percent', 'expected_reference_gcal'] == 22
    assert cases.at['ten_percent', 'expected_gap_gcal'] == 3
    assert cases.at['fixed_claim', 'confirmed_hours'] == 6
    assert cases.at['fixed_claim', 'claim_rub'] == 1800
    assert cases.at['fixed_claim', 'paid_rub'] == cases.at['fixed_claim', 'direct_bill_saving_rub'] == 0
    assert cases.at['complaint', 'claim_rub'] == 'not_applicable'
    assert not cases.at['underheat', 'eligible']
    assert 0 < cases.at['vestibule', 'vestibule_saving_gcal'] < cases.at['vestibule', 'expected_gap_gcal']
    assert cases.at['vestibule', 'vestibule_and_curtain_saving_gcal'] > cases.at['vestibule', 'vestibule_saving_gcal']
    khimki = frame.loc[frame.location_id.eq('LOC-003') & frame.month.eq('2025-01-01')].reset_index(drop=True)
    candidates = pair_candidates(khimki)
    leader = khimki.index[khimki.branch_id.eq(cases.at['leader', 'branch_id'])].item()
    rare = khimki.index[khimki.branch_id.eq(cases.at['rare', 'branch_id'])].item()
    assert ((candidates.row_a == leader) & khimki.eligible.reindex(candidates.row_b).to_numpy()).sum() >= 5
    assert not candidates.row_a.eq(rare).any()
    assert khimki.cold_spell_days.ge(5).all()
    for role in ['leader', 'same_conditions', 'ten_percent', 'vestibule', 'normal_peer_1', 'normal_peer_2']:
        current = khimki.loc[khimki.branch_id.eq(cases.at[role, 'branch_id'])].iloc[0]
        i = current.name
        peers = khimki.loc[candidates.loc[candidates.row_a.eq(i), 'row_b']]
        pool = pd.concat([peers, khimki.loc[[i]]]).loc[lambda row: row.eligible]
        orientation = pool.heat_gcal*current.reference_load_gcal/pool.reference_load_gcal
        assert pool.loc[orientation.idxmin(), 'branch_id'] == cases.at['leader', 'branch_id']
        assert abs(orientation.min()-cases.at[role, 'expected_reference_gcal']) < .05
    assert cases.at['leader', 'heat_gcal'] > cases.at['leader', 'prior_month_gcal']


def verify(sim, public, frame, demo, clean, recovered):
    assert set(public) in (set(KEYS), set(KEYS | NEW_KEYS))
    assert len(sim.branches) == 2000 and len(frame) == 72000
    assert len(sim.locations) == 100
    verifies_relations(public)
    verifies_finance(public, sim)
    if 'personnel_payroll' in public:
        plan = public['personnel_plan']
        actual = public['personnel_payroll']
        assert len(plan) == len(actual) == len(frame)
        assert plan[['branch_id', 'month']].equals(actual[['branch_id', 'month']])
        assert plan.rates_known_on.le(plan.rates_effective_from).all() and plan.rates_effective_from.le(plan.month).all()
        headcounts = plan[[f'planned_headcount_{role}' for role in ROLES]]
        assert headcounts.ge(0).all().all()
        assert headcounts.sum(axis=1).eq(plan.planned_headcount).all()
        assert plan.planned_headcount.ge(sim.months.employees_per_shift).all()
        assert actual[PAY_COMPONENTS].ge(0).all().all()
        assert (actual[PERSONNEL_TARGET] * 100).round().eq(actual[PAY_COMPONENTS].sum(axis=1)).all()
        equipment = public['gas_equipment']
        assert equipment.boiler_id.isin(sim.boilers.boiler_id).all()
        assert equipment.boiler_installed_on.le(equipment.last_maintenance_on).all()
        assert equipment.last_maintenance_on.le(equipment.month).all()
        assert equipment.meter_installed_on.le(equipment.month).all()
    verifies_rooms_and_actions(sim, public, frame)
    verifies_demos(demo, frame)
    pd.testing.assert_frame_equal(clean.reset_index(drop=True), recovered)
    return {name: len(public[name]) for name in sorted(public)}

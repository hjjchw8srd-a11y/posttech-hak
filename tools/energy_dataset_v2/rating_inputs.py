import pandas as pd

from .simulate import ACTION_COLUMNS


RATING_FIELDS = ['heated_area_m2', 'hdd_18', 'degree_area', 'heating_days', 'duration_days',
                 'working_hours', 'avg_temp_c', 'target_temperature_c', 'placement_type', 'heating_type',
                 'heated_volume_m3', 'wall_r_m2k_w', 'wall_area_m2', 'window_u_w_m2k', 'window_area_m2',
                 'roof_area_m2', 'roof_insulated', 'floor_insulated', 'exterior_door_area_m2',
                 'loading_gate_area_m2', 'envelope_index_w_k', 'planned_door_open_minutes_day',
                 'active_degree_days', 'object_type']
CALCULATOR_FIELDS = RATING_FIELDS + list(ACTION_COLUMNS) + ['curtain_installed', 'door_open_minutes_day']


def prepare(sim, public):
    temp = sim.temperatures.loc[sim.temperatures.include_in_comfort_average & sim.temperatures.observation_type.eq('working')]
    comfort = temp.groupby(['branch_id', 'month'], as_index=False).agg(
        min_working_temperature=('temperature_c', 'min'), true_underheat=('true_underheat', 'any'))
    terms = public['resource_intervals'].loc[public['resource_intervals'].resource.eq('heat'),
                    ['branch_id', 'start_date', 'variable_tariff_rub_per_unit']].rename(columns={'start_date': 'month'})
    frame = sim.months.merge(comfort, on=['branch_id', 'month'], validate='1:1').merge(
        terms, on=['branch_id', 'month'], validate='1:1')
    return frame.assign(eligible=frame.min_working_temperature.ge(frame.target_temperature_c-2))


def pair_candidates(frame):
    keys = ['location_id', 'month', 'object_type', 'heating_type', 'placement_type', 'building_archetype']
    rows = frame.loc[frame.heat_gcal.gt(.15) & frame.heating_days.gt(0),
                     [*keys, 'branch_id', 'heated_area_m2', 'reference_load_gcal']].reset_index(names='row')
    pairs = rows.merge(rows, on=keys, suffixes=('_a', '_b'))
    area_ratio = pairs.heated_area_m2_a/pairs.heated_area_m2_b
    comparable = pairs.row_a.ne(pairs.row_b) & area_ratio.between(.70, 1/.70) & pairs.reference_load_gcal_b.gt(.05)
    return pairs.loc[comparable, ['row_a', 'row_b']].reset_index(drop=True)


def private_peer_truth(frame):
    closed = frame.loc[~frame.demo_branch].reset_index(drop=True)
    keys = closed[['branch_id', 'month', 'heat_gcal', 'reference_load_gcal', 'true_underheat']]
    pairs = pair_candidates(closed).join(keys.add_suffix('_a'), on='row_a').join(keys.add_suffix('_b'), on='row_b')
    pairs = pairs.loc[~pairs.true_underheat_b].copy()
    pairs['normalization_coefficient'] = pairs.reference_load_gcal_a/pairs.reference_load_gcal_b
    pairs['oriented_gcal'] = pairs.heat_gcal_b*pairs.normalization_coefficient
    with_self = pd.concat([pairs[['row_a', 'branch_id_a', 'branch_id_b', 'month_a', 'oriented_gcal']],
        keys.loc[~keys.true_underheat & keys.heat_gcal.gt(.15), ['branch_id', 'month', 'heat_gcal']].reset_index(
            names='row_a').assign(branch_id_b=lambda row: row.branch_id).rename(columns={
                'branch_id': 'branch_id_a', 'month': 'month_a', 'heat_gcal': 'oriented_gcal'})], ignore_index=True)
    enough = with_self.groupby('row_a').row_a.transform('size').ge(3)
    leaders = (with_self.loc[enough].sort_values(['oriented_gcal', 'branch_id_b']).drop_duplicates('row_a')
               .join(keys.heat_gcal, on='row_a'))
    leaders['true_gap_gcal'] = (leaders.heat_gcal-leaders.oriented_gcal).clip(lower=0)
    leaders = leaders[['branch_id_a', 'branch_id_b', 'month_a', 'oriented_gcal', 'true_gap_gcal']].rename(
        columns={'branch_id_a': 'branch_id', 'branch_id_b': 'leader_branch_id', 'month_a': 'month'})
    return pairs[['branch_id_a', 'branch_id_b', 'month_a', 'normalization_coefficient', 'oriented_gcal']], leaders

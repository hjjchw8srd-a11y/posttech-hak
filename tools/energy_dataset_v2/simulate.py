from dataclasses import dataclass
from math import pi

import numpy as np
import pandas as pd


START = '2023-01-01'
END = '2026-01-01'
MONTHS = pd.date_range(START, END, freq='MS', inclusive='left')
DEMO_MONTH = pd.Timestamp('2025-01-01')
ACTION_COLUMNS = ('has_vestibule', 'curtain_working', 'balanced', 'weather_control')
GAS_KWH_M3 = 9.5
KWH_GCAL = 1163.0
NA = 'not_applicable'
CLIMATES = {
    'arctic_subarctic': (-2, 15), 'continental_cold': (3, 21),
    'continental_moderate': (7, 16), 'extreme_continental': (-7, 29),
    'far_east_monsoon': (6, 17), 'maritime_mild': (10, 10),
    'southern_mild': (12, 13), 'subarctic_continental': (-3, 24),
    'subarctic_maritime': (0, 12), 'temperate_continental': (6, 15),
    'temperate_humid': (8, 11),
}
SCHEDULE = {'daily_8_20': (7, 12), 'mon_sat_8_20': (6, 12),
            'mon_fri_9_18': (5, 9), 'rural_5d_short': (5, 6), 'rural_3d_week': (3, 5)}
AREAS = {'urban_main': (200, 510), 'urban_standard': (105, 310),
         'urban_compact': (62, 170), 'district_hub': (140, 330),
         'rural_standard': (75, 185), 'rural_small': (40, 105), 'warehouse': (340, 870)}


@dataclass
class Simulation:
    seed: int
    locations: pd.DataFrame
    branches: pd.DataFrame
    rooms: pd.DataFrame
    boilers: pd.DataFrame
    weather: pd.DataFrame
    seasons: pd.DataFrame
    passports: pd.DataFrame
    changes: pd.DataFrame
    months: pd.DataFrame
    temperatures: pd.DataFrame
    demo: pd.DataFrame
    counterfactuals: pd.DataFrame


def weather_tables(locations, rng):
    dates = pd.date_range(START, END, inclusive='left')
    regional = {}
    frames = []
    for loc in locations.itertuples(index=False):
        normal, amplitude = CLIMATES[loc.climate_profile]
        if loc.region_code not in regional:
            innovations = rng.normal(0, 2.4, len(dates))
            for i in range(1, len(dates)):
                innovations[i] += 0.73 * innovations[i - 1]
            regional[loc.region_code] = innovations
        common_cold = (dates >= '2025-01-09') & (dates < '2025-01-17')
        cold = np.where(common_cold, -7.0, 0.0)
        space = rng.normal(0, 0.9, len(dates))
        mean = np.round(normal - amplitude * np.cos(2*pi*(dates.dayofyear-19)/365.25)
                        + regional[loc.region_code] + cold + space, 2)
        summer = np.sin(2*pi*(dates.dayofyear-80)/365.25)
        hours = np.clip(12 + (loc.latitude/14) * summer, 0, 24).round(2)
        frames.append(pd.DataFrame({'location_id': loc.location_id, 'date': dates,
                                    't_mean_c': mean, 'hdd_18': np.maximum(0, 18-mean).round(2),
                                    't_min_c': (mean-rng.uniform(2, 6, len(dates))).round(2),
                                    't_max_c': (mean+rng.uniform(2, 6, len(dates))).round(2),
                                    'cdd_22': np.maximum(0, mean-22).round(2), 'daylight_hours': hours,
                                    'is_heating_day': pd.Series(mean).rolling(5, min_periods=1).mean().lt(10),
                                    'weekday': dates.dayofweek, 'is_synthetic': True}))
    weather = pd.concat(frames, ignore_index=True)
    weather['cold_spell'] = (weather.date.between('2025-01-09', '2025-01-16') |
                             (weather.t_mean_c < -25))
    seasons = weather.assign(year=weather.date.dt.year).groupby(
        ['location_id', 'year'], as_index=False).agg(heating_days=('is_heating_day', 'sum'))
    seasons['start_date'] = pd.to_datetime(seasons.year.astype(str) + '-01-01')
    seasons['end_date'] = seasons.start_date + pd.DateOffset(years=1)
    seasons['is_synthetic'] = True
    return weather, seasons


def branches_and_rooms(roster, drivers, rng):
    branches, rooms, boilers, demo = [], [], [], []
    khimki = roster.index[roster.location_id.eq('LOC-003')][:10].tolist()
    roles = ('leader', 'same_conditions', 'ten_percent', 'underheat', 'vestibule',
             'normal_peer_1', 'normal_peer_2', 'fixed_claim', 'complaint', 'rare')
    demo_indices = dict(zip(khimki, roles, strict=True))
    for j, (source, draws) in enumerate(zip(roster.itertuples(index=False),
                                           drivers.itertuples(index=False), strict=True)):
        role = demo_indices.get(j)
        urban = int(source.location_id[-3:]) < 40
        kind = rng.choice(['urban_compact', 'urban_standard', 'urban_main'], p=[.30, .55, .15]) if urban else rng.choice(
            ['rural_standard', 'rural_small', 'district_hub', 'urban_standard'], p=[.36, .29, .17, .18])
        if j % 173 == 0 or role == 'rare':
            kind = 'warehouse'
        elif role:
            kind = 'urban_standard'
        detached = bool(rng.random() < (.32 if urban else .70) or kind == 'warehouse')
        area = float(round(rng.uniform(*AREAS[kind]), 1))
        height = float(round(rng.uniform(2.55, 3.65 if kind != 'warehouse' else 5.1), 2))
        score = draws.envelope_draw
        schedule = rng.choice(list(SCHEDULE)[:3] if urban else list(SCHEDULE)[2:])
        heating = rng.choice(['central_water', 'own_boiler_gas', 'electric_only', 'own_boiler_solid_fuel'],
                             p=[.71, .19, .08, .02] if urban else [.44, .35, .16, .05])
        central = heating == 'central_water'
        shape = rng.uniform(3.65, 5.1)
        if role and role != 'rare':
            detached, area, height, score, schedule, heating, central, shape = (
                False, 165.0, 2.90, .5, 'mon_sat_8_20', 'central_water', True, 4.3)
            if role == 'ten_percent':
                area = 181.5
        roof = detached
        fractions = [0.42, 0.32, 0.16, 0.10] if kind != 'warehouse' else [1.0]
        purposes = ['service_hall', 'office', 'storage', 'attic'] if len(fractions) == 4 else ['warehouse']
        heat_fraction = [1.0, 1.0, .65, .10] if len(fractions) == 4 else [.82]
        areas = [round(area * frac, 1) for frac in fractions[:-1]]
        areas.append(round(area - sum(areas), 1))
        heated_parts = [round(a*f, 5) for a, f in zip(areas, heat_fraction)]
        heated_area, volume = sum(heated_parts), sum(heated_parts)*height
        emitter_total = round(heated_area*(.31 if role and role != 'rare' else .155 + .030*detached), 3)
        radiator_weights = np.array(heated_parts)/heated_area
        bad_distribution = bool(rng.random() < .10 or role == 'underheat')
        if bad_distribution and len(fractions) == 4:
            radiator_weights[0] += radiator_weights[1]*.94
            radiator_weights[1] *= .06
        for i, (purpose, part, frac, radiator) in enumerate(zip(purposes, areas, heat_fraction,
                                                                radiator_weights, strict=True)):
            rooms.append((f'{source.branch_id}-R{i+1:02}', source.branch_id, purpose, part, height,
                          frac, round(part*frac, 5), round(part*frac*height, 6),
                          round(radiator*emitter_total, 3),
                          'convector' if heating == 'electric_only' else 'radiator',
                          purpose in {'service_hall', 'office', 'warehouse'}, True))
        wall_area = round(shape*area**.5*height*(1.0 if detached else .48), 2)
        if role and role != 'rare':
            wall_area = round(shape*165**.5*height*.48, 2)*(area/165)
        windows = round(wall_area*(.15 + .19*score), 2)
        wall_r = round(.74 + 2.25*score, 3)
        window_u = round(3.10 - 1.70*score, 3)
        b = dict(branch_id=source.branch_id, filial_id=source.filial_id, filial_name=source.filial_name,
                 location_id=source.location_id, synthetic_address=source.synthetic_address,
                 object_type=kind, placement_type='detached' if detached else 'embedded',
                 building_archetype=('embedded_gallery' if role and role != 'rare' else
                                     'detached_masonry' if detached else 'embedded_masonry'),
                 total_area_m2=area, heated_area_m2=round(heated_area, 5), heated_volume_m3=round(volume, 6),
                 avg_ceiling_height_m=height, building_floors=2 if role and role != 'rare' else 1 if detached else 5,
                 branch_floor=1, build_year=int(1963+56*score), last_renovation_year=int(2004+18*score),
                 wall_material='brick' if score < .68 else 'aerated_concrete',
                 wall_area_m2=wall_area, wall_r_m2k_w=wall_r,
                 insulation_level='basic' if score < .4 else 'modern_standard',
                 insulation_material='mineral_wool' if score >= .26 else 'none',
                 insulation_thickness_mm=int(30+150*score) if score >= .26 else 0,
                 insulation_condition='worn' if score < .4 else 'good',
                 window_type='old_wood_double' if score < .24 else ('pvc_double_pane' if score < .75 else 'pvc_triple_energy_saving'),
                 window_area_m2=windows, facade_glazing_pct=round(100*windows/wall_area, 3),
                 window_u_w_m2k=window_u, window_tightness='worn' if score < .35 else 'good',
                 adjacent_heated_spaces=NA if detached else 'heated_above_and_sides',
                 roof_material='metal' if roof else NA, roof_area_m2=area if roof else 0.,
                 roof_insulated=('yes' if score > .35 else 'no') if roof else NA,
                 roof_insulation_condition=('good' if score > .6 else 'worn') if roof and score > .35 else NA,
                 floor_material='concrete', floor_insulated=bool(score > .47), thermal_bridges=bool(score < .40),
                 exterior_door_area_m2=round(2.05 + .6*(area > 190), 2) if not role or role == 'rare' else 2.05*area/165,
                 loading_gates=int(kind == 'warehouse'),
                 loading_gate_area_m2=round(8.5*(kind == 'warehouse'), 2), door_tightness='worn' if score < .35 else 'good',
                 door_closer_condition='working' if score > .23 or role else 'worn',
                 heating_type=heating, heat_source={'central_water': 'district_network', 'own_boiler_gas': 'boiler',
                     'own_boiler_solid_fuel': 'boiler', 'electric_only': 'electric_heaters'}[heating],
                 heating_fuel={'central_water': NA, 'own_boiler_gas': 'natural_gas',
                     'own_boiler_solid_fuel': 'solid_fuel', 'electric_only': 'electricity'}[heating],
                 boiler_count=int(not central and heating != 'electric_only'),
                 boiler_capacity_kw=round(1.45*emitter_total, 2) if not central and heating != 'electric_only' else 0,
                 boiler_efficiency_pct=round((.79+.13*score)*100, 2) if not central and heating != 'electric_only' else NA,
                 heater_count=len(fractions) if heating == 'electric_only' else 0,
                 electric_heater_power_kw=emitter_total if heating == 'electric_only' else 0,
                 radiator_power_kw=round(sum(r[8] for r in rooms[-len(fractions):]), 3),
                 zonal_regulation=bool(score > .55), heating_pipe_insulation='worn' if score < .32 else 'good',
                 heating_system_condition='aging' if score < .16 else 'serviceable',
                 weekly_schedule=schedule, target_temperature_c=18.0 if kind == 'warehouse' else 21.0,
                 ventilation_hours_day=round(.15+.7*score, 2), cooled_area_m2=round(heated_area*.45, 3) if score > .62 else 0,
                 installed_equipment_kw=round(area*.027+2, 3), lighting_kw=round(area*draws.lighting_w_per_m2/1000, 3),
                 led_share_pct=round(32+65*score, 1), employees_per_shift=max(2, round(area/45)),
                 toilets=max(1, round(area/125)), cleaning_days_per_week=SCHEDULE[schedule][0],
                 daily_cleaned_area_m2=round(area*.86, 3), is_synthetic=True)
        branches.append(b)
        if b['boiler_count']:
            boilers.append((f'{source.branch_id}-B01', source.branch_id, b['heating_fuel'],
                            'condensing' if heating == 'own_boiler_gas' and score > .55 else 'conventional',
                            b['boiler_capacity_kw'], b['boiler_efficiency_pct'], True))
        if role:
            demo.append((role, source.branch_id, DEMO_MONTH))
    return (pd.DataFrame(branches),
            pd.DataFrame(rooms, columns='room_id branch_id purpose area_m2 ceiling_height_m heated_fraction heated_area_m2 heated_volume_m3 emitter_power_kw emitter_type include_in_comfort_average is_synthetic'.split()),
            pd.DataFrame(boilers, columns='boiler_id branch_id fuel boiler_type nominal_power_kw efficiency_pct is_synthetic'.split()),
            pd.DataFrame(demo, columns=['scenario_role', 'branch_id', 'month']))


def passport_history(branches, demo, rng):
    initial = pd.DataFrame({'branch_id': branches.branch_id})
    for action, p in zip(ACTION_COLUMNS, [.50, .42, .52, .56], strict=True):
        initial[action] = rng.random(len(branches)) < p
    initial['curtain_installed'] = initial.curtain_working | (rng.random(len(branches)) < .29)
    initial['curtain_type'] = np.where(initial.curtain_installed, 'electric', NA)
    initial['curtain_power_kw'] = np.where(initial.curtain_installed, 4.5, 0.)
    initial['curtain_automatic'] = np.where(initial.curtain_installed, rng.random(len(branches)) < .72, False)
    initial.loc[initial.branch_id.isin(demo.branch_id), list(ACTION_COLUMNS)] = False
    initial.loc[initial.branch_id.isin(demo.branch_id), 'curtain_installed'] = True
    initial.loc[initial.branch_id.isin(demo.branch_id), 'curtain_power_kw'] = 4.5
    initial.loc[initial.branch_id.isin(demo.branch_id), 'curtain_type'] = 'electric'
    initial['effective_from'] = MONTHS[0]
    changes = []
    for action, cost in zip(ACTION_COLUMNS, [62_000, 16_000, 28_000, 43_000], strict=True):
        eligible = initial.index[~initial[action] & ~initial.branch_id.isin(demo.branch_id)]
        if action == 'curtain_working':
            eligible = eligible[initial.loc[eligible, 'curtain_installed']]
        for index in rng.choice(eligible, min(145, len(eligible)), replace=False):
            start = MONTHS[int(rng.integers(6, 34))]
            changes.append((initial.at[index, 'branch_id'], start, action, False, True, cost, True))
    changes = pd.DataFrame(changes, columns='branch_id effective_from field old_value new_value investment_cost_rub is_synthetic'.split())
    changes = changes.sort_values(['branch_id', 'effective_from', 'field'], ignore_index=True)
    history = [initial]
    for (branch_id, effective), batch in changes.groupby(['branch_id', 'effective_from'], sort=True):
        previous = history[-1]
        if len(previous) != 1 or previous.branch_id.iat[0] != branch_id:
            previous = initial.loc[initial.branch_id.eq(branch_id)]
        new = previous.assign(effective_from=effective)
        for field in batch.field:
            new[field] = True
        history.append(new)
    result = pd.concat(history, ignore_index=True).sort_values(['branch_id', 'effective_from'], ignore_index=True)
    result['effective_to'] = result.groupby('branch_id').effective_from.shift(-1).fillna(pd.Timestamp(END))
    result['vestibule_heating'] = np.where(result.has_vestibule, 'no', NA)
    result['curtain_condition'] = np.select([result.curtain_working, result.curtain_installed], ['working', 'faulty'], default=NA)
    return result.assign(is_synthetic=True), changes


def heat_load(frame, state):
    vestibule, curtain, balanced, control = [np.asarray(state[column], dtype=float) for column in ACTION_COLUMNS]
    air_loss = frame.entry_load_gcal * (1 - .46*vestibule - .24*curtain + .18*vestibule*curtain)
    control_loss = frame.reference_load_gcal * (.13*(1-control) + .12*(1-balanced))
    demand = frame.reference_load_gcal + air_loss + control_loss
    delivered = demand * frame.efficiency_factor * frame.measurement_noise * frame.capacity_factor
    return np.maximum(0, delivered)


def working_date(month, schedule, earliest_day):
    week_days, _ = SCHEDULE[schedule]
    date = month + pd.Timedelta(days=earliest_day-1)
    while date.dayofweek >= week_days or (date.month, date.day) in {(1, 1), (1, 2), (5, 9)}:
        date += pd.Timedelta(days=1)
    return date


def monthly(branches, weather, drivers, passports, demo, rng):
    weather_month = weather.assign(month=weather.date.dt.to_period('M').dt.to_timestamp()).groupby(
        ['location_id', 'month'], as_index=False).agg(avg_temp_c=('t_mean_c', 'mean'),
        hdd_18=('hdd_18', 'sum'), cdd_22=('cdd_22', 'sum'), min_temp_c=('t_min_c', 'min'),
        max_temp_c=('t_max_c', 'max'), heating_days=('is_heating_day', 'sum'),
        daylight_hours=('daylight_hours', 'mean'), cold_spell_days=('cold_spell', 'sum'))
    frame = branches.merge(drivers.assign(branch_id=branches.branch_id), on='branch_id', validate='1:1').merge(
        weather_month, on='location_id', validate='m:m')
    frame = pd.merge_asof(frame.sort_values(['month', 'branch_id']),
                          passports.sort_values(['effective_from', 'branch_id']).drop(columns='is_synthetic'),
                          by='branch_id', left_on='month', right_on='effective_from', direction='backward')
    frame = frame.sort_values(['branch_id', 'month'], ignore_index=True)
    demo_branches = demo.loc[demo.scenario_role.ne('rare'), 'branch_id']
    matched_demo = frame.branch_id.isin(demo_branches)
    frame.loc[matched_demo, 'visitors_per_hour'] = 12.0
    frame.loc[matched_demo, 'door_seconds_per_visitor'] = 16.0
    by_branch = frame.branch_id.map(pd.Series(rng.lognormal(0, .105, len(branches)), index=branches.branch_id))
    frame['efficiency_factor'] = by_branch.clip(.82, 1.35)
    n = len(frame)
    frame['duration_days'] = frame.month.dt.days_in_month
    open_days = {(m, days): sum(day.dayofweek < days and (day.month, day.day) not in {(1, 1), (1, 2), (5, 9)}
                              for day in pd.date_range(m, periods=m.days_in_month))
                 for m in MONTHS for days, _ in SCHEDULE.values()}
    schedule = frame.weekly_schedule.map(SCHEDULE)
    frame['working_days'] = [open_days[(m, hours[0])] for m, hours in zip(frame.month, schedule, strict=True)]
    frame['working_hours'] = frame.working_days * schedule.str[1]
    frame['outside_schedule_hours'] = np.where(rng.random(n) < .065, rng.integers(2, 15, n), 0)
    frame['planned_visitors'] = (frame.visitors_per_hour * frame.working_hours).round().astype(int)
    season_visit = 1 + .12*np.cos((frame.month.dt.month-12)*pi/6)
    frame['visitors'] = (frame.planned_visitors*season_visit*rng.lognormal(0, .095, n)).round().astype(int)
    frame['planned_door_open_minutes_day'] = (frame.planned_visitors*frame.door_seconds_per_visitor / (60*frame.duration_days)).round(3)
    fault = rng.random(n) < .031
    frame['door_open_minutes_day'] = (frame.visitors*frame.door_seconds_per_visitor/(60*frame.duration_days)
                                      * np.where(fault, 1.65, 1.0)).round(3)
    frame['curtain_runtime_hours_day'] = np.where(frame.curtain_working & frame.heating_days.gt(0),
                                                 frame.working_hours/frame.duration_days*.36, 0)
    frame['lighting_hours_day'] = (frame.working_hours/frame.duration_days*.88).round(3)
    frame['outdoor_lighting_hours_day'] = (24-frame.daylight_hours).round(3)
    frame['equipment_hours_day'] = ((frame.working_hours+frame.outside_schedule_hours)/frame.duration_days).round(3)
    frame['electric_heater_hours_day'] = np.where(frame.heating_type.eq('electric_only'), frame.heating_days/frame.duration_days*10, 0)
    frame['staff_person_hours'] = frame.employees_per_shift*(frame.working_hours+frame.outside_schedule_hours)
    frame['person_hours'] = (frame.staff_person_hours + .13*frame.visitors).round(2)
    frame['average_people_during_open_hours'] = (frame.person_hours/frame.working_hours).round(2)
    detached = frame.placement_type.eq('detached')
    degree_days = np.maximum(0, frame.hdd_18 - (18-frame.target_temperature_c+3.5)*frame.heating_days)
    frame['active_degree_days'] = np.where(frame.heating_days.gt(0), degree_days, 0)
    frame['degree_area'] = frame.hdd_18 * frame.heated_area_m2
    floor_u = np.where(frame.floor_insulated, .36, .67)
    roof_u = np.select([frame.roof_insulated.eq('yes'), detached], [.32, .84], default=0.06)
    frame['envelope_index_w_k'] = ((frame.wall_area_m2-frame.window_area_m2)/frame.wall_r_m2k_w
            + frame.window_u_w_m2k*frame.window_area_m2 + frame.total_area_m2*(floor_u+roof_u)
            + .29*frame.heated_volume_m3 + 3.6*frame.exterior_door_area_m2
            + 2.7*frame.loading_gate_area_m2)
    frame['reference_load_gcal'] = (frame.envelope_index_w_k*24*frame.active_degree_days/1000/KWH_GCAL
                                    * (1 + .21*(frame.working_hours/(24*frame.duration_days)-.25)))
    frame['entry_load_gcal'] = (.033*frame.exterior_door_area_m2*frame.door_open_minutes_day
                                *frame.active_degree_days/KWH_GCAL)
    capacity_event = (rng.random(n) < .013) & frame.active_degree_days.gt(100)
    frame['capacity_factor'] = np.where(capacity_event, rng.uniform(.60, .83, n), 1.0)
    frame['measurement_noise'] = rng.lognormal(0, .048, n)
    frame['heat_gcal'] = heat_load(frame, frame).round(3)
    frame['event_code'] = np.select([capacity_event, fault, frame.efficiency_factor.gt(1.15),
                                     frame.cold_spell_days.ge(5)], ['capacity_limit', 'door_fault', 'chronic_loss', 'weather_peak'],
                                    default='ordinary')
    roles = frame.branch_id.map(demo.set_index('branch_id').scenario_role)
    demo_closed = roles.notna() & frame.month.eq(DEMO_MONTH)
    demo_heat = {'leader': 20, 'same_conditions': 25, 'ten_percent': 25, 'underheat': 15,
                 'vestibule': 28, 'normal_peer_1': 26, 'normal_peer_2': 27, 'fixed_claim': 24,
                 'complaint': 24.5, 'rare': 75}
    fixture_draw = frame.loc[demo_closed, ['branch_id', 'heat_gcal']].assign(desired=roles[demo_closed].map(demo_heat))
    fixture_multiplier = (fixture_draw.desired/fixture_draw.heat_gcal).set_axis(fixture_draw.branch_id)
    frame['heat_gcal'] = (frame.heat_gcal*frame.branch_id.map(fixture_multiplier).fillna(1)).round(3)
    frame.loc[demo_closed, 'heat_gcal'] = roles[demo_closed].map(demo_heat)
    frame.loc[demo_closed, 'event_code'] = 'weather_peak'
    frame.loc[demo_closed & roles.eq('underheat'), 'event_code'] = 'capacity_limit'
    frame.loc[demo_closed & roles.eq('vestibule'), 'event_code'] = 'chronic_loss'
    frame['demo_branch'] = roles.notna()
    frame['electricity_kwh'] = (frame.installed_equipment_kw*frame.equipment_load_fraction*frame.equipment_hours_day*frame.duration_days
        + frame.lighting_kw*(frame.lighting_hours_day + .16*frame.outdoor_lighting_hours_day)*frame.duration_days
        + frame.visitors*.026 + frame.curtain_power_kw*frame.curtain_runtime_hours_day*.55*frame.duration_days
        + frame.heat_gcal*KWH_GCAL*frame.heating_type.eq('electric_only')
        + frame.cooled_area_m2*.04*frame.cdd_22).round(3)
    frame['water_m3'] = ((6.9*frame.visitors+27*frame.employees_per_shift*frame.working_days
         + frame.cleaning_l_per_m2*frame.daily_cleaned_area_m2*frame.working_days)/1000).round(3)
    eta = pd.to_numeric(frame.boiler_efficiency_pct, errors='coerce').fillna(100)/100
    frame['gas_m3'] = (frame.heat_gcal*KWH_GCAL/(GAS_KWH_M3*eta)*frame.heating_type.eq('own_boiler_gas')).round(3)
    return frame


def temperature_observations(frame, rooms, demo, rng):
    columns = ['branch_id', 'month', 'weekly_schedule', 'target_temperature_c', 'heating_days', 'min_temp_c',
               'active_degree_days', 'capacity_factor', 'balanced', 'heat_gcal', 'reference_load_gcal']
    obs = frame[columns].merge(rooms[['branch_id', 'room_id', 'heated_area_m2', 'emitter_power_kw',
                                     'include_in_comfort_average']], on='branch_id', validate='m:m')
    demo_roles = obs.branch_id.map(demo.set_index('branch_id').scenario_role)
    is_demo = demo_roles.notna() & obs.month.eq(DEMO_MONTH)
    design_kw = (obs.heated_area_m2*(.033+.0031*np.maximum(0, -obs.min_temp_c)))
    shortage = np.clip(1-obs.emitter_power_kw*obs.capacity_factor/design_kw, 0, 1)
    mild = rng.normal(0, .22, len(obs))
    physical_work = (obs.target_temperature_c + .36 - 5.7*shortage*obs.heating_days.gt(0)
            - 2.9*(1-obs.capacity_factor)*obs.heating_days.gt(0))
    physical_work = np.where(is_demo, np.where(demo_roles.eq('underheat'), 16.4, 21.3), physical_work)
    obs['true_underheat'] = physical_work < obs.target_temperature_c-2
    work = physical_work + mild
    columns = ['branch_id', 'room_id', 'month', 'include_in_comfort_average']
    dates = {(month, schedule): working_date(month, schedule, 15) for month in MONTHS for schedule in SCHEDULE}
    measured_dates = pd.Series(list(zip(obs.month, obs.weekly_schedule, strict=True)), index=obs.index).map(dates)
    rows = []
    for kind, hour, values in [('working', 11, work), ('non_working', 4, work-1.6)]:
        out = obs[[*columns, 'true_underheat']].copy()
        out['measured_at'] = measured_dates + pd.Timedelta(hours=hour)
        out['observation_type'] = kind
        out['temperature_c'] = np.round(values, 2)
        out['is_synthetic'] = True
        rows.append(out)
    return pd.concat(rows, ignore_index=True).sort_values(['branch_id', 'month', 'room_id', 'observation_type'], ignore_index=True)


def counterfactuals(frame, rng):
    pool = frame.loc[~frame.demo_branch & frame.month.ge('2024-07-01')].copy()
    selections = []
    actions = {name: [name] for name in ACTION_COLUMNS} | {'vestibule_and_curtain': list(ACTION_COLUMNS[:2])}
    for action, changed in actions.items():
        eligible = pool.loc[~pool[changed].any(axis=1)]
        if 'curtain_working' in changed:
            eligible = eligible.loc[eligible.curtain_installed]
        ids = np.concatenate([rng.choice(part.index, min(650, len(part)), replace=False)
                              for part in [eligible.loc[eligible.heating_days.gt(0)], eligible.loc[eligible.heating_days.eq(0)]]])
        sample = frame.loc[sorted(ids)].copy()
        treatment = sample.assign(**dict.fromkeys(changed, True))
        before, after = heat_load(sample, sample), heat_load(sample, treatment)
        result = sample[['branch_id', 'month', 'entry_load_gcal', 'active_degree_days', 'door_open_minutes_day']].copy()
        result['action'] = action
        result['before_gcal'] = before.round(6)
        result['after_gcal'] = after.round(6)
        result['true_saving_gcal'] = (before-after).round(6)
        selections.append(result)
    return pd.concat(selections, ignore_index=True)


def simulate(seed, roster, locations, drivers):
    rng = np.random.default_rng(seed)
    weather, seasons = weather_tables(locations, rng)
    branches, rooms, boilers, demo = branches_and_rooms(roster, drivers, rng)
    passport, changes = passport_history(branches, demo, rng)
    months = monthly(branches, weather, drivers, passport, demo, rng)
    temperatures = temperature_observations(months, rooms, demo, rng)
    counter = counterfactuals(months, rng)
    return Simulation(seed, locations, branches, rooms, boilers, weather, seasons, passport,
                      changes, months, temperatures, demo, counter)

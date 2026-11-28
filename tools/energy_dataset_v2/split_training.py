import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np
import pandas as pd

from .generate import BUNDLE_PREFIX
from .io import hash_file, read_archive, write_zip
from .tables import UNITS


KEY = ['branch_id', 'month']
STATIC = {
    'heat': 'object_type placement_type heated_area_m2 heated_volume_m3 wall_area_m2 wall_r_m2k_w '
            'window_area_m2 window_u_w_m2k roof_area_m2 roof_insulated floor_insulated exterior_door_area_m2 '
            'loading_gate_area_m2 adjacent_heated_spaces heating_type target_temperature_c',
    'electricity': 'object_type total_area_m2 cooled_area_m2 heating_type installed_equipment_kw lighting_kw '
                   'led_share_pct electric_heater_power_kw',
    'water': 'object_type total_area_m2 toilets cleaning_days_per_week daily_cleaned_area_m2',
    'gas': 'object_type placement_type heated_area_m2 heated_volume_m3 wall_area_m2 wall_r_m2k_w '
           'window_area_m2 window_u_w_m2k roof_area_m2 roof_insulated floor_insulated exterior_door_area_m2 '
           'loading_gate_area_m2 adjacent_heated_spaces target_temperature_c boiler_count boiler_capacity_kw boiler_efficiency_pct',
}
WEATHER = {
    'heat': ['avg_temp_c', 't_min_c', 't_max_c', 'hdd_18', 'heating_days'],
    'electricity': ['daylight_hours', 'cdd_22', 'hdd_18'],
    'water': [],
    'gas': ['avg_temp_c', 't_min_c', 't_max_c', 'hdd_18', 'heating_days'],
}
COMMON = ['month_of_year', 'duration_days', 'working_days', 'working_hours', 'planned_visitors', 'employees_per_shift']
HISTORY = ['history_observation_count', 'prior_consumption_mean', 'previous_month_consumption']
EXTRA = {'heat': ['planned_door_open_minutes_day'], 'electricity': ['curtain_installed', 'curtain_power_kw'],
         'water': [], 'gas': ['planned_door_open_minutes_day']}
TARGET = 'target_consumption'
TRAIN_LAST = '2024-06-01'
VALIDATION_LAST = '2024-12-01'


def require_unique(frame, keys, name):
    if frame[keys].isna().any().any() or frame[keys].eq('').any().any() or frame.duplicated(keys).any():
        raise ValueError(f'{name}: invalid or duplicate key {keys}')


def monthly_inputs(public):
    weather = public['weather_daily'].copy()
    weather['month'] = pd.to_datetime(weather.date).dt.to_period('M').dt.to_timestamp()
    weather = weather.groupby(['location_id', 'month'], as_index=False).agg(
        avg_temp_c=('t_mean_c', 'mean'), t_min_c=('t_min_c', 'min'), t_max_c=('t_max_c', 'max'),
        hdd_18=('hdd_18', 'sum'), cdd_22=('cdd_22', 'sum'), heating_days=('is_heating_day', 'sum'),
        daylight_hours=('daylight_hours', 'mean'))
    static_fields = list(dict.fromkeys(field for columns in STATIC.values() for field in columns.split()))
    branches = public['branches'][['branch_id', 'location_id', 'employees_per_shift', *static_fields]]
    hours = public['heat_operation_hours'][KEY + COMMON[1:-1] + ['planned_door_open_minutes_day']].copy()
    hours['month'] = pd.to_datetime(hours.month)
    require_unique(hours, KEY, 'heat_operation_hours')
    hours['month_of_year'] = hours.month.dt.month
    frame = hours.merge(branches, on='branch_id', how='left', validate='m:1').merge(
        weather, on=['location_id', 'month'], how='left', validate='m:1')
    versions = public['passport_history'][['branch_id', *EXTRA['electricity'], 'effective_from', 'effective_to']].copy()
    versions[['effective_from', 'effective_to']] = versions[['effective_from', 'effective_to']].apply(pd.to_datetime)
    require_unique(versions, ['branch_id', 'effective_from'], 'passport_history')
    frame = pd.merge_asof(frame.sort_values('month'), versions.sort_values('effective_from'),
                          left_on='month', right_on='effective_from', by='branch_id', direction='backward')
    if not frame.month.lt(frame.effective_to).all():
        raise ValueError('No passport valid at start of month for some observations')
    return frame


def resource_data(intervals, inputs, resource, demo_ids):
    taking = ['branch_id', 'start_date', 'end_date', 'quantity', 'unit']
    rows = intervals.loc[intervals.resource.eq(resource) & ~intervals.branch_id.isin(demo_ids), taking].copy()
    rows = rows.rename(columns={'start_date': 'month', 'quantity': TARGET})
    rows[['month', 'end_date']] = rows[['month', 'end_date']].apply(pd.to_datetime)
    require_unique(rows, KEY, f'{resource} intervals')
    if rows.empty or not rows.unit.eq(UNITS[resource]).all() or not rows[TARGET].ge(0).all():
        raise ValueError(f'{resource}: missing or invalid consumption')
    if not rows.month.dt.is_month_start.all() or not rows.end_date.eq(rows.month + pd.offsets.MonthBegin()).all():
        raise ValueError(f'{resource}: expected complete calendar months')
    rows = rows.sort_values(KEY, ignore_index=True)
    by_branch = rows.groupby('branch_id', sort=False)
    count = by_branch.cumcount()
    prior_sum = by_branch[TARGET].cumsum().groupby(rows.branch_id).shift()
    rows['history_observation_count'] = count
    rows['prior_consumption_mean'] = prior_sum.div(count.where(count.gt(0)))
    rows['previous_month_consumption'] = by_branch[TARGET].shift().where(by_branch.end_date.shift().eq(rows.month))
    rows = rows.merge(inputs, on=KEY, how='left', validate='1:1')
    columns = COMMON + STATIC[resource].split() + WEATHER[resource] + EXTRA[resource] + HISTORY
    required = columns[:-2]
    if rows[required].isna().any().any() or rows[required].isin(['', 'unknown']).any().any():
        raise ValueError(f'{resource}: missing required forecast inputs')
    if resource == 'gas' and not rows.heating_type.eq('own_boiler_gas').all():
        raise ValueError('Gas intervals found at an OPS without gas equipment')
    rows['split'] = np.select([rows.month.le(TRAIN_LAST), rows.month.le(VALIDATION_LAST)],
                              ['train', 'validation'], default='test')
    return rows[KEY + columns], rows[KEY + ['split', TARGET, 'unit']]


def feature_registry(columns_by_resource):
    metadata = Path(__file__).parent
    crosswalk = pd.read_csv(metadata/'xlsx_feature_crosswalk.csv', keep_default_na=False)
    groups = pd.read_csv(metadata/'training_feature_categories.csv')
    mappings = groups.merge(crosswalk[['xlsx_feature', 'field_or_rule']], on='xlsx_feature', how='left', validate='1:1')
    labels = {}
    for row in mappings.itertuples(index=False):
        if isinstance(row.field_or_rule, str) and '.' in row.field_or_rule:
            labels[row.field_or_rule.split('.')[-1]] = (row.category, row.xlsx_feature)
    labels.update({
        'month_of_year': ('Время и история', 'Месяц года'),
        'duration_days': ('Время и история', 'Календарные дни месяца'),
        'heating_days': ('Климат и отопление', 'Дни отопления за месяц'),
        'object_type': ('Здание и помещения', 'Тип объекта'),
        'planned_visitors': ('Режим работы и нагрузка', 'Плановое количество посетителей'),
        'planned_door_open_minutes_day': ('Здание и помещения', 'Плановое время открытия дверей'),
        'history_observation_count': ('Время и история', 'Число завершённых интервалов'),
        'prior_consumption_mean': ('Время и история', 'Среднее потребление ресурса за предыдущие доступные интервалы'),
        'previous_month_consumption': ('Время и история', 'Расход ресурса за предыдущий завершённый месяц'),
    })
    records = []
    for resource, columns in columns_by_resource.items():
        for field in columns:
            category, description = labels[field]
            availability = ('prior_readings' if field in HISTORY else 'location_weather' if field in WEATHER[resource]
                            else 'effective_passport' if resource == 'electricity' and field in EXTRA[resource]
                            else 'postal_calendar_or_plan' if field in COMMON[:-1] or field == 'planned_door_open_minutes_day'
                            else 'branch_passport')
            records.append((resource, field, category, description, availability, field not in HISTORY[1:]))
    return pd.DataFrame(records, columns=['resource', 'field', 'category', 'description', 'source', 'required'])


def private_labels(truth, heat_targets):
    truth = truth[['branch_id', 'month', 'oriented_gcal', 'true_gap_gcal']].copy()
    truth['month'] = pd.to_datetime(truth.month)
    require_unique(truth, KEY, 'heat peer truth')
    output = truth.merge(heat_targets[KEY + ['split', TARGET]], on=KEY, validate='1:1')
    if len(output) != len(truth) or not np.allclose(
            output.true_gap_gcal, (output[TARGET]-output.oriented_gcal).clip(lower=0), atol=2e-6):
        raise ValueError('Private heat labels are incompatible with the public archive')
    return output.drop(columns=TARGET)


def write_bundle(output, frames, manifest):
    output.parent.mkdir(parents=True, exist_ok=True)
    asset = json.dumps(manifest, ensure_ascii=False, indent=2).encode('utf-8') + b'\n'
    with TemporaryDirectory(dir=output.parent) as directory:
        path = Path(directory)/'bundle.zip'
        write_zip(path, frames, {'manifest.json': asset})
        path.replace(output)


def export(public_path, private_path, output, evaluation_output=None):
    paths = [path.resolve() for path in [public_path, private_path, output, evaluation_output] if path is not None]
    if len(set(paths)) != len(paths):
        raise ValueError('Use separate input and output paths')
    if evaluation_output and not private_path:
        raise ValueError('Evaluation output requires --private-eval')
    with ZipFile(public_path) as archive:
        source_manifest = json.loads(archive.read('manifest.json'))
    if source_manifest.get('schema_version') != '2.0-network':
        raise ValueError('Expected public network schema 2.0-network')
    public = read_archive(public_path, BUNDLE_PREFIX)
    private = read_archive(private_path) if private_path else None
    demo_ids = set(private['demo_cases'].branch_id) if private is not None else set()
    inputs = monthly_inputs(public)
    frames, stats, columns_by_resource = {}, {}, {}
    for resource in STATIC:
        features, targets = resource_data(public['resource_intervals'], inputs, resource, demo_ids)
        frames[f'{resource}/features'] = features
        frames[f'{resource}/targets'] = targets
        columns_by_resource[resource] = list(features)[len(KEY):]
        stats[resource] = {'rows': len(targets), 'branches': targets.branch_id.nunique(),
                           'unit': UNITS[resource], 'rows_by_split': targets.split.value_counts().to_dict()}
    frames['feature_catalog'] = feature_registry(columns_by_resource)
    manifest = {'schema_version': 'resource-training-1', 'source_schema': '2.0-network',
                'synthetic': source_manifest['synthetic'], 'public_source_sha256': hash_file(public_path),
                'excluded_demo_branches': len(demo_ids), 'key_columns': KEY,
                'target': TARGET, 'last_train_month': TRAIN_LAST, 'last_validation_month': VALIDATION_LAST,
                'resources': stats}
    if evaluation_output:
        labels = private_labels(private['peer_leaders'], frames['heat/targets'])
        write_bundle(evaluation_output, {'heat_peer_gap': labels}, {
            'synthetic': True, 'key_columns': KEY, 'source_training_schema': manifest['schema_version'],
            'public_source_sha256': manifest['public_source_sha256'], 'private_source_sha256': hash_file(private_path),
            'rows': len(labels), 'unit': UNITS['heat'], 'use': 'evaluation_only'})
    write_bundle(output, frames, manifest)
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Export one monthly training dataset per resource')
    parser.add_argument('public', type=Path, help='Public 2.0-network archive')
    parser.add_argument('--private-eval', type=Path, help='Private archive used to exclude demo branches')
    parser.add_argument('--evaluation-out', type=Path, help='Optional separate ZIP for heat evaluation labels')
    parser.add_argument('--out', type=Path, required=True, help='Output ZIP path')
    args = parser.parse_args()
    print(json.dumps(export(args.public, args.private_eval, args.out, args.evaluation_out), ensure_ascii=False, indent=2))

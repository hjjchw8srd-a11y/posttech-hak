import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .dictionary import dictionary
from .gas_personnel import DIRTY_FIELDS, SCHEMA, clean_inputs, corrupt_inputs, gas_equipment, personnel
from .identity import stable_uuid
from .io import DEFAULT_SEED, LEGACY, LEGACY_PREFIX, csv_bytes, hash_file, read_archive, write_json, write_zip
from .rating_inputs import pair_candidates, prepare, private_peer_truth
from .simulate import DEMO_MONTH, simulate, heat_load
from .tables import clean_dirty, create_public, make_dirty
from .verify import verify


BUNDLE_PREFIX = 'data/synthetic/energy_v2_network/public/'


def load_seed(seed, legacy, inputs):
    driver_path = inputs / f'drivers-{seed}.csv'
    return simulate(seed, legacy['branches'].sort_values('branch_id', ignore_index=True),
                    legacy['locations'].sort_values('location_id', ignore_index=True), pd.read_csv(driver_path))


def demo_cases(sim, public, frame):
    selected = sim.demo.merge(frame, on=['branch_id', 'month'], validate='1:1').set_index('scenario_role')
    result = selected[['branch_id', 'month', 'heat_gcal', 'eligible', 'variable_tariff_rub_per_unit']].reset_index()
    coefficients = {'leader': 1., 'same_conditions': 1., 'ten_percent': 1.10, 'vestibule': 1.,
                    'normal_peer_1': 1., 'normal_peer_2': 1., 'fixed_claim': 1., 'complaint': 1.}
    result['normalization_coefficient'] = result.scenario_role.map(coefficients)
    result['expected_leader_branch_id'] = np.where(result.normalization_coefficient.notna(), selected.at['leader', 'branch_id'], 'not_applicable')
    result['expected_reference_gcal'] = result.normalization_coefficient * selected.at['leader', 'heat_gcal']
    result['expected_gap_gcal'] = (result.heat_gcal-result.expected_reference_gcal).clip(lower=0).round(3)
    result['direct_bill_saving_rub'] = (result.expected_gap_gcal*result.variable_tariff_rub_per_unit).round(2)
    result['status'] = result.scenario_role.map({'underheat': 'excluded_underheat', 'rare': 'insufficient_peers',
        'fixed_claim': 'eligible_unpaid', 'complaint': 'measurement_required', 'leader': 'weather_peak_best'}).fillna('comparable')
    result['prior_month_gcal'] = result.branch_id.map(frame.loc[frame.month.eq(DEMO_MONTH-pd.offsets.MonthBegin())].set_index('branch_id').heat_gcal)
    applied = selected.loc[['vestibule']].copy()
    start = heat_load(applied, applied).iloc[0]
    multiplier = selected.at['vestibule', 'heat_gcal']/start
    for column, state in [('vestibule_saving_gcal', {'has_vestibule': True}),
                          ('vestibule_and_curtain_saving_gcal', {'has_vestibule': True, 'curtain_working': True})]:
        result[column] = np.where(result.scenario_role.eq('vestibule'),
                                  round((start-heat_load(applied, applied.assign(**state)).iloc[0])*multiplier, 6), np.nan)
    events = public['contractual_events'][['branch_id', 'month', 'confirmed_hours', 'claim_rub']]
    result = result.merge(events, on=['branch_id', 'month'], how='left', validate='1:1')
    payments = public['claim_payments'].groupby('branch_id').paid_rub.sum()
    result['paid_rub'] = result.branch_id.map(payments).fillna(0)
    return result


def export(seed, out, inputs, legacy_path, gas_personnel=False):
    out.mkdir(parents=True, exist_ok=True)
    legacy = read_archive(legacy_path, LEGACY_PREFIX)
    sim = load_seed(seed, legacy, inputs)
    extra_path = inputs / f'gas-personnel-{seed}.csv'
    extras, quality_assets, quality_truth, quality_counts = {}, {}, {}, {}
    if gas_personnel:
        drivers = pd.read_csv(extra_path)
        if len(drivers) != len(sim.branches) or drivers.isna().any().any():
            raise ValueError('Expected one complete extension driver row per branch')
        drivers.index = sim.branches.branch_id
        gas_rng, payroll_rng, raw_rng = (np.random.default_rng(s) for s in np.random.SeedSequence([seed, 21]).spawn(3))
        gas, gas_truth = gas_equipment(sim, drivers, gas_rng)
        plan, payroll, payroll_truth = personnel(sim, drivers, payroll_rng)
        extras = {'gas_equipment': gas, 'personnel_plan': plan, 'personnel_payroll': payroll}
        quality_truth = {'gas_events': gas_truth, 'personnel_events': payroll_truth}
        for resource, table in [('gas', gas), ('personnel', plan)]:
            fields = DIRTY_FIELDS[resource]
            raw_input, log = corrupt_inputs(table, fields, raw_rng)
            cleaned = clean_inputs(raw_input, fields)
            expected = table[['branch_id', 'month', *fields]].sort_values(['branch_id', 'month'], ignore_index=True)
            pd.testing.assert_frame_equal(cleaned.fillna(expected), expected, check_dtype=False)
            quality_assets[f'raw/{resource}_inputs.csv'] = csv_bytes(raw_input)
            quality_truth[f'{resource}_input_defects'] = log
            quality_truth[f'{resource}_input_expected'] = expected
            quality_counts[resource] = {'rows': len(table), 'applicable_cells': len(table) * len(fields),
                                        'inserted_defects': log.defect.value_counts().to_dict(),
                                        'remaining_missing': int(cleaned[fields].isna().sum().sum()),
                                        'events': len(quality_truth[f'{resource}_events'])}
    public = create_public(sim)
    public.update(extras)
    frame = prepare(sim, public)
    demo = demo_cases(sim, public, frame)
    clean, raw = make_dirty(public['readings'])
    recovered, journal = clean_dirty(raw)
    counts = verify(sim, public, frame, demo, clean, recovered)
    print('Integrity verified:', counts, flush=True)
    out_public = out/'heat-operations-v2-network-public.zip'
    out_private = out/'heat-operations-v2-network-private_eval.zip'
    out_raw = out/'dirty_readings.csv'
    manifest = {'schema_version': '2.0-network', 'synthetic': True, 'seed': seed,
                'period': ['2023-01-01', '2026-01-01'], 'rows': counts,
                'legacy_v1_archive_sha256': hash_file(legacy_path),
                'skill_input_sha256': hash_file(inputs/f'drivers-{seed}.csv')}
    if gas_personnel:
        manifest.update(schema_version=SCHEMA, extension_input_sha256=hash_file(extra_path))
    write_json(out/'manifest.json', manifest)
    (out/'data_dictionary.csv').write_bytes(csv_bytes(dictionary(public)))
    assets = {'manifest.json': (out/'manifest.json').read_bytes(),
              'docs/data_dictionary.csv': (out/'data_dictionary.csv').read_bytes()}
    assets.update(quality_assets)
    for name in ['xlsx_feature_crosswalk.csv']:
        source = Path(__file__).with_name(name)
        if source.exists():
            assets[f'docs/{name}'] = source.read_bytes()
    write_zip(out_public, public, assets, BUNDLE_PREFIX)
    out_raw.write_bytes(csv_bytes(raw))
    crosswalk = sim.branches[['branch_id', 'location_id']].assign(
        old_branch_id=sim.branches.branch_id, new_branch_id=sim.branches.branch_id,
        new_app_uuid=sim.branches.branch_id.map(lambda key: stable_uuid('branch', key)),
        old_zip_uuid_status='unverified_formula_unavailable', old_ds07_match='unavailable',
        old_v1_sha256=manifest['legacy_v1_archive_sha256'], new_zip_sha256=hash_file(out_public))
    (out/'branch_id_crosswalk.csv').write_bytes(csv_bytes(crosswalk))
    pairs, leaders = private_peer_truth(frame)
    private = {'demo_cases': demo, 'counterfactuals': sim.counterfactuals,
               'peer_pairs': pairs, 'peer_leaders': leaders,
               'dirty_expected': clean, 'dirty_recovered': recovered, 'dirty_journal': journal,
               'simulation_truth': frame[['branch_id', 'month', 'event_code', 'reference_load_gcal',
                   'entry_load_gcal', 'efficiency_factor', 'measurement_noise', 'capacity_factor', 'true_underheat']]}
    private.update(quality_truth)
    coverage = distributions(frame, sim)
    coverage['synthetic'] = True
    coverage['seed'] = seed
    coverage['private_peer_pairs_directed'] = len(pairs)
    coverage['private_leader_rows'] = len(leaders)
    if gas_personnel:
        coverage['gas_personnel_quality'] = quality_counts
    write_json(out/'coverage.json', coverage)
    write_zip(out_private, private, {'README.txt': b'Synthetic private validation. Keep separate from application and model inputs.\n'})
    files = [out_public, out_private, out_raw, out/'branch_id_crosswalk.csv', out/'coverage.json']
    (out/'SHA256SUMS').write_text(''.join(f'{hash_file(p)}  {p.name}\n' for p in files), encoding='ascii', newline='\n')


def distributions(frame, sim):
    active = frame.loc[~frame.demo_branch & frame.heating_days.gt(0)].copy()
    intensity = active.heat_gcal / active.heated_area_m2
    pairs = pair_candidates(active.reset_index(drop=True))
    peers = pairs.groupby('row_a').size().reindex(range(len(active)), fill_value=0)
    data = {'heating_month_intensity_gcal_per_m2': {str(q): float(intensity.quantile(q)) for q in [0, .05, .5, .95, 1]},
            'analogue_counts': {str(k): int(v) for k, v in peers.value_counts().sort_index().items()},
            'event_counts_all_regular_months': {k: int(v) for k, v in frame.loc[~frame.demo_branch].event_code.value_counts().items()},
            'observed_passport_versions': len(sim.passports), 'interventions': sim.changes.field.value_counts().to_dict(),
            'locations': len(sim.locations), 'regions': sim.locations.region_code.nunique(),
            'climate_profiles': sim.locations.climate_profile.nunique()}
    cols = ['branch_id', 'month', 'heat_gcal', 'heated_area_m2', 'active_degree_days', 'event_code', 'heating_type']
    data['intensity_extremes'] = json.loads(active.assign(intensity=intensity).loc[
        [intensity.idxmin(), intensity.idxmax()], [*cols, 'intensity']].to_json(orient='records', date_format='iso'))
    return data


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Generate and verify the synthetic postal energy network')
    parser.add_argument('--seed', type=int, default=DEFAULT_SEED)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--legacy', type=Path, default=LEGACY)
    parser.add_argument('--inputs', type=Path, default=Path(__file__).with_name('inputs'))
    parser.add_argument('--gas-personnel', action='store_true')
    args = parser.parse_args()
    export(args.seed, args.out, args.inputs, args.legacy, args.gas_personnel)

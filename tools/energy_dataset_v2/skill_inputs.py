import argparse
import os
from pathlib import Path
import subprocess
import sys

from .io import DEFAULT_SEED, write_json


def config(seed, output):
    ranges = {'envelope_draw': (0.0, 1.0), 'visitors_per_hour': (3.0, 18.0),
              'door_seconds_per_visitor': (5.0, 35.0), 'lighting_w_per_m2': (5.0, 13.0),
              'equipment_load_fraction': (0.32, 0.75), 'cleaning_l_per_m2': (0.10, 0.35)}
    return {'version': '1.0', 'locale': 'ru_RU', 'records': 2000, 'seed': seed,
            'output': {'format': 'csv', 'path': str(output)},
            'fields': [{'name': name, 'type': 'number_float',
                        'params': {'min': low, 'max': high, 'precision': 5}}
                       for name, (low, high) in ranges.items()]}


def run(output, skill, seeds):
    output.mkdir(parents=True, exist_ok=True)
    for seed in seeds:
        config_path = output / f'config-{seed}.json'
        write_json(config_path, config(seed, f'drivers-{seed}.csv'))
        command = [sys.executable, str(skill.resolve() / 'scripts/generate_data.py'),
                   '--config', config_path.name]
        for args in (['--validate-only'], []):
            result = subprocess.run(command + args, cwd=output, capture_output=True,
                                    encoding='utf-8', errors='replace',
                                    env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
            if result.returncode:
                raise RuntimeError(result.stderr or result.stdout)
            print(f'skill seed={seed}: {"validated" if args else "generated"}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skill', type=Path,
                        default=Path.home() / '.codex/skills/lifelike-synthetic-data-generator')
    parser.add_argument('--out', type=Path, default=Path(__file__).with_name('inputs'))
    parser.add_argument('--seeds', nargs='+', type=int, default=[DEFAULT_SEED])
    args = parser.parse_args()
    run(args.out, args.skill, args.seeds)

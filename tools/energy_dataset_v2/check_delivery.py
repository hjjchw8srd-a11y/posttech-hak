import argparse
import csv
from io import TextIOWrapper
import json
from pathlib import Path
from zipfile import ZipFile

from .generate import BUNDLE_PREFIX
from .gas_personnel import DIRTY_FIELDS, NEW_KEYS, SCHEMA
from .io import hash_file
from .verify import KEYS, PRIVATE_FIELDS


def check_delivery(folder):
    index = dict(line.split('  ')[::-1] for line in (folder/'SHA256SUMS').read_text(encoding='ascii').splitlines())
    for name, digest in index.items():
        assert Path(name).name == name and hash_file(folder/name) == digest, name
    public = folder/'heat-operations-v2-network-public.zip'
    with ZipFile(public) as archive:
        members = {Path(name).stem: name for name in archive.namelist() if name.startswith(BUNDLE_PREFIX)}
        manifest = json.loads(archive.read('manifest.json'))
        extended = manifest['schema_version'] == SCHEMA
        assert manifest['synthetic'] and set(members) == set(KEYS | NEW_KEYS if extended else KEYS)
        if extended:
            assert {f'raw/{resource}_inputs.csv' for resource in DIRTY_FIELDS}.issubset(archive.namelist())
        with TextIOWrapper(archive.open('docs/data_dictionary.csv'), encoding='utf-8') as stream:
            schema = {(row['table'], row['field']) for row in csv.DictReader(stream)}
        for name, path in members.items():
            with TextIOWrapper(archive.open(path), encoding='utf-8', newline='') as stream:
                reader = csv.reader(stream)
                header = next(reader)
                assert not (set(header) & PRIVATE_FIELDS), name
                assert {field for table, field in schema if table == name} == set(header), name
                assert sum(1 for _ in reader) == manifest['rows'][name], name
    private = folder/'heat-operations-v2-network-private_eval.zip'
    with ZipFile(private) as archive:
        assert archive.testzip() is None
        assert {'demo_cases.csv', 'simulation_truth.csv', 'counterfactuals.csv', 'dirty_journal.csv',
                'peer_pairs.csv', 'peer_leaders.csv'}.issubset(archive.namelist())
        if extended:
            assert {f'{resource}_{table}.csv' for resource in DIRTY_FIELDS
                    for table in ('events', 'input_defects', 'input_expected')}.issubset(archive.namelist())
    return index


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Check archives on disk, dictionary, public isolation and SHA-256')
    parser.add_argument('folder', type=Path)
    parser.add_argument('--compare', type=Path)
    args = parser.parse_args()
    result = check_delivery(args.folder)
    if args.compare:
        assert result == check_delivery(args.compare), 'Repeated build differs'
    print(f'Checked {len(result)} SHA-256 entries and public tables'
          + ('; repeated build is byte-identical' if args.compare else ''))

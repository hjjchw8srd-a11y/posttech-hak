from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
import json

import pandas as pd


ROOT = Path(__file__).resolve().parents[2]
LEGACY = ROOT / 'data/synthetic/leaderboard-demo.zip'
DEFAULT_SEED = 20261128
LEGACY_PREFIX = 'data/synthetic/energy_v1/public/'


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + '\n',
                    encoding='utf-8', newline='\n')


def csv_bytes(frame):
    return frame.to_csv(index=False, lineterminator='\n', float_format='%.6f').encode('utf-8')


def write_zip(path, frames, assets=None, prefix=''):
    with ZipFile(path, 'w') as archive:
        for name, content in sorted((assets or {}).items()):
            entry(archive, name, content)
        for name, frame in sorted(frames.items()):
            entry(archive, f'{prefix}{name}.csv', csv_bytes(frame))


def entry(archive, name, content):
    info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    archive.writestr(info, content, compress_type=ZIP_DEFLATED, compresslevel=6)


def read_archive(path, prefix=''):
    with ZipFile(path) as archive:
        return {Path(name).stem: pd.read_csv(archive.open(name), keep_default_na=False,
                                            low_memory=False)
                for name in archive.namelist() if name.startswith(prefix) and name.endswith('.csv')}


def hash_file(path):
    with path.open('rb') as stream:
        from hashlib import file_digest
        return file_digest(stream, sha256).hexdigest()

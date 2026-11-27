import argparse
import csv
import hashlib
import sys
from io import TextIOWrapper
from pathlib import Path
from zipfile import ZipFile

from app.domain.forecasts import source_uuid
from app.storage.forecast_codec import PUBLIC_ROOT


def identities(path: Path) -> tuple[str, dict[str, tuple[str, str]]]:
    with ZipFile(path) as archive, archive.open(PUBLIC_ROOT + "branches.csv") as stream:
        branches = {
            row["branch_id"]: (row["location_id"], row["synthetic_address"])
            for row in csv.DictReader(TextIOWrapper(stream, encoding="utf-8", newline=""))
        }
    return hashlib.sha256(path.read_bytes()).hexdigest(), branches


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("previous", type=Path)
    parser.add_argument("current", type=Path)
    args = parser.parse_args()
    old_digest, old = identities(args.previous)
    new_digest, new = identities(args.current)
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("source_id", "previous_uuid", "current_uuid", "status"))
    for key in sorted(old.keys() | new.keys()):
        matched = key in old and old[key] == new.get(key)
        status = (
            "matched"
            if matched
            else (
                "identity_changed"
                if key in old and key in new
                else "added"
                if key in new
                else "removed"
            )
        )
        writer.writerow(
            (
                key,
                source_uuid(old_digest, "branch", key) if key in old else "",
                source_uuid(new_digest, "branch", key) if matched or status == "added" else "",
                status,
            )
        )


if __name__ == "__main__":
    main()

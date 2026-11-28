import argparse
import hashlib
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from tools.energy_dataset_v2.generate import _pack_zip_deterministic
from tools.energy_dataset_v2.raw_import import digest_frame, read_table
from tools.energy_dataset_v2.validate import validate_dataset_v2


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def release(dataset: Path, results: Path, destination: Path) -> dict:
    destination.mkdir(parents=True, exist_ok=True)
    post_validation = {}
    for case in ["C_native", "D_knn", "D_group"]:
        with TemporaryDirectory(prefix="postcode-v2-post-") as temporary:
            root = Path(temporary)
            shutil.copytree(results / "v2_cleaning" / case, root / "public")
            validation = validate_dataset_v2(root)
            post_validation[case] = {"passed": validation.passed, "violations": validation.total_violations}
            if not validation.passed:
                raise ValueError(f"Post-cleaning validation failed: {case}/{validation.violation_samples}")
    for path in (dataset / "public").glob("*.csv"):
        if digest_frame(read_table(path), path.stem) != digest_frame(read_table(results / "v2_cleaning/C_native" / path.name), path.stem):
            raise ValueError(f"Non-reversible corruption: {path.name}")
    benchmark = json.loads((results / "v2_benchmark/benchmark.json").read_text(encoding="utf-8"))
    independent = json.loads((results / "v2_independent/independent.json").read_text(encoding="utf-8"))
    if not benchmark["acceptance_passed"] or not independent["acceptance_passed"]:
        raise ValueError("Quality acceptance gate failed")
    archive = dataset / "heat-operations-v2.zip"
    _pack_zip_deterministic(dataset, archive)
    manifest_path = dataset / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.update(archive_sha256=sha256(archive), archive_bytes=archive.stat().st_size)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    entries = []
    for section in ["public", "raw_import", "evaluation"]:
        entries.extend((path, "dataset/" + path.relative_to(dataset).as_posix()) for path in sorted((dataset / section).rglob("*")) if path.is_file())
    entries.extend((path, "dataset/" + path.name) for path in sorted(dataset.iterdir()) if path.is_file() and path.suffix != ".zip")
    for case in ["C_native", "D_knn", "D_group", "D_native"]:
        root = results / "v2_cleaning" / case
        entries.extend((path, "cleaned/" + case + "/" + path.name) for path in sorted(root.iterdir()) if path.is_file())
    root = results / "v2_benchmark"
    entries.extend((path, "evaluation_results/" + path.relative_to(root).as_posix()) for path in sorted(root.rglob("*")) if path.is_file())
    entries.append((results / "v2_independent/independent.json", "evaluation_results/independent.json"))
    project = Path(__file__).resolve().parents[2]
    for package in ["tools/energy_dataset", "tools/energy_dataset_v2"]:
        entries.extend((path, "code/" + path.relative_to(project).as_posix()) for path in sorted((project / package).glob("*.py")))
    for name in ["benchmark_v2.py", "heat_features_v2.py", "heat_norm_v2.py", "heat_peers_v2.py", "heat_comfort_v2.py", "evaluate_v2_independent.py", "evaluate_v2_alerts.py", "requirements-dataset-v2.txt"]:
        entries.append((project / name, "code/" + name))
    if (project / "docs/DATASET_V2_USAGE.md").exists():
        entries.append((project / "docs/DATASET_V2_USAGE.md", "README.md"))
    report = {
        "dataset_version": "energy_v2", "is_synthetic": True,
        "seed": manifest["seed"], "corruption_seed": 20260406, "independent_seed": 20260407,
        "post_validation": post_validation, "acceptance_passed": True,
        "files": {name: {"sha256": sha256(path), "bytes": path.stat().st_size} for path, name in entries},
    }
    bundle = destination / "energy-v2-complete.zip"
    with ZipFile(bundle, "w", ZIP_DEFLATED) as archive_file:
        for path, name in entries:
            info = ZipInfo(name, (2026, 4, 5, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive_file.writestr(info, path.read_bytes())
        info = ZipInfo("release_manifest.json", (2026, 4, 5, 0, 0, 0))
        archive_file.writestr(info, json.dumps(report, ensure_ascii=False, indent=2))
    report["artifact"] = {"filename": bundle.name, "bytes": bundle.stat().st_size, "sha256": sha256(bundle)}
    (destination / "release_manifest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"artifact": report["artifact"], "post_validation": post_validation}, ensure_ascii=False))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, default=Path("data/synthetic/energy_v2"))
    parser.add_argument("--results", type=Path, default=Path("heat_results"))
    parser.add_argument("--destination", type=Path, default=Path("outputs/energy-v2"))
    args = parser.parse_args()
    release(args.dataset, args.results, args.destination)

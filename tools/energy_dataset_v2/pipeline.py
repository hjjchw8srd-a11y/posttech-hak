import argparse
from pathlib import Path

from benchmark_v2 import run
from evaluate_v2_alerts import evaluate as evaluate_alerts
from evaluate_v2_independent import evaluate as evaluate_independent
from tools.energy_dataset_v2.cleaning import clean
from tools.energy_dataset_v2.generate import generate_dataset_v2
from tools.energy_dataset_v2.raw_import import generate_raw
from tools.energy_dataset_v2.release import release


def execute(workspace: Path) -> None:
    dataset = workspace / "data/synthetic/energy_v2"
    results = workspace / "heat_results"
    generate_dataset_v2(seed=20260405, output_dir=dataset)
    generate_raw(dataset, seed=20260406)
    for case, strategy in [("C", "native"), ("D", "knn"), ("D", "group"), ("D", "native")]:
        clean(dataset / "raw_import" / case, results / "v2_cleaning" / (case + "_" + strategy), strategy)
    run(dataset, results / "v2_cleaning", results / "v2_benchmark")
    evaluate_alerts(dataset, results / "v2_benchmark")
    independent = workspace / "data/synthetic/energy_v2_independent"
    generate_dataset_v2(seed=20260407, output_dir=independent)
    evaluate_independent(independent, results / "v2_benchmark", results / "v2_independent")
    release(dataset, results, workspace / "outputs/energy-v2")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, default=Path("."))
    execute(parser.parse_args().workspace.resolve())

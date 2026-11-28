import json
from pathlib import Path

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd

from heat_features_v2 import A_FEATURES, B_FEATURES, CORE_FEATURES, HISTORY_FEATURES


class HeatModelV2:
    def __init__(self, family: str, rounds: int = 250, leaves: int = 15):
        self.family = family
        self.rounds = rounds
        self.leaves = leaves
        self.features = A_FEATURES if family == "A" else CORE_FEATURES if family in {"core", "core_residual"} else A_FEATURES + B_FEATURES
        if family == "core_residual":
            self.features = self.features + ["heating_load_index", "passport_heat_reference_gcal"]
        self.features = list(dict.fromkeys(self.features))
        self.categories = {}
        self.models = {}

    def matrix(self, frame: pd.DataFrame, history: bool, fitting: bool = False) -> pd.DataFrame:
        fields = self.features + (HISTORY_FEATURES if history else [])
        if self.family == "core_residual" and history:
            fields = fields + ["physical_heat_reference_gcal"]
        matrix = frame[fields].copy()
        for field in fields:
            if fitting and not pd.api.types.is_numeric_dtype(matrix[field]):
                self.categories[field] = sorted(set(matrix[field].astype(str)) - {""})
            if field in self.categories:
                matrix[field] = pd.Categorical(matrix[field].replace("", "unknown"), categories=self.categories[field])
            else:
                matrix[field] = pd.to_numeric(matrix[field], errors="coerce")
        return matrix

    def fit(self, frame: pd.DataFrame) -> "HeatModelV2":
        training = frame[frame.is_admissible & ~frame.is_holdout & frame.end_date.le("2024-01-01")]
        if training.empty:
            raise ValueError("No training intervals")
        self.matrix(training, False, fitting=True)
        for name, with_history in [("cold", False), ("history", True)]:
            sample = training[training.past_intensity.notna()] if with_history else training
            if sample.empty:
                raise ValueError("No history training intervals")
            model = lgb.LGBMRegressor(
                n_estimators=self.rounds, num_leaves=self.leaves, max_depth=-1,
                learning_rate=0.04, min_child_samples=30, reg_lambda=1.0,
                random_state=20260405, n_jobs=2, verbosity=-1, deterministic=True,
                force_col_wise=True,
            )
            scale = sample.heated_area_m2 * sample.duration_days / 3000
            baseline = sample.physical_heat_reference_gcal if with_history else sample.passport_heat_reference_gcal
            response = (sample.actual - baseline) / scale if self.family == "core_residual" else sample.actual / scale
            model.fit(self.matrix(sample, with_history), response)
            self.models[name] = model
        return self

    def predict(self, frame: pd.DataFrame, force_cold: bool = False) -> np.ndarray:
        predictions = np.zeros(len(frame))
        has_history = frame.past_intensity.notna().to_numpy() & (not force_cold)
        for name, selector in [("cold", ~has_history), ("history", has_history)]:
            if selector.any():
                sample = frame.iloc[np.flatnonzero(selector)]
                scale = sample.heated_area_m2.to_numpy() * sample.duration_days.to_numpy() / 3000
                predicted = self.models[name].predict(self.matrix(sample, name == "history")) * scale
                if self.family == "core_residual":
                    predicted += sample.physical_heat_reference_gcal.to_numpy() if name == "history" else sample.passport_heat_reference_gcal.to_numpy()
                predictions[selector] = np.maximum(0, predicted)
        if not np.isfinite(predictions).all():
            raise ValueError("Non-finite prediction")
        return predictions

    def save(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, directory / "model.joblib")
        (directory / "model.json").write_text(json.dumps({"family": self.family, "features": self.features, "rounds": self.rounds, "leaves": self.leaves, "train_end": "2024-01-01"}, indent=2), encoding="utf-8")

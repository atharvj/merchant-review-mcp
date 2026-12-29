"""Offline scoring of an operator-supplied, complete prediction set; no model calls."""

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictStr

ROOT = Path(__file__).resolve().parents[1]
EVALUATION_DIR = ROOT / "evaluation"


class Prediction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    review_id: StrictStr
    sentiment: Literal["negative", "positive"]
    confidence: StrictFloat = Field(ge=0, le=1, allow_inf_nan=False)
    evidence: StrictStr = Field(min_length=1, max_length=500)


class PredictionRun(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    sample_id: StrictStr
    run_id: StrictStr = Field(min_length=1, max_length=100)
    model_description: StrictStr = Field(min_length=1, max_length=300)
    predictions: list[Prediction] = Field(min_length=1)


def read_json(path):
    # Reject duplicate JSON keys, rather than silently overwriting a prediction.
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate JSON key: {key}")
            result[key] = value
        return result
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique)


def metrics(truth: dict[str, str], predicted: dict[str, str]) -> dict:
    """Both classes reported; matrix rows=actual, columns=predicted. Undefined ratios=0."""
    classes = ["negative", "positive"]
    if not truth or set(truth) != set(predicted):
        raise ValueError("Predictions must match every ground-truth review ID exactly.")
    if any(label not in classes for label in [*truth.values(), *predicted.values()]):
        raise ValueError("Only positive and negative labels are supported.")
    matrix = [[sum(truth[i] == actual and predicted[i] == guess for i in truth)
               for guess in classes] for actual in classes]
    per_class = {}
    for index, name in enumerate(classes):
        tp = matrix[index][index]
        fp = sum(row[index] for row in matrix) - tp
        fn = sum(matrix[index]) - tp
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        per_class[name] = {
            "precision": precision, "recall": recall,
            "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
            "support": sum(matrix[index]),
        }
    return {
        "count": len(truth),
        "accuracy": sum(matrix[i][i] for i in range(2)) / len(truth),
        "per_class": per_class,
        "macro_average": {key: sum(per_class[c][key] for c in classes) / 2
                          for key in ("precision", "recall", "f1")},
        "confusion_matrix": {"row_labels_actual": classes, "column_labels_predicted": classes, "counts": matrix},
        "zero_division_policy": "Undefined precision/recall/F1 are 0.0.",
    }


def score(run: PredictionRun, directory=EVALUATION_DIR):
    sample = read_json(Path(directory) / "sample.json")
    ground = read_json(Path(directory) / "ground_truth.json")
    # Verify committed inputs against the reproducible source, including labels.
    from evaluation.prepare_sentiment_fixture import build_sample, load_rows, verify_source
    verify_source()
    expected_sample, expected_ground = build_sample(load_rows())
    if sample != expected_sample or ground != expected_ground:
        raise ValueError("Evaluation files differ from the pinned, reproducible sample; regenerate them.")
    if run.sample_id != sample["sample_id"] or ground["sample_id"] != sample["sample_id"]:
        raise ValueError("Wrong sample_id; predictions belong to a different evaluation sample.")
    ids = [prediction.review_id for prediction in run.predictions]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate review IDs in predictions.")
    expected = {r["review_id"] for r in sample["reviews"]}
    missing, unknown = expected - set(ids), set(ids) - expected
    if missing or unknown:
        raise ValueError(f"Review ID mismatch: missing={sorted(missing)}, unknown={sorted(unknown)}")
    predicted = {p.review_id: p.sentiment for p in run.predictions}
    truth = {row["review_id"]: row["label"] for row in ground["labels"]}
    return metrics(truth, predicted)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions", type=Path, help="Actual ChatGPT Work predictions JSON; no generated predictions.")
    parser.add_argument("--output", type=Path, required=True, help="New report file (will not overwrite an existing run).")
    args = parser.parse_args()
    try:
        run = PredictionRun.model_validate(read_json(args.predictions))
        results = score(run)
        report = {
            "sample_id": run.sample_id, "run_id": run.run_id,
            "model_description": run.model_description,
            "prediction_sha256": hashlib.sha256(args.predictions.read_bytes()).hexdigest(),
            "scored_at_utc": datetime.now(timezone.utc).isoformat(),
            "metrics": results,
            "note": "Operator-supplied predictions, not independently authenticated as AI output. "
                    "Historical binary benchmark; not merchant risk, live Yelp, or general sentiment accuracy.",
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as file:
            json.dump(report, file, indent=2, allow_nan=False)
            file.write("\n")
    except (ValueError, OSError) as error:
        parser.exit(1, f"No evaluation report produced: {error}\n")
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()

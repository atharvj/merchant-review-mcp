"""Regenerate the schemas and public, offline API examples."""

import json
from pathlib import Path

from .contract import ReviewRequest, Run
from .samples import CASES, example


def artifacts():
    for name, model in [("request", ReviewRequest), ("run", Run)]:
        schema = {"$schema": "https://json-schema.org/draft/2020-12/schema", **model.model_json_schema()}
        yield f"{name}.schema.json", (json.dumps(schema, indent=2) + "\n").encode()
    for case_id, request in CASES.items():
        run, _ = example(request)
        yield f"{case_id}.request.json", (request.model_dump_json(indent=2) + "\n").encode()
        yield f"{case_id}.json", (run.model_dump_json(indent=2) + "\n").encode()


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1] / "examples" / "reviews"
    for name, data in artifacts():
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(data)

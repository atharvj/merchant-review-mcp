"""Live specialist audit only. Subjects selected for known coverage, never part of the URL holdout."""

import argparse
import asyncio
import csv
import json
import os
from pathlib import Path
from types import SimpleNamespace

from investigation.resources import Limits, browser
from reviews.interpret import interpret
from reviews.open_data import lookup, place
from reviews.report import aggregate, deduplicate


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", type=int, nargs="+")
    args = parser.parse_args()
    os.umask(0o077)
    folder = Path("evaluation/runs/coverage")
    folder.mkdir(parents=True, exist_ok=True)
    async with browser(Limits()) as ctx:
        for i, (name, x, y) in enumerate(
            list(csv.reader(Path(__file__).with_name("coverage.csv").open()))[1:], 1
        ):
            if args.only and i not in args.only:
                continue
            subject = place(name, float(x), float(y)) if x else "https://" + name
            task = SimpleNamespace(attempts=[], images={}, records=[], evidence={})
            await lookup(ctx, task, subject)
            a = task.attempts[0]
            deduplicate(task.records, task.evidence)
            for record in task.records:
                if record.status == "included":
                    await interpret(record)
            summary, section = aggregate(task.records, task.evidence)
            data = dict(
                subject=subject,
                attempt=a.model_dump(mode="json"),
                summary=summary.model_dump(mode="json"),
                records=[r.model_dump(mode="json") for r in task.records],
                evidence={k: e.model_dump(mode="json") for k, e in task.evidence.items()},
            )
            (folder / f"{i:02}.json").write_text(json.dumps(data))
            for k, b in task.images.items():
                (folder / f"{i:02}-{k}.png").write_bytes(b)
            print(i, a.status, a.located, summary.unique, flush=True)
            if a.status in ("provider-http-429", "provider-http-403", "provider-http-401"):
                break
            await asyncio.sleep(1)


if __name__ == "__main__":
    asyncio.run(main())

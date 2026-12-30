"""Repeatable local, synthetic timings. No model, provider, real merchant or persistent user data."""

import asyncio
import json
import os
import platform
import resource
import subprocess
import sys
import tempfile
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from investigation.agent import Agent, create
from investigation.schema import replay
from review_api.service import ReviewService
from review_api.storage import Filters, SQLite


def elapsed(start):
    return round(perf_counter() - start, 4)


async def measure(root):
    result = {}
    begin = perf_counter()
    store = SQLite(root)
    service = ReviewService(store=store)
    service.master_enabled = True
    result["open_seconds"] = elapsed(begin)

    async def one():
        start = perf_counter()
        run = service.start_master(replay("refunds"))
        await service.master_tasks[str(run.run_id)]
        duration = elapsed(start)
        assert run.status == "completed"
        originals = service.images[str(run.run_id)]
        assert all(sha256(originals[k]).hexdigest() == e.sha256 for k, e in run.result.evidence.items())
        return dict(
            seconds=duration,
            lanes=run.result.usage.specialist_seconds,
            images=len(originals),
            bytes=sum(map(len, originals.values())),
            unique_bytes=sum(map(len, set(originals.values()))),
            duplicates_excluded=run.result.reviews.summary.excluded_duplicates,
        )

    try:
        result["first"] = await one()
        result["warm"] = [await one() for _ in range(2)]
        begin = perf_counter()
        result["pair"] = await asyncio.gather(one(), one())
        result["pair_seconds"] = elapsed(begin)
        begin = perf_counter()
        timeout, _ = await Agent(replay("consistent"), timeout=0.001).investigate()
        assert timeout.status == "failed" and all(v.state == "timeout" for v in timeout.progress.values())
        result["deadline_cleanup_seconds"] = elapsed(begin)
        active = service.start_master(replay("consistent"))
        await asyncio.sleep(0.1)
        begin = perf_counter()
        await service.cancel(str(active.run_id))
        assert active.status == "cancelled"
        result["cancel_seconds"] = elapsed(begin)
        pending = create(replay("consistent"))
        store.reserve(pending, None)
    finally:
        store.close()
    begin = perf_counter()
    db = SQLite(root)
    try:
        assert db.get(str(pending.run_id)).error == "interrupted"
        verified = 0
        for item in db.list(Filters(status="completed")).items:
            rid = str(item.run_id)
            run = db.get(rid)
            if run.result:
                for eid, e in run.result.evidence.items():
                    assert sha256(db.image(rid, eid)).hexdigest() == e.sha256
                    verified += 1
        assert verified == 5 * result["first"]["images"]
        result["reopened_images_checked"] = verified
        result["recovery_and_checks_seconds"] = elapsed(begin)
        result["db_bytes"] = (Path(root) / "local/reports.sqlite3").stat().st_size
    finally:
        db.close()
    return result


def main():
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    with (
        tempfile.TemporaryDirectory() as root,
        patch.dict(os.environ, {"INVESTIGATION_MODEL": "", "WEBSITE_LOCAL_MODEL": ""}),
    ):
        result = asyncio.run(measure(root))
    result.update(
        tested_commit=commit,
        python=platform.python_version(),
        playwright=version("playwright"),
        system=platform.system(),
        machine=platform.machine(),
        provider_cost_usd=0,
        python_peak_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        * (1 if sys.platform == "darwin" else 1024),
    )
    folder = Path("evaluation/runs")
    folder.mkdir(exist_ok=True)
    (folder / "performance.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result)


if __name__ == "__main__":
    main()

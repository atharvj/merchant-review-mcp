"""Run frozen URL cases. Originals and logs stay outside version control."""

import argparse
import asyncio
import csv
import json
import os
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from investigation.__main__ import save
from investigation.agent import Agent
from investigation.schema import UrlInput
from website import public
from website.urls import site

ROOT = Path(__file__).parent
with (ROOT / "live_targets.csv").open() as f:
    TARGETS = list(csv.DictReader(f))


async def evaluate(indices, label, search=True):
    out = ROOT / "runs" / label
    out.mkdir(parents=True, exist_ok=True)
    for i in indices:
        row = TARGETS[i - 1]
        log = out / f"{i:02}.json"
        if log.exists():
            raise FileExistsError("Use a fresh label")
        print(i, row["merchant"], flush=True)
        # A lead cannot quietly consume a reserved merchant before its turn.
        excluded = tuple(site(r["url"]) for r in TARGETS if r != row)
        start = monotonic()
        with patch.object(public, "EXCLUDED", public.EXCLUDED + excluded):
            agent = Agent(UrlInput(url=row["url"], search=search).expand())
            run, images = await agent.investigate()
        elapsed = round(monotonic() - start, 2)
        d = save(run, images)
        log.write_text(
            json.dumps(
                dict(
                    directory=str(d),
                    seconds=elapsed,
                    requests=agent.nav.requests,
                    assets=agent.nav.assets,
                    dynamic=len(agent.nav.dynamic),
                    name=agent.nav.name,
                )
            )
        )
        print(run.status, run.error or "", elapsed, len(images), d, flush=True)
        for k, v in run.progress.items():
            print(k, v.state, v.detail[:90], flush=True)
        if run.result:
            r = run.result
            if r.website:
                print([v.purpose + "=" + v.outcome for v in r.website.visits])
            if r.pricing:
                print(
                    [
                        (
                            p.merchant.product.name[:64],
                            str(p.merchant.price),
                            p.merchant.currency,
                            p.merchant.issues,
                            len(p.candidates),
                            p.metrics.sellers,
                        )
                        for p in r.pricing.products
                    ],
                    r.pricing.gaps[:2],
                )
            if r.reviews:
                print("reviews", r.reviews.reviews.written_count, [a.status for a in r.reviews.attempts])
        print("", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--no-search", action="store_true")
    p.add_argument("label")
    p.add_argument("indices", type=int, nargs="+", choices=range(1, len(TARGETS) + 1))
    a = p.parse_args()
    if not a.label.replace("-", "").isalnum() or os.environ.get("K_SERVICE"):
        p.error("Use a simple label and a local environment")
    asyncio.run(evaluate(a.indices, a.label, not a.no_search))

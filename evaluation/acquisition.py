"""One run per registered URL. No preparatory network requests or supplied competitors."""

import argparse
import asyncio
import csv
import json
import os
from pathlib import Path

from investigation.__main__ import save
from investigation.agent import Agent
from investigation.resources import Limits, browser
from investigation.schema import UrlInput


async def run(index, label, url, group, d):
    agent = Agent(UrlInput(url=url).expand())
    if group in ("unseen", "development", "second", "validation"):
        run, images = await agent.investigate()
        folder = save(run, images)
        row = dict(
            directory=str(folder),
            status=run.status,
            notes=agent.discovery.trace,
            checks=agent.nav.requests,
            cache=len(agent.nav.cache),
            seconds=agent.usage.seconds,
        )
    else:
        agent.products = [url]
        async with browser(Limits(), agent.nav) as ctx:
            await agent.step("pricing", ctx)
        p = agent.outputs.get("pricing")
        for k, b in agent.images.items():
            (d / f"{index:02}-{k}.png").write_bytes(b)
        row = dict(
            status=agent.run.progress["pricing"].state,
            notes=agent.discovery.trace,
            checks=agent.nav.requests,
            seconds=agent.usage.specialist_seconds["pricing"],
            pricing=p.model_dump(mode="json") if p else None,
        )
    (d / f"{index:02}.json").write_text(json.dumps(row))
    print(index, label, row["status"], row["seconds"], flush=True)


async def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "group",
        choices=[
            "quotes",
            "product",
            "unseen",
            "development",
            "retailer",
            "second",
            "regional",
            "validation",
        ],
    )
    p.add_argument("--only", nargs="+", type=int)
    args = p.parse_args()
    if os.getenv("PRICING_SEARCH") or os.getenv("INVESTIGATION_MODEL"):
        p.error("Use the public defaults without credentials or model overrides")
    os.umask(0o077)
    d = Path("evaluation/runs") / args.group
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    with Path(__file__).with_suffix(".csv").open() as f:
        cases = list(csv.reader(f))[1:]
    for i, (group, label, url) in enumerate(cases, 1):
        if group != args.group or (args.only and i not in args.only):
            continue
        if (d / f"{i:02}.json").exists():
            raise FileExistsError("Archive the earlier run before repeating this target")
        await run(i, label, url, group, d)
        await asyncio.sleep(2)


if __name__ == "__main__":
    asyncio.run(main())

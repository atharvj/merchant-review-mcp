"""Run one investigation and keep the report together with its original PNGs."""

import argparse
import asyncio
from pathlib import Path

from pydantic import ValidationError

from .agent import Investigation, investigate, synthetic
from .fixtures import CASES


def save(report, images):
    directory = Path("screenshots") / "website" / str(report.run_id)
    directory.mkdir(parents=True, mode=0o700)
    for key, data in images.items():
        (directory / f"{key}.png").write_bytes(data)
    path = directory / "report.json"
    path.write_text(report.model_dump_json(indent=2) + "\n")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--replay", choices=CASES)
    mode.add_argument("--live", action="store_true")
    parser.add_argument("--merchant")
    parser.add_argument("--url")
    args = parser.parse_args()
    if args.replay and (args.merchant or args.url):
        parser.error("Replay uses a fixed synthetic identity")
    try:
        request = synthetic(args.replay) if args.replay else Investigation(
            mode="live", merchant_name=args.merchant, storefront_url=args.url,
        )
    except ValidationError:
        parser.error("Provide --merchant and a public HTTPS --url without parameters or credentials")
    report, images = asyncio.run(investigate(request))
    print(request.mode, report.reasoning, report.website.coverage, report.handoff, report.comparison.outcome)
    for finding in report.findings:
        print(f"{finding.evidence_id} {finding.side} {finding.field}: {finding.value}")
    for gap in report.gaps:
        print("Gap:", gap)
    print(save(report, images))


if __name__ == "__main__":
    main()

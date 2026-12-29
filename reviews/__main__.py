"""Run an independent review investigation and save local originals."""

import argparse
import asyncio
from pathlib import Path

from pydantic import ValidationError

from .agent import investigate
from .schema import Request, synthetic


def save(report, images):
    folder = Path("screenshots/reviews") / str(report.run_id)
    folder.mkdir(parents=True, mode=0o700)
    for key, data in images.items():
        suffix = ".png" if report.evidence[key].mime == "image/png" else ".jpg"
        (folder / (key + suffix)).write_bytes(data)
    (folder / "report.json").write_text(report.model_dump_json(indent=2) + "\n")
    return folder


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--replay")
    for name in ("manual", "automatic", "images"):
        modes.add_argument("--" + name, action="store_true")
    for name in ("url", "merchant", "location", "address", "category", "product", "seller-id"):
        parser.add_argument("--" + name)
    parser.add_argument("--review-url", action="append", default=[])
    parser.add_argument("--screenshot-id", action="append", default=[])
    args = parser.parse_args()
    try:
        if args.replay:
            if any(v for k, v in vars(args).items() if k != "replay"):
                parser.error("Replays use only the fixture identity.")
            req = synthetic(args.replay)
        else:
            req = Request(
                mode="automatic" if args.automatic else "manual" if args.manual else "images",
                merchant_name=args.merchant,
                storefront_url=args.url,
                location=args.location,
                category=args.category,
                product=args.product,
                seller_id=args.seller_id,
                address=args.address,
                review_urls=args.review_url,
                screenshot_ids=args.screenshot_id,
            )
    except ValidationError:
        parser.error("Check the mode, identity, HTTPS addresses or case name.")
    report, images = asyncio.run(investigate(req))
    for row in report.attempts:
        print(
            row.via,
            row.status,
            row.identity,
            row.signals,
            row.located,
            "located",
            row.incomplete,
            "incomplete",
        )
    print(report.summary.unique, "unique reviews", report.summary.category_counts)
    print("Gaps", report.gaps)
    print(save(report, images))


if __name__ == "__main__":
    main()

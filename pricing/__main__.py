"""Run an independent price investigation."""

import argparse
import asyncio
from decimal import Decimal
from pathlib import Path

from pydantic import ValidationError

from .agent import PriceRequest, investigate, synthetic
from .fixtures import CASES


def save(report, images):
    folder = Path("screenshots") / "pricing" / str(report.run_id)
    folder.mkdir(parents=True, mode=0o700)
    for key, data in images.items():
        (folder / f"{key}.png").write_bytes(data)
    (folder / "report.json").write_text(report.model_dump_json(indent=2) + "\n")
    return folder


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--replay", choices=CASES)
    mode.add_argument("--automatic", action="store_true")
    mode.add_argument("--manual", action="store_true")
    parser.add_argument("--merchant")
    parser.add_argument("--url")
    parser.add_argument("--product", action="append", default=[])
    parser.add_argument("--competitor", action="append", default=[])
    parser.add_argument("--threshold", type=Decimal, default=Decimal("25"))
    args = parser.parse_args()
    if args.replay and (args.merchant or args.url or args.product or args.competitor):
        parser.error("Replay uses fixed synthetic inputs")
    try:
        request = synthetic(args.replay, args.threshold) if args.replay else PriceRequest(
            mode="manual" if args.manual else "automatic", merchant_name=args.merchant, storefront_url=args.url,
            product_urls=args.product, competitor_urls=args.competitor, threshold_percent=args.threshold,
        )
    except ValidationError:
        parser.error("Check the mode, merchant name, threshold and public HTTPS URLs.")
    report, images = asyncio.run(investigate(request))
    print(request.mode, report.selection)
    for row in report.products:
        print(row.merchant.product.name, row.merchant.currency, row.merchant.price, row.merchant.source)
        print("Browser", row.metrics)
        if row.api_only:
            print("API quotes only", row.api_only)
        for c in row.candidates:
            print(c.listing.origin, c.listing.seller, c.listing.price, c.status, c.reason)
    print(report.funnel)
    for url in report.pending_urls:
        print("Awaiting operator review", url)
    print(report.gaps, len(report.searches), "queries", len(report.provider_calls), "provider calls")
    print(save(report, images))


if __name__ == "__main__":
    main()

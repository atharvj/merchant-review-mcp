"""End-to-end, offline price evaluation. Labels never enter the investigator."""

import asyncio
from collections import Counter
from decimal import Decimal as D
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter

from .agent import investigate, synthetic
from .fixtures import CASES, ITEM
from .terms import amount as parse_price


async def main():
    labels = json.loads(Path(__file__).with_name("labels.json").read_text(), parse_float=D)
    if set(labels) != set(CASES):
        raise ValueError("Missing label or fixture")
    stats = Counter()
    rows = []
    for name, label in labels.items():
        start = perf_counter()
        report, images = await investigate(synthetic(name))
        row, = report.products
        failures = []

        def record(metric, success, negative=False):
            stats[metric + "_total"] += 1
            stats[metric] += int(success)
            if success == negative:
                failures.append(metric)

        if label["base"] is not None:
            record("discovery", row.merchant.url == ITEM)
        expected = [label["base"], *label["prices"]]
        listings = [row.merchant, *(c.listing for c in row.candidates)]
        if len(listings) != len(expected):
            failures.append("count")
        for i, amount in enumerate(expected):
            item = listings[i] if i < len(listings) else None
            if amount is None:
                if item and item.price is not None:
                    failures.append("unsupported-price")
                continue
            record("price", item is not None and item.price == amount)
            source = report.evidence.get(item.evidence_id) if item else None
            record("evidence", bool(
                source and source.image and source.image.sha256 == sha256(images[source.image.original]).hexdigest()
                and source.captured_at and source.final_url and source.source_url
                and item.product.name in source.excerpt and parse_price(source.excerpt.rsplit(" — ", 1)[-1])[0] == amount
            ))
        for i, reason in enumerate(label["labels"]):
            candidate = row.candidates[i] if i < len(row.candidates) else None
            accepted = bool(candidate and candidate.status == "accepted")
            truth = reason == "accept"
            stats["expected_positive"] += truth
            stats["predicted_positive"] += accepted
            stats["true_positive"] += truth and accepted
            if reason in ("accessory", "quantity-disagreement", "ambiguous-quantity", "missing-bundle", "title-capacity-disagreement",
                          "title-model-disagreement") or reason.startswith("different-"):
                record("wrong_variant_accepted", accepted, negative=True)
            if reason == "duplicate-seller":
                record("duplicate", candidate is not None and candidate.reason == reason)
            if truth != accepted or (not truth and (candidate is None or candidate.reason != reason)):
                failures.append(f"listing-{i+1}")
        metrics = row.metrics
        if label.get("median"):
            values = [p for p, kind in zip(label["prices"], label["labels"]) if kind == "accept"]
            record("arithmetic", metrics.median == label["median"] and metrics.deviation_percent == label["percent"]
                   and metrics.low == min(values) and metrics.high == max(values)
                   and metrics.mean == sum(values) / D(len(values))
                   and metrics.absolute_delta == abs(label["base"] - label["median"]))
        else:
            record("abstention", metrics.median is None and metrics.review_price is None
                   and metrics.mean is None and metrics.deviation_percent is None)
        if "coverage" in label and label["coverage"] != row.pricing.coverage:
            failures.append("coverage")
        if label.get("failure") and not any("provider unavailable" in gap for gap in report.gaps):
            failures.append("failure")
        stats["calls"] += len(report.provider_calls)
        record("offline", not report.provider_calls and len(report.searches) <= 2)
        rows.append(dict(case=name, failures=failures, seconds=round(perf_counter()-start, 3),
                         queries=len(report.searches), accepted=metrics.sellers))
        print(name, failures or "ok", flush=True)
    summary = {key: [stats[key], stats[key+"_total"]] for key in
               ("discovery", "price", "evidence", "duplicate", "arithmetic", "abstention", "wrong_variant_accepted")}
    summary.update(precision=[stats["true_positive"], stats["predicted_positive"]],
                   recall=[stats["true_positive"], stats["expected_positive"]],
                   passed=[sum(not r["failures"] for r in rows), len(rows)],
                   seconds=round(sum(r["seconds"] for r in rows), 3),
                   replay_queries=sum(r["queries"] for r in rows), external_calls=stats["calls"],
                   cost_usd_per_replay=None if stats["calls"] else 0)
    print(summary)
    folder = Path("evaluation/runs")
    folder.mkdir(exist_ok=True, parents=True)
    (folder / "pricing.json").write_text(json.dumps(
        {"mode": "replay", "summary": summary, "cases": rows}, indent=2) + "\n")
    return int(any(r["failures"] for r in rows))


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

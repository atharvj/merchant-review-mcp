"""Offline tool evaluation. No language model, provider calls or live documents."""

import asyncio
import json
import os
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from .agent import Agent
from .fixtures import CASES
from .resources import Limits
from .schema import Run, replay


async def main():
    labels = json.loads(Path(__file__).with_name("labels.json").read_text())
    assert set(labels) == set(CASES)
    scores = Counter()
    rows = []
    seen = set()
    started = perf_counter()
    limits = Limits()

    async def one(name):
        status, expected, delta, n, handoff = labels[name]
        agent = Agent(replay(name), limits=limits)
        run, images = await agent.investigate()
        errors = []

        def check(k, ok):
            scores[k + "_n"] += 1
            scores[k] += int(ok)
            if not ok:
                errors.append(k)

        r = run.result
        check("completion", run.status == status)
        selected = (
            {"website", "reviews"}
            | ({"pricing"} if name not in ("service", "subscription") else set())
            | ({"seller"} if name == "seller" else set())
        )
        check("selection", set(agent.outputs) == selected)
        check(
            "applicability",
            (run.progress["pricing"].state == "not-applicable") == ("pricing" not in selected),
        )
        for lane in selected:
            check("execution", lane in agent.outputs)
        check("isolation", not seen.intersection(images))
        seen.update(images)
        if r:
            Run.model_validate_json(run.model_dump_json())
            check("identity", r.website.handoff == handoff and r.reviews.summary.unique == n)
            codes = {f.code for f in r.relationships}
            scores["correct"] += len(codes & set(expected))
            scores["observed"] += len(codes)
            scores["expected"] += len(expected)
            check("relationships", codes == set(expected))
            for key, e in r.evidence.items():
                check("evidence", key in images and sha256(images[key]).hexdigest() == e.sha256)
            for f in r.relationships:
                check("references", all(k in r.evidence for k in f.evidence_ids + f.counterevidence))
            check(
                "dedup",
                r.reviews.summary.excluded_duplicates == int(name == "refunds")
                and len(set(e.sha256 for e in r.evidence.values()))
                == sum(not e.duplicate_of for e in r.evidence.values()),
            )
            m = r.pricing.products[0].metrics if r.pricing and r.pricing.products else None
            check(
                "numerical",
                (m.deviation_percent if m else None) == (Decimal(delta) if delta is not None else None)
                and (delta is None or (m.sellers == 2 and m.median == 100)),
            )
            if name == "divergent":
                finding = next((f for f in r.relationships if f.code == "mixed-refunds"), None)
                check(
                    "mitigation",
                    bool(
                        finding
                        and finding.counterevidence
                        and set(finding.counterevidence).isdisjoint(finding.evidence_ids)
                    ),
                )
            if name == "refunds":
                check("counts", r.reviews.summary.incident_counts == {"unresolved": 2})
            if name == "resolved":
                check("remedies", r.reviews.summary.incident_counts == {"resolved": 2})
            if name == "seller":
                check("separate", r.seller_reviews and r.seller_reviews.summary.unique == 1)
            if name == "outage":
                check("provider_failure", any("provider unavailable" in v for v in r.pricing.gaps))
            if status == "partial":
                check(
                    "preservation", r.website is not None and r.reviews is not None and bool(r.limitations)
                )
            if name in ("blocked", "location", "insufficient"):
                check("abstention", not r.reviews.reviews.written_count)
            check("offline", r.usage.search_calls == 0 and r.usage.model_attempts == 0)
        item = dict(
            case=name,
            failures=errors,
            status=run.status,
            images=len(images),
            usage=agent.usage.model_dump(),
            findings=sorted(codes) if r else [],
        )
        print(name, errors or "ok", item["findings"], flush=True)
        return item

    with patch.dict(os.environ, {"INVESTIGATION_MODEL": "", "WEBSITE_LOCAL_MODEL": ""}):
        for i in range(0, len(CASES), 2):
            rows.extend(await asyncio.gather(*(one(name) for name in CASES[i : i + 2])))
        timeout = Agent(replay("consistent"), timeout=0.001)
        t, _ = await timeout.investigate()
        check_timeout = t.status == "failed" and all(p.state == "timeout" for p in t.progress.values())
    summary = {k[:-2]: [scores[k[:-2]], v] for k, v in scores.items() if k.endswith("_n")}
    summary.update(
        passed=[sum(not x["failures"] for x in rows), len(rows)],
        precision=[scores["correct"], scores["observed"]],
        recall=[scores["correct"], scores["expected"]],
        unsupported=scores["observed"] - scores["correct"],
        timeout=[int(check_timeout), 1],
        seconds=round(perf_counter() - started, 3),
        cost_usd=0,
    )
    output = Path("evaluation/runs/master.json")
    output.parent.mkdir(exist_ok=True, parents=True)
    output.write_text(json.dumps(dict(mode="synthetic", summary=summary, cases=rows), indent=2) + "\n")
    print(summary)
    return int(not check_timeout or any(row["failures"] for row in rows))


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

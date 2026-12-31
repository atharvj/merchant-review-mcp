"""Count distinct accounts within the observed sample only."""

import re
from collections import Counter, defaultdict
from datetime import date
from difflib import SequenceMatcher

from review_api.contract import Observation, Reviews

from .browser import normalized
from .interpret import GOOD
from .schema import Summary


def third_party(body):
    # A seller page can contain accounts explicitly about a different party.
    # Withhold mixed attribution for human review, including OCR transcripts.
    match = re.search(
        r"\b(?:the|a|another|my) (?:(?:other|different|previous) )?"
        r"(manufacturer|marketplace|platform) "
        r"(?:never |still |also )?(?:refused|sent|ignored|charged|billed|shipped|delivered|denied|failed)\b",
        body,
        re.I,
    )
    if re.search(r"\b(?:another|other|different|previous) seller\b", body, re.I):
        return "other-seller"
    if match:
        return "manufacturer" if match[1].lower() == "manufacturer" else "marketplace"


def deduplicate(records, evidence):
    seen = []
    for row in records:
        if row.status != "included":
            continue
        other = third_party(row.body)
        if other:
            row.kind = other
            row.status = "out-of-scope"
            continue
        body = normalized(row.body)
        for prev, text in seen:
            a, b = evidence[row.evidence_id], evidence[prev.evidence_id]
            same = a.platform == b.platform
            common_id = same and row.source_id and row.source_id == prev.source_id
            if row.review_id == prev.review_id or (common_id and body == text):
                row.status = "duplicate"
            elif (row.posted and prev.posted and row.posted != prev.posted) or (
                row.rating and prev.rating and row.rating != prev.rating
            ):
                continue
            elif (
                same
                and row.origin == "api-text"
                and prev.origin == "api-text"
                and (
                    body == text
                    or (
                        min(len(body), len(text)) >= 70
                        and SequenceMatcher(None, body, text).ratio() >= 0.94
                    )
                )
            ):
                row.status = "possible-duplicate"
            elif same and row.source_id and prev.source_id and row.source_id != prev.source_id:
                continue
            elif body == text and len(body) >= 60 and not same:
                row.status = "duplicate"
            elif (
                common_id
                or body == text
                or (
                    min(len(body), len(text)) >= 70
                    and abs(len(body) - len(text)) < 40
                    and SequenceMatcher(None, body, text).ratio() >= 0.94
                )
            ):
                row.status = "possible-duplicate"
            else:
                continue
            row.duplicate_of = prev.review_id
            break
        else:
            seen.append((row, body))


def categories(row):
    return {f.category for f in row.findings}


def periods(rows, evidence, today):
    groups = defaultdict(lambda: [[], []])
    for row in rows:
        if row.posted and row.origin == "browser-text":
            days = (today - row.posted).days
            if 0 <= days < 180:
                key = (evidence[row.evidence_id].platform, row.kind)
                groups[key][days // 90].append(row)
    comparisons = []
    for (platform, kind), windows in groups.items():
        if min(map(len, windows)) < 5:
            continue
        counts = [Counter(k for row in bucket for k in categories(row) - GOOD) for bucket in windows]
        comparisons.append(
            dict(
                platform=platform,
                kind=kind,
                last_90=len(windows[0]),
                prior_90=len(windows[1]),
                last_counts=dict(counts[0]),
                prior_counts=dict(counts[1]),
            )
        )
    return dict(
        status="descriptive-only" if comparisons else "insufficient-dated-sample",
        as_of=today.isoformat(),
        windows=comparisons,
    )


def aggregate(records, evidence, today=None):
    included = [r for r in records if r.status == "included"]
    rows = [r for r in included if r.sample == "general"]
    complaints = [r for r in rows if categories(r) - GOOD]
    support = defaultdict(list)
    for r in rows:
        for key in sorted(categories(r)):
            support[key].append(r.review_id)
    counts = {k: len(v) for k, v in support.items()}
    repeated = sorted(k for k, v in counts.items() if k not in GOOD and v >= 2)
    dates = [r.posted for r in rows if r.posted]
    questions = [
        f"Can transaction records corroborate the reported {k.replace('-', ' ')} issues?" for k in repeated
    ]
    if not rows:
        questions.append(
            "Can an operator supply approved review screenshots and confirm the listing identity?"
        )
    if any(r.status == "possible-duplicate" for r in records):
        questions.append("Are the similar accounts separate transactions?")
    if any(r.disagreements for r in rows):
        questions.append("Which disputed interpretations does the original review support?")
    if any(r.resolution in ("unknown", "unresolved", "mixed") for r in complaints):
        questions.append("Do support records show a later resolution?")
    stats = Counter(r.status for r in records)
    summary = Summary(
        raw=len(records),
        unique=len(included),
        excluded_duplicates=stats["duplicate"],
        uncertain_duplicates=stats["possible-duplicate"],
        out_of_scope=stats["out-of-scope"],
        ratings=dict(Counter(str(r.rating) for r in rows if r.rating)),
        date_range=[min(dates), max(dates)] if dates else [],
        supporting_reviews=dict(support),
        category_counts=counts,
        recurring=repeated,
        incident_counts=dict(Counter(i.status for r in rows for i in r.incidents)),
        resolution_counts=dict(Counter(r.resolution for r in complaints)),
        mixed=[r.review_id for r in complaints if categories(r) & GOOD],
        targeted=len(included) - len(rows),
        recent=periods(rows, evidence, today or date.today()),
        questions=questions,
    )
    section = Reviews(
        coverage="limited" if rows else "unverified",
        reason_codes=["observed-sample"] if rows else ["no-verified-sample"],
        written_count=len(rows) or None,
        complaint_count=len(complaints) if rows else None,
        observations=[
            Observation(
                kind="customer_allegation" if categories(r) - GOOD else "observed_fact",
                text="Review excerpt: " + r.body[:450],
                evidence_ids=[r.evidence_id],
            )
            for r in rows
        ],
    )
    return summary, section

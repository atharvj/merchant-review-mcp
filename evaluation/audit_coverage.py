"""Create a private coding sheet, then aggregate human decisions without publishing review bodies."""

import csv
import json
import os
from collections import Counter
from hashlib import sha256
from pathlib import Path

from reviews.interpret import GOOD, rules

ROOT = Path(__file__).parent / "runs" / "coverage"


def audit(folder):
    sheet = folder / "judgments.csv"
    counts = {"domain": Counter(), "assisted": Counter()}
    pending = {}
    for path in sorted(folder.glob("[0-9][0-9].json")):
        run = json.loads(path.read_text())
        kind = "assisted" if run["subject"].startswith("geo:") else "domain"
        summary = counts[kind]
        summary["subjects"] += 1
        summary["returned"] += run["attempt"]["located"]
        for record in run["records"]:
            key = record["evidence_id"]
            image = path.with_name(f"{path.stem}-{key}.png")
            digest = sha256(image.read_bytes()).hexdigest()
            if digest != run["evidence"][key]["image"]["sha256"]:
                raise ValueError("Changed transcript")
            pending[image.name, digest] = (kind, record)
    if not sheet.exists():
        with sheet.open("x") as file:
            writer = csv.writer(file)
            writer.writerow(["file", "sha256", "decision"])
            writer.writerows([*key, ""] for key in pending)
        print("Inspect the private records, then fill decision in", sheet)
        return
    subjects = set()
    with sheet.open() as file:
        for row in csv.DictReader(file):
            kind, record = pending.pop((row["file"], row["sha256"]))
            label = row["decision"]
            if label not in {"experience", "complaint", "unclear", "different", "duplicate"}:
                raise ValueError("Missing or invalid decision")
            s = counts[kind]
            s["transcripts"] += 1
            accepted = record["status"] == "included"
            s["included"] += accepted
            s["duplicate_flags"] += record["status"] in ("duplicate", "possible-duplicate")
            s["correct_duplicate_flags"] += label == "duplicate" and record["status"] in (
                "duplicate",
                "possible-duplicate",
            )
            s["misattributed"] += label == "different" and accepted
            if label not in ("experience", "complaint"):
                continue
            s["human_experiences"] += 1
            if not accepted:
                continue
            subjects.add((kind, row["file"].split("-")[0]))
            predicted = bool(set(rules(record["body"])[0]) - GOOD)
            expected = label == "complaint"
            s[
                ("true" if predicted == expected else "false") + ("_positive" if predicted else "_negative")
            ] += 1
    if pending:
        raise ValueError("Review set changed")
    for group, _ in subjects:
        counts[group]["merchants"] += 1
    return counts


if __name__ == "__main__":
    os.umask(0o077)
    if totals := audit(ROOT):
        print(json.dumps(totals, indent=2, sort_keys=True))

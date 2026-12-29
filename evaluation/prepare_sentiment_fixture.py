"""Download (optional), verify, sample and render UCI Yelp sentences, without model calls."""

import argparse
import hashlib
import html
import io
import json
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "uci_sentiment"
OUTPUT = ROOT / "evaluation"
FIXTURES = ROOT / "fixtures" / "uci_reviews"
SOURCE_URL = "https://archive.ics.uci.edu/static/public/331/sentiment%2Blabelled%2Bsentences.zip"
DATASET_URL = "https://archive.ics.uci.edu/dataset/331/sentiment%2Blabelled%2Bsentences"
DOI = "https://doi.org/10.24432/C57604"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
ARCHIVE_SHA256 = "afc26626d710899948693e1a61405dce197f57ffa719fa1130d346b4cc095343"
YELP_SHA256 = "c76468b7b5c6e56a0804d728345c5f84aa2142ddb214420f61cc9cfd4c00d2ea"
README_SHA256 = "736c26aa54e3614459e50314ece0698051f0923d108ed53938dcb1aa0483bfd4"
SEED = 20261024
SIZE = 30
PAGE_SIZE = 5
PAGE_COUNT = SIZE // PAGE_SIZE


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def download_source():
    # Fixed official HTTPS source. No arbitrary URL, archive extraction or website scraping.
    with urlopen(SOURCE_URL, timeout=45) as response:
        data = response.read(2_000_001)
    if sha256(data) != ARCHIVE_SHA256:
        raise ValueError("Official archive hash changed; investigate upstream before updating pins.")
    DATA.mkdir(parents=True, exist_ok=True)
    with ZipFile(io.BytesIO(data)) as archive:
        for member, target, digest in (
            ("yelp_labelled.txt", "yelp_labelled.txt", YELP_SHA256),
            ("readme.txt", "upstream-readme.txt", README_SHA256),
        ):
            entry = archive.getinfo(f"sentiment labelled sentences/{member}")
            if entry.file_size > 100_000:
                raise ValueError("Unexpected source member size.")
            payload = archive.read(entry)
            if sha256(payload) != digest:
                raise ValueError(f"Source hash mismatch: {member}")
            (DATA / target).write_bytes(payload)
    # Other sentiment data files are deliberately not extracted or used.


def verify_source():
    for filename, digest in (("yelp_labelled.txt", YELP_SHA256), ("upstream-readme.txt", README_SHA256)):
        if sha256((DATA / filename).read_bytes()) != digest:
            raise ValueError(f"Pinned source hash mismatch: {filename}")


def load_rows():
    rows = []
    for number, line in enumerate((DATA / "yelp_labelled.txt").read_text(encoding="utf-8").splitlines(), 1):
        sentence, label = line.rsplit("\t", 1)
        if not sentence.strip() or label not in ("0", "1"):
            raise ValueError(f"Invalid source row {number}")
        rows.append((number, sentence, "positive" if label == "1" else "negative"))
    if len(rows) != 1000 or sum(label == "positive" for _, _, label in rows) != 500:
        raise ValueError("Unexpected upstream row count or class distribution.")
    return rows


def build_sample(rows):
    # Version-independent seeded selection: SHA-256 of ASCII '<seed>:<1-based line>'.
    # Selection does not inspect sentiment, sentence length, or wording.
    chosen = sorted(sorted(rows, key=lambda row: hashlib.sha256(f"{SEED}:{row[0]}".encode("ascii")).digest())[:SIZE])
    reviews = [{"review_id": f"yelp-{number:04d}", "source_line": number,
                "sentence": sentence, "page": index // PAGE_SIZE + 1}
               for index, (number, sentence, _) in enumerate(chosen)]
    identity = {"seed": SEED, "source_sha256": YELP_SHA256, "reviews": reviews}
    sample_id = "uci-yelp-30-" + sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True).encode())[:16]
    sample = {
        "sample_id": sample_id, "seed": SEED, "sample_size": SIZE,
        "sampling": "Rank all 1-based source lines by SHA256(ASCII '<seed>:<line>'), take first 30, display in source-line order; no label stratification.",
        "source_file": "yelp_labelled.txt", "source_sha256": YELP_SHA256,
        "dataset_url": DATASET_URL, "doi": DOI, "license_url": LICENSE_URL,
        "reviews": reviews,
    }
    ground = {"sample_id": sample_id, "mapping": {"0": "negative", "1": "positive"},
              "labels": [{"review_id": f"yelp-{number:04d}", "label": label} for number, _, label in chosen]}
    return sample, ground


def render_page(sample, page):
    rows = [r for r in sample["reviews"] if r["page"] == page]
    cards = "\n".join(
        f'<article><h2>{html.escape(row["review_id"])}</h2><p class="sentence">{html.escape(row["sentence"])}</p></article>'
        for row in rows
    )
    # This function accepts only the public sample, never ground-truth labels.
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Historical restaurant review excerpts — UCI — page {page}</title>
<style>
* {{ box-sizing:border-box }}
body {{ margin:0; color:#172638; background:#edf2f6; font:18px/1.35 system-ui,sans-serif }}
main {{ width:1120px; max-width:100%; margin:auto; padding:16px 24px }}
h1 {{ font-size:25px; margin:0 0 7px }}
.notice {{ font-size:17px; margin:0 0 10px }}
article {{ border:1px solid #aabbcc; border-radius:7px; padding:10px 16px; margin:9px 0; background:white; break-inside:avoid }}
h2 {{ margin:0 0 3px; font:700 18px/1.2 ui-monospace,monospace }}
.sentence {{ font-size:23px; line-height:1.4; margin:0; overflow-wrap:break-word; white-space:pre-wrap }}
footer {{ font-size:14px; line-height:1.4; margin-top:12px }}
a {{ color:#143b6b }}
</style></head><body><main>
<h1>Historical restaurant-review excerpts · Page {page} / {PAGE_COUNT}</h1>
<p class="notice">Merchant unspecified. UCI Sentiment Labelled Sentences (2015), Yelp subset.<br>
No merchant identity, reviewer, review date or star rating is provided. This is not a live Yelp capture.</p>
{cards}
<footer>Kotzias, D. (2015). <a href="{DATASET_URL}">Sentiment Labelled Sentences</a> [Dataset]. UCI Machine Learning Repository.<br>
<a href="{DOI}">DOI: 10.24432/C57604</a> · <a href="{LICENSE_URL}">CC BY 4.0</a>. Sentences unchanged; subset selected, IDs and layout added; labels withheld.<br>
Associated paper: Kotzias, Denil, de Freitas &amp; Smyth (2015), From Group to Individual Labels Using Deep Features. No endorsement implied.<br>
Sample: {sample["sample_id"]}</footer>
</main></body></html>'''


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def prepare():
    verify_source()
    sample, ground = build_sample(load_rows())
    OUTPUT.mkdir(exist_ok=True)
    FIXTURES.mkdir(parents=True, exist_ok=True)
    write_json(OUTPUT / "sample.json", sample)
    write_json(OUTPUT / "ground_truth.json", ground)
    write_json(OUTPUT / "predictions.template.json", {
        "sample_id": sample["sample_id"], "run_id": "REPLACE_WITH_YOUR_RUN_ID",
        "model_description": "REPLACE_WITH_MODEL_SHOWN_IN_CHATGPT_WORK",
        "predictions": [{"review_id": r["review_id"], "sentiment": None,
                         "confidence": None, "evidence": ""} for r in sample["reviews"]],
    })
    from evaluation.sentiment_evaluation import PredictionRun
    write_json(OUTPUT / "predictions.schema.json", PredictionRun.model_json_schema())
    for page in range(1, PAGE_COUNT + 1):
        (FIXTURES / f"{page}.html").write_text(render_page(sample, page), encoding="utf-8")
    return sample


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="Download the pinned official UCI archive before preparing.")
    args = parser.parse_args()
    if args.download:
        download_source()
    sample = prepare()
    print(f'Prepared {sample["sample_id"]}: 30 unchanged excerpts, {PAGE_COUNT} pages, seed {SEED}. No predictions or scores generated.')


if __name__ == "__main__":
    main()

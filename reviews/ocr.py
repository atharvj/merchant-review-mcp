"""Conservative, local-only OCR. Unbounded text and uncertain transcripts require manual inspection."""

import asyncio
import base64
import csv
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from io import BytesIO, StringIO
from pathlib import Path

from PIL import Image

from capture.review_ingestion import load_approved_image
from review_api.contract import ImageRef
from website.navigation import public_url

from .browser import digest
from .schema import Proof, Review

LINE = re.compile(r"(?:Customer review|Review):\s+(.{4,480}[.!?])", re.I)


def lines_of(data, mode="6"):
    # A standalone vertical bar often replaces a pronoun. Reject low-confidence alternatives.
    proc = subprocess.run(
        [
            "tesseract",
            "stdin",
            "stdout",
            "-l",
            "eng",
            "--psm",
            mode,
            "tsv",
        ],
        input=data,
        capture_output=True,
        timeout=7,
        check=True,
    )
    lines = {}
    for word in csv.DictReader(StringIO(proc.stdout.decode()), delimiter="\t", quoting=csv.QUOTE_NONE):
        if word["level"] == "5" and word["text"]:
            lines.setdefault((word["block_num"], word["par_num"], word["line_num"]), []).append(word)
    return list(lines.values())


def reread(data, words):
    # Isolate the body using OCR coordinates. Wider glyphs give Tesseract
    # another view without editing or supplying any characters.
    first = words[0]
    left, top, height = (int(first[k]) for k in ("left", "top", "height"))
    if height < 12 or abs(height - int(words[-1]["height"])) > height * 0.3:
        return
    right = max(int(w["left"]) + int(w["width"]) for w in words)
    bottom = max(int(w["top"]) + int(w["height"]) for w in words)
    img = Image.open(BytesIO(data)).convert("L")
    crop = img.crop(
        (
            max(0, left - height // 3),
            max(0, top - round(height * 0.43)),
            min(img.width, right + round(height * 0.86)),
            min(img.height, bottom + round(height * 0.14)),
        )
    )
    votes = {}
    for scale in (1.8, 2, 1.5, 1.25):
        stream = BytesIO()
        crop.resize((round(crop.width * scale), crop.height), Image.Resampling.LANCZOS).save(stream, "PNG")
        lines = lines_of(stream.getvalue(), "7")
        if len(lines) != 1 or len(lines[0]) != len(words):
            continue
        result = lines[0]
        if min(float(w["conf"]) for w in result) < 75 or any(
            a["text"] != b["text"] for a, b in zip(words[1:], result[1:])
        ):
            continue
        token = result[0]["text"]
        if token.isalpha() and len(token) == 1:
            votes[token] = votes.get(token, 0) + 1
            if votes[token] >= 2:
                return result[0]


def tesseract(data):
    retries = 1
    for words in lines_of(data):
        if (
            retries
            and len(words) > 3
            and words[0]["text"].lower() == "review:"
            and words[1]["text"] in ("I", "|", "l")
            and (words[1]["text"] == "|" or float(words[1]["conf"]) < 75)
        ):
            retries -= 1
            token = reread(data, words[1:])
            if not token:
                continue
            words[1].update(text=token["text"], conf=token["conf"])
        text = " ".join(w["text"] for w in words)
        # Require a clear boundary on both ends. Never guess who wrote an unlabeled paragraph.
        m = LINE.fullmatch(text)
        if not m or "|" in text or min(float(w["conf"]) for w in words) < 75 or m[1].endswith("..."):
            continue
        left = min(int(w["left"]) for w in words)
        top = min(int(w["top"]) for w in words)
        right = max(int(w["left"]) + int(w["width"]) for w in words)
        bottom = max(int(w["top"]) + int(w["height"]) for w in words)
        yield m[1], (left, top, right - left, bottom - top)


def extract(data, width, height):
    try:
        rows = list(tesseract(data))
    except FileNotFoundError:
        if sys.platform != "darwin":
            raise
        rows = []
    if rows or sys.platform != "darwin":
        return "tesseract", rows
    output = subprocess.run(
        ["/usr/bin/swift", str(Path(__file__).with_name("recognize.swift"))],
        input=data,
        capture_output=True,
        timeout=50,
        check=True,
    )
    for line in json.loads(output.stdout):
        match = LINE.fullmatch(line["text"])
        if match and not match[1].endswith("...") and line["confidence"] >= 0.85:
            box = tuple(round(v * limit) for v, limit in zip(line["box"], (width, height, width, height)))
            rows.append((match[1], box))
    return "apple-vision", rows


async def ingest(name, identifier, attempt, records, evidence, images):
    loaded = await asyncio.to_thread(load_approved_image, name, identifier)
    meta = loaded.structured_content
    if not meta["success"]:
        attempt.status = meta["error_code"]
        return
    url = public_url(meta["source_url"])
    if not url:
        attempt.status = "unsupported-source-url"
        return
    attempt.url = url
    attempt.kind = meta["evidence_kind"]
    attempt.identity = "operator-declared"
    attempt.signals = ["approved-name", "verified-file-hash"]
    key = f"review-{len(images) + 1:02}"
    data = base64.b64decode(loaded.content[-1].data, validate=True)
    images[key] = data
    attempt.evidence_ids.append(key)
    evidence[key] = Proof(
        source_url=url,
        final_url=None,
        origin="operator",
        platform=meta["declared_review_source"],
        operator_date=meta["capture_date"],
        captured_at=datetime.now(timezone.utc),
        mime=meta["mime_type"],
        capture_status="observed",
        excerpt="Operator-supplied image",
        image=ImageRef(original=key, sha256=meta["sha256"]),
    )
    try:
        engine, lines = await asyncio.to_thread(extract, data, meta["width"], meta["height"])
        attempt.signals.append(engine)
        lines = lines[:20]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        attempt.status = "ocr-unavailable"
        return
    for text, box in lines:
        records.append(
            Review(
                review_id=digest(meta["sha256"] + str(box)),
                evidence_id=key,
                box=box,
                body=text,
                kind=attempt.kind,
                origin="local-ocr",
            )
        )
    attempt.located = len(lines)
    attempt.status = "written" if lines else "unreadable"

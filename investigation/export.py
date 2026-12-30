"""Publish only synthetic wire examples, originals and a short analyst view."""

import asyncio
import json
import os
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlsplit

from review_api.storage import Error, Filters, History, SQLite

from .agent import Agent
from .schema import Request, Run, replay

HERE = Path("examples/investigation")
SCHEMAS = {"run": Run, "request": Request, "history": History, "filters": Filters, "error": Error}


def markdown(run):
    r = run.result
    assert r.environment == "synthetic"
    lines = [
        f"# {run.request.merchant_name}",
        "",
        "Synthetic investigation · [Full JSON](run.json) · [Request](request.json)",
        "",
        "The findings below come from fictional pages. Customer accounts are unverified.",
    ]
    product = r.pricing.products[0]
    offers = {
        l.evidence_id: l
        for l in [product.merchant] + [c.listing for c in product.candidates if c.status == "accepted"]
    }
    for f in r.relationships:
        lines += ["", "## " + f.title, "", f.explanation, ""]
        if f.code == "terms":
            lines += [
                f"- {item.side.capitalize()} — “{item.excerpt}”"
                for item in r.website.findings
                if item.field in ("return_days", "final_sale")
            ]

        for c in f.citations:
            role = "Reported remedy" if c.role == "counter" else "Customer account"
            lines += [f"- {role} ({c.review_id[:8]}) — “{c.quote}”"]
        links = []
        for key in dict.fromkeys(f.evidence_ids + f.counterevidence):
            entry = r.evidence[key]
            label = "Customer reviews"
            if entry.specialist == "pricing":
                offer = offers[entry.local_id]
                label = f"{offer.seller} {offer.currency} {offer.price}"
            if entry.specialist == "website":
                label = "Return policy" if entry.local_id == "web-03-1" else "Checkout"
            links.append(f"[{label}]({entry.local_id}.png)")
        lines += ["", " · ".join(links), "", f.limitation, "", f"**Follow up** — {f.question}"]
    return "\n".join(lines) + "\n"


def write(name, data):
    (HERE / (name + ".json")).write_text(json.dumps(data, indent=2) + "\n")


def publish(run, images, folder):
    assert run.result.environment == "synthetic" and not run.result.usage.search_calls
    folder.mkdir(exist_ok=True)
    for key, e in run.result.evidence.items():
        assert all(urlsplit(u).hostname.endswith(".example") for u in (e.source_url, e.final_url) if u)
        assert sha256(images[key]).hexdigest() == e.sha256
        (folder / (e.local_id + ".png")).write_bytes(images[key])


async def export():
    HERE.mkdir(exist_ok=True)
    for name, cls in SCHEMAS.items():
        write(
            name + ".schema",
            cls.model_json_schema(mode="validation" if name in ("request", "filters") else "serialization"),
        )
    write("error", Error(error="invalid_input").model_dump())
    with (
        TemporaryDirectory() as directory,
        patch.dict(os.environ, {"INVESTIGATION_MODEL": "", "WEBSITE_LOCAL_MODEL": ""}),
    ):
        db = SQLite(directory)
        for status, case in (
            ("completed", "refunds"),
            ("partial", "blocked"),
            ("failed", "consistent"),
            ("cancelled", "consistent"),
        ):
            agent = Agent(replay(case), timeout=0.001 if status == "failed" else 210)
            db.reserve(agent.run, None)
            if status == "completed":
                write("request", agent.request.model_dump(mode="json"))
                write("queued", agent.run.model_dump(mode="json"))
            task = asyncio.create_task(agent.investigate())
            await asyncio.sleep(0)
            if status == "completed":
                assert agent.run.status == "running"
                write("running", agent.run.model_dump(mode="json"))
            if status == "cancelled":
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            run = agent.run
            assert run.status == status, (status, run.status)
            db.save(run, agent.images)
            write("run" if status == "completed" else status, run.model_dump(mode="json"))
            if run.result:
                publish(run, agent.images, HERE if status == "completed" else HERE / "partial")
            if status == "completed":
                (HERE / "README.md").write_text(markdown(run))
        write("history", db.list(Filters()).model_dump(mode="json"))
        db.close()


if __name__ == "__main__":
    asyncio.run(export())

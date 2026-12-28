"""Refresh the public example from one fixed offline investigation, never a live URL."""

import asyncio
from pathlib import Path

from .agent import investigate, synthetic


async def main():
    report, images = await investigate(synthetic("conflict"))
    if report.request.mode != "replay" or report.comparison.outcome != "possible-conflict":
        raise ValueError("Expected a resolved synthetic comparison")
    root = Path(__file__).resolve().parents[1] / "examples"
    directory = root / "website"
    directory.mkdir(exist_ok=True)
    for key, data in images.items():
        (directory / f"{key}.png").write_bytes(data)
    (directory / "report.json").write_text(report.model_dump_json(indent=2) + "\n")
    # Preserve the v1 image names for existing frontend clients.
    for name, key in zip(("store-policy", "seller-policy"), report.comparison.evidence_ids, strict=True):
        (root / "reviews" / "images" / f"{name}.png").write_bytes(images[key])


if __name__ == "__main__":
    asyncio.run(main())

"""Run a local merchant investigation. Originals stay in the ignored screenshots tree."""

import argparse
import asyncio
from hashlib import sha256
from pathlib import Path

from .agent import Agent
from .schema import Request, replay


def save(run, images):
    d = Path("screenshots/master") / str(run.run_id)
    d.mkdir(parents=True, mode=0o700)
    for k, b in images.items():
        e = run.result.evidence[k]
        if sha256(b).hexdigest() != e.sha256:
            raise ValueError("Image mismatch")
        (d / (k + (".png" if e.mime == "image/png" else ".jpg"))).write_bytes(b)
    (d / "run.json").write_text(run.model_dump_json(indent=2) + "\n")
    return d


def main():
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--replay")
    group.add_argument("--live", metavar="REQUEST_JSON")
    args = p.parse_args()
    req = replay(args.replay) if args.replay else Request.model_validate_json(Path(args.live).read_bytes())
    if args.live and req.mode != "live":
        p.error("Expected a live request")
    run, images = asyncio.run(Agent(req).investigate())
    print(run.status, run.result.executive_summary if run.result else run.error)
    print(save(run, images))
    if run.status == "failed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()

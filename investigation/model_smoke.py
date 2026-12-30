"""One synthetic integration smoke test using an already installed local model."""

import asyncio
import json
import os
from pathlib import Path

from reviews.interpret import Local, interpret
from reviews.schema import Review

from .agent import Agent
from .schema import replay


async def main():
    if not os.environ.get("INVESTIGATION_MODEL"):
        raise SystemExit("Set INVESTIGATION_MODEL to an installed local Ollama tag.")
    os.environ["WEBSITE_LOCAL_MODEL"] = os.environ["INVESTIGATION_MODEL"]
    row = Review(
        review_id="synthetic",
        evidence_id="review-01",
        kind="merchant-hosted",
        origin="browser-text",
        box=(1, 1, 60, 25),
        body="They debited my card twice for one purchase.",
    )
    # Text-only adapter check. This sample does not represent a browser capture.
    await interpret(row)
    baseline = [i.category for i in row.incidents]
    await interpret(row, Local())
    run, _ = await Agent(replay("refunds")).investigate()
    if not run.result:
        raise SystemExit("Investigation failed.")
    result = run.result
    output = dict(
        input="synthetic",
        text_only_probe=row.body,
        rules=baseline,
        accepted=[i.category for i in row.incidents if i.support == "model"],
        disagreements=row.disagreements,
        master_status=run.status,
        plan=result.plan.model_dump(),
        selected_lead=result.synthesis.lead if result.synthesis else None,
        usage=result.usage.model_dump(),
        cost_usd=0,
    )
    path = Path("evaluation/runs/model-smoke.json")
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(output, indent=2) + "\n")
    print(output)
    if not output["accepted"] or set(result.usage.model_accepted) != {"plan", "synthesis"}:
        raise SystemExit("One or more model suggestions were unavailable or rejected. Inspect the output.")


if __name__ == "__main__":
    asyncio.run(main())

"""One synthetic integration smoke test using an already installed local model."""

import asyncio
import json
import os
from pathlib import Path

from reviews.interpret import rules

from .agent import Agent
from .fixtures import DIRECTORY, change, scenario
from .schema import replay


async def main():
    if not os.environ.get("INVESTIGATION_MODEL"):
        raise SystemExit("Set INVESTIGATION_MODEL to an installed local Ollama tag.")
    docs, source = scenario("refunds")
    sentence = "They debited my card twice for one purchase."
    docs[DIRECTORY] = change(docs[DIRECTORY], "The refund never arrived.", sentence)
    baseline = list(rules(sentence)[0])
    run, _ = await Agent(replay("refunds"), documents=(docs, source)).investigate()
    if not run.result:
        raise SystemExit("Investigation failed.")
    result = run.result
    row = next(r for r in result.reviews.records if r.body == sentence and r.status == "included")
    output = dict(
        input="synthetic",
        browser_review=row.body,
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
    if (
        not result.usage.models["reviews"].successful
        or not output["accepted"]
        or set(result.usage.model_accepted) != {"plan", "synthesis"}
    ):
        raise SystemExit("One or more model suggestions were unavailable or rejected. Inspect the output.")


if __name__ == "__main__":
    asyncio.run(main())

"""The planner selects actions and report references, never URLs, numbers or prose."""

import asyncio
import json
import os
from typing import Protocol

from review_api.local import generate

from .schema import Plan, Synthesis


class Advisor(Protocol):
    async def decide(self, stage: str, schema: dict, options: dict) -> dict: ...


class Ollama:
    async def decide(self, stage, schema, options):
        instructions = {
            "plan": "Choose which applicable specialist to prioritize and the most useful next check based on the observed policy fields. Only use offered choices.",
            "synthesis": "Select the most consequential relationship for an analyst. Copy its exact code into lead and all its evidence IDs into evidence_ids. Select a supplied code for the best follow-up question.",
        }
        return json.loads(
            await generate(
                schema, instructions[stage], json.dumps(options), name=os.environ["INVESTIGATION_MODEL"]
            )
        )


async def advise(agent, stage, choices, data):
    if not agent.model:
        return None
    agent.usage.model_attempts += 1
    cls = Plan if stage == "plan" else Synthesis
    schema = cls.model_json_schema()
    for k, values in choices.items():
        schema["properties"][k]["enum"] = values
    try:
        async with asyncio.timeout(25):
            result = cls.model_validate(await agent.model.decide(stage, schema, data))
            if any(getattr(result, k) not in values for k, values in choices.items()):
                raise ValueError
            if stage == "synthesis" and set(result.evidence_ids) != set(data[result.lead]["evidence_ids"]):
                raise ValueError
    except Exception:
        agent.decisions.append(stage + " model unavailable or proposal rejected. Used deterministic logic.")
        if not agent.usage.model_accepted:
            agent.usage.mode = "fallback"
        return None
    agent.usage.model_accepted.append(stage)
    agent.usage.mode = "local-assisted"
    return result

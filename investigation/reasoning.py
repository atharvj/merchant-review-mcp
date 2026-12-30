"""The planner selects actions and report references, never URLs, numbers or prose."""

import asyncio
import json
from typing import Protocol

from review_api.local import generate
from review_api.telemetry import attempt, decision, inferred, lane

from .schema import Plan, Synthesis


class Advisor(Protocol):
    async def decide(self, stage: str, schema: dict, options: dict) -> dict: ...


class Ollama:
    def __init__(self, tag):
        self.tag = tag

    async def decide(self, stage, schema, options):
        instructions = {
            "plan": "Choose which applicable specialist to prioritize and the most useful next check based on the observed policy fields. Only use offered choices.",
            "synthesis": "Select the most consequential relationship for an analyst. Copy its exact code into lead and all its evidence IDs into evidence_ids. Select a supplied code for the best follow-up question. Optionally connect_to a DIFFERENT finding code for an uncertain analyst question about how the two might interact. Use null when unrelated.",
        }
        return json.loads(await generate(schema, instructions[stage], json.dumps(options), name=self.tag))


async def advise(agent, stage, choices, data):
    if not agent.model:
        return None
    agent.usage.model_attempts += 1
    cls = Plan if stage == "plan" else Synthesis
    schema = cls.model_json_schema()
    for k, values in choices.items():
        schema["properties"][k]["enum"] = values
    if stage == "synthesis":
        schema["properties"]["connect_to"] = {"enum": [None, *data]}
    try:
        with (
            lane(
                agent.usage, "master", agent.model, agent.tag if isinstance(agent.model, Ollama) else None
            ),
            attempt(),
        ):
            async with asyncio.timeout(25):
                raw = await agent.model.decide(stage, schema, data)
            if not isinstance(agent.model, Ollama):
                inferred()
            result = cls.model_validate(raw)
            if (
                stage == "synthesis"
                and result.connect_to is not None
                and (result.connect_to not in data or result.connect_to == result.lead)
            ):
                raise ValueError
            if any(getattr(result, k) not in values for k, values in choices.items()):
                raise ValueError
            if stage == "synthesis" and set(result.evidence_ids) != set(data[result.lead]["evidence_ids"]):
                raise ValueError
            decision(True)
    except Exception:
        agent.decisions.append(stage + " model unavailable or proposal rejected. Used deterministic logic.")
        if not agent.usage.model_accepted:
            agent.usage.mode = "fallback"
        return None
    agent.usage.model_accepted.append(stage)
    agent.usage.mode = "local-assisted"
    return result

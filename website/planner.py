"""Optional local prioritization. A model cannot supply a URL, a claim or an action."""

import json
import os

import httpx2
from pydantic import ValidationError

from review_api.contract import Model


class Plan(Model):
    next_topic: str


async def prioritize(choices, findings):
    """One bounded decision using field names and known link categories only."""
    name = os.getenv("WEBSITE_LOCAL_MODEL")
    if not name:
        return None, "deterministic"
    try:
        async with httpx2.AsyncClient(base_url="http://127.0.0.1:11434", trust_env=False,
                                      follow_redirects=False, timeout=18) as client:
            available = (await client.get("/api/tags")).raise_for_status().json()["models"]
            if not any(m["name"] == name and m.get("size", 0) > 0 and not m.get("remote_model")
                       and not m.get("remote_host") and "cloud" not in name.lower() for m in available):
                return None, "deterministic-model-unavailable"
            schema = Plan.model_json_schema()
            schema["properties"]["next_topic"]["enum"] = choices
            response = await client.post("/api/chat", json={
                "model": name, "stream": False, "think": False, "format": schema,
                "options": {"temperature": 0, "num_predict": 60},
                "messages": [
                    {"role": "system", "content": "Select one available page to clarify who sells the item "
                     "or what refund terms apply. Prefer direct evidence. Return only the requested JSON."},
                    {"role": "user", "content": json.dumps({"observed_fields": sorted({f.field for f in findings}),
                                                          "available": choices})},
                ],
            })
            choice = Plan.model_validate_json(response.raise_for_status().json()["message"]["content"])
            if choice.next_topic in choices:
                return choice.next_topic, "local-model"
    except (httpx2.HTTPError, ValueError, KeyError, TypeError, ValidationError):
        pass
    return None, "deterministic-model-unavailable"

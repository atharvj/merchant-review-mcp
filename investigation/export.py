"""Export v2 schemas and a full synthetic HTTP response. Never accepts live input."""

import asyncio
import json
import os
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import patch

from jsonschema import Draft202012Validator

from .agent import Agent
from .schema import Request, Run, replay


async def export():
    folder = Path("examples/investigation")
    folder.mkdir(exist_ok=True)
    request = replay("refunds")
    with patch.dict(os.environ, {"INVESTIGATION_MODEL": "", "WEBSITE_LOCAL_MODEL": ""}):
        agent = Agent(request)
        queued = agent.run.model_dump(mode="json")
        run, images = await agent.investigate()
    if run.status != "completed" or run.result.environment != "synthetic" or run.result.usage.search_calls:
        raise ValueError("Expected complete offline investigation")
    for name, schema, data in [
        ("request", Request.model_json_schema(), request.model_dump(mode="json")),
        ("run", Run.model_json_schema(mode="serialization"), run.model_dump(mode="json")),
    ]:
        Draft202012Validator.check_schema(schema)
        Draft202012Validator(schema).validate(data)
        if name == "run":
            Draft202012Validator(schema).validate(queued)
        for suffix, content in [(".schema", schema), ("", data)]:
            (folder / (name + suffix + ".json")).write_text(json.dumps(content, indent=2) + "\n")
    (folder / "queued.json").write_text(json.dumps(queued, indent=2) + "\n")
    for k, entry in run.result.evidence.items():
        if not urlsplit(entry.source_url).hostname.endswith(".example"):
            raise ValueError("Unexpected source")
        if sha256(images[k]).hexdigest() != entry.sha256:
            raise ValueError("Checksum mismatch")
        (folder / (entry.local_id + ".png")).write_bytes(images[k])


if __name__ == "__main__":
    asyncio.run(export())

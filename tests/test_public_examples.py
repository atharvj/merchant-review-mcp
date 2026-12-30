import json
import re
import unittest
from hashlib import sha256
from pathlib import Path
from urllib.parse import unquote, urlsplit

from jsonschema import Draft202012Validator
from PIL import Image

from investigation.export import HERE, SCHEMAS, markdown


class Public(unittest.TestCase):
    def test_schemas_and_evidence(self):
        outputs = {}
        for name, model in SCHEMAS.items():
            schema = json.loads((HERE / (name + ".schema.json")).read_bytes())
            self.assertEqual(
                schema,
                model.model_json_schema(
                    mode="validation" if name in ("request", "filters") else "serialization"
                ),
            )
            Draft202012Validator.check_schema(schema)
            for example in (
                ["queued", "running", "run", "cancelled", "partial", "failed"]
                if name == "run"
                else []
                if name == "filters"
                else [name]
            ):
                data = json.loads((HERE / (example + ".json")).read_bytes())
                Draft202012Validator(schema).validate(data)
                outputs[example] = model.model_validate(data)
        self.assertEqual(outputs["request"], outputs["run"].request)
        self.assertEqual(markdown(outputs["run"]), (HERE / "README.md").read_text())
        for item in outputs["history"].items:
            self.assertEqual(
                item.run_id, outputs["run" if item.status == "completed" else item.status].run_id
            )
        for key in ("queued", "running", "cancelled", "partial", "failed"):
            self.assertEqual(outputs[key].status, key)
        for key, folder in [("run", HERE), ("partial", HERE / "partial")]:
            report = outputs[key].result
            self.assertEqual(report.environment, "synthetic")
            self.assertEqual(
                {p.stem for p in folder.glob("*.png")}, {e.local_id for e in report.evidence.values()}
            )
            for entry in report.evidence.values():
                for url in (entry.source_url, entry.final_url):
                    if url:
                        self.assertTrue(urlsplit(url).hostname.endswith(".example"))
                path = folder / (entry.local_id + ".png")
                self.assertEqual(sha256(path.read_bytes()).hexdigest(), entry.sha256)
                with Image.open(path) as img:
                    self.assertFalse(img.info)
                    img.verify()

    def test_relative_links(self):
        for doc in [
            Path("README.md"),
            *Path().glob("*/README.md"),
            *Path().glob("*/*/README.md"),
            *Path("docs").glob("*.md"),
        ]:
            if any(part.startswith(".") for part in doc.parts):
                continue
            for href in re.findall(r"\[[^]]*\]\(([^) ]+)\)", doc.read_text()):
                url = urlsplit(href)
                if url.scheme:
                    continue
                target = doc.parent / unquote(url.path) if url.path else doc
                self.assertTrue(target.exists(), (doc, href))
                if url.fragment and target.suffix == ".md":
                    anchors = [
                        re.sub(r"[^\w -]", "", line.lower()).replace(" ", "-")
                        for line in re.findall(r"^#+ (.+)$", target.read_text(), re.M)
                    ]
                    self.assertIn(url.fragment, anchors, (doc, href))

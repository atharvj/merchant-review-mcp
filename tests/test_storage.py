import asyncio
import os
import tempfile
import unittest
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from httpx2 import ASGITransport, AsyncClient
from mcp.server import MCPServer

from investigation.agent import create
from investigation.schema import replay
from review_api.__main__ import install, settings
from review_api.service import Problem, ReviewService, now
from review_api.storage import Filters, SQLite


class Archive(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {"INVESTIGATION_MODEL": "", "WEBSITE_LOCAL_MODEL": ""})
        env.start()
        self.addCleanup(env.stop)
        self.open()

    def open(self):
        self.store = SQLite(self.tmp.name)
        self.addCleanup(self.store.close)
        self.service = ReviewService(store=self.store, delete_token="z" * 40)
        server = MCPServer("test")
        install(server, self.service, settings(8010), master=True)
        self.client = AsyncClient(
            transport=ASGITransport(app=server.streamable_http_app()), base_url="http://localhost:8010"
        )
        self.addAsyncCleanup(self.client.aclose)

    async def test_history_and_isolation(self):
        path = "/v2/investigations"
        request = replay("blocked").model_dump(mode="json")
        headers = {"Idempotency-Key": "example-1"}
        r = await self.client.post(path, json=request, headers=headers)
        self.assertEqual(r.status_code, 202)
        loc = r.headers["location"]
        again = await self.client.post(path, json=request, headers=headers)
        self.assertEqual(again.headers["location"], loc)
        self.assertEqual(
            (
                await self.client.post(path, json=replay("consistent").model_dump(), headers=headers)
            ).status_code,
            409,
        )
        rid = r.json()["run_id"]
        deletion = "/v2/history/" + rid
        auth = {"Authorization": "Bearer " + "z" * 40}
        self.assertEqual((await self.client.delete(deletion, headers=auth)).status_code, 409)
        await asyncio.gather(*self.service.tasks)
        data = (await self.client.get(loc)).json()
        self.assertEqual(data["status"], "partial")
        self.store.close()
        self.open()
        self.assertEqual((await self.client.get(loc)).json(), data)
        self.assertEqual((await self.client.post(path, json=request, headers=headers)).json(), data)
        self.assertFalse(self.service.tasks)
        other = SQLite(self.tmp.name, "other")
        self.addCleanup(other.close)
        self.assertIsNone(other.get(rid))
        key, proof = next(iter(data["result"]["evidence"].items()))
        img = loc + "/evidence/" + key
        self.assertEqual(sha256((await self.client.get(img)).content).hexdigest(), proof["sha256"])
        self.assertIsNone(other.image(rid, key))
        for query, n in [
            ({"status": "completed"}, 0),
            ({"merchant": request["merchant_name"].upper()}, 1),
            ({"since": data["created_at"][:10]}, 1),
            ({"until": "2000-01-01"}, 0),
        ]:
            self.assertEqual(len((await self.client.get(path, params=query)).json()["items"]), n)
        for q in ("limit=101", "offset=-2", "workspace=other", "until=2020-01-01&since=2023-01-01"):
            self.assertEqual((await self.client.get(path + "?" + q)).status_code, 422)
        self.assertEqual((await self.client.delete(deletion)).status_code, 403)
        self.assertEqual(
            (
                await self.client.delete(deletion, headers=auth | {"Origin": "https://bad.example"})
            ).status_code,
            403,
        )
        with self.store.db:
            self.store.db.execute("UPDATE originals SET data=?", (b"bad",))
        self.assertEqual((await self.client.get(img)).status_code, 404)
        self.assertEqual((await self.client.delete(deletion, headers=auth)).status_code, 204)
        self.assertEqual((await self.client.get(loc)).status_code, 404)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM originals").fetchone()[0], 0)

    async def test_shutdown_recovery_retention(self):
        with self.assertRaises(BlockingIOError):
            SQLite(self.tmp.name)
        with self.assertRaises(ValueError):
            SQLite(self.tmp.name, "../escape")
        self.assertEqual((Path(self.tmp.name) / "local/reports.sqlite3").stat().st_mode & 0o077, 0)
        active = self.service.start_master(replay("refunds"))
        await self.service.shutdown()
        self.assertEqual(self.store.get(str(active.run_id)).status, "cancelled")
        for state in ("queued", "running"):
            item = create(replay("consistent"))
            item.status = state
            self.store.reserve(item, None)
        self.store.close()
        self.open()
        self.assertEqual(self.store.get(str(item.run_id)).error, "interrupted")
        page = self.store.list(Filters(limit=2))
        self.assertEqual(page.next_offset, 2)
        self.assertEqual(len(self.store.list(Filters(offset=2)).items), 1)
        self.assertEqual(len(self.store.list(Filters(status="failed")).items), 2)
        with self.store.db:
            self.store.db.execute(
                "UPDATE runs SET updated=? WHERE id=?",
                ((now() - timedelta(days=2)).isoformat(), str(active.run_id)),
            )
        self.store.close()
        kept = SQLite(self.tmp.name, retention_days=1)
        self.addCleanup(kept.close)
        self.assertEqual(len(kept.list(Filters()).items), 2)

    async def test_guards(self):
        with self.assertRaises(ValueError):
            settings(8010, "*.example")
        self.assertIn("review.example", settings(8010, "review.example").allowed_hosts)
        self.assertEqual((await self.client.get("/healthz")).status_code, 200)
        self.assertEqual(
            (await self.client.get("/readyz", headers={"Host": "bad.example"})).status_code, 421
        )
        self.service.storage_failed = True
        self.assertEqual((await self.client.get("/readyz")).status_code, 503)
        with self.assertRaises(Problem):
            self.service.start_master(replay("consistent"))

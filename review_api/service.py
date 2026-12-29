"""Bounded, single-process run storage shared by the local HTTP and MCP interfaces."""

import asyncio
from datetime import datetime, timezone
from hashlib import sha256
from uuid import uuid4

from .contract import ReviewRequest, Run
from .samples import CASES, replay


def now():
    return datetime.now(timezone.utc)


class Problem(Exception):
    def __init__(self, status, code):
        self.status = status
        self.code = code
        super().__init__(code)


class ReviewService:
    def __init__(self, timeout=10, capacity=128):
        self.timeout = timeout
        self.capacity = capacity
        self.runs = {}
        self.images = {}
        self.tasks = set()
        self.website_runs = {}
        self.price_runs = {}
        self.review_runs = {}
        self.website_busy = False
        self.master_runs = {}
        self.master_tasks = {}
        self.master_enabled = False
        self.live_enabled = False
        from investigation.resources import Limits

        self.limits = Limits()

    def start_master(self, request):
        from investigation.agent import Agent

        if not self.master_enabled or (request.mode == "live" and not self.live_enabled):
            raise Problem(503, "live_unavailable")
        if len(self.master_tasks) >= 2:
            raise Problem(503, "busy")
        if len(self.master_runs) >= min(self.capacity, 4):
            old = next((k for k in self.master_runs if k not in self.master_tasks), None)
            if not old:
                raise Problem(503, "busy")
            self.master_runs.pop(old)
            self.images.pop(old, None)
        agent = Agent(request, limits=self.limits)
        key = str(agent.run.run_id)
        self.master_runs[key] = agent.run
        self.images[key] = agent.images
        task = asyncio.create_task(agent.investigate())
        self.master_tasks[key] = task
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        task.add_done_callback(lambda t: self.master_tasks.pop(key, None))
        return agent.run

    def master(self, run_id):
        if run_id not in self.master_runs:
            raise Problem(404, "run_not_found")
        return self.master_runs[run_id]

    async def cancel(self, run_id):
        run = self.master(run_id)
        task = self.master_tasks.get(run_id)
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if run.status == "queued":
                run.status = "cancelled"
                run.updated_at = now()
                for item in run.progress.values():
                    item.state = "cancelled"
        return run

    def start(self, request: ReviewRequest) -> Run:
        if request.mode == "live" and self.live_enabled:
            from investigation.schema import Request

            return self.start_master(Request.model_validate(request.model_dump()))
        if request.mode != "fixture":
            raise Problem(503, "live_unavailable")
        case = CASES[request.case_id]
        supplied = request.model_dump(exclude_unset=True)
        if any(getattr(case, name) != value for name, value in supplied.items()):
            raise Problem(422, "fixture_mismatch")

        # Never evict an active run. The default limit is for local demos only.
        if len(self.runs) >= self.capacity:
            for key, old in self.runs.items():
                if old.status not in ("queued", "running"):
                    del self.runs[key]
                    self.images.pop(key, None)
                    break
            else:
                raise Problem(503, "busy")

        stamp = now()
        run = Run(
            schema_version="1.0",
            run_id=uuid4(),
            request=case,
            created_at=stamp,
            updated_at=stamp,
            status="queued",
            result=None,
            error=None,
        )
        self.runs[str(run.run_id)] = run
        task = asyncio.create_task(self.execute(run))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return run

    async def execute(self, run):
        key = str(run.run_id)
        self.runs[key] = run.model_copy(update={"status": "running", "updated_at": now()})
        try:
            async with asyncio.timeout(self.timeout):
                finished, images = await asyncio.to_thread(
                    replay, run.request, run.run_id, run.created_at, now()
                )
            self.images[key] = images
            self.runs[key] = finished.model_copy(update={"updated_at": now()})
            return
        except TimeoutError:
            error = "timeout"
        except Exception:
            error = "execution_failed"
        self.runs[key] = Run(
            **{**run.model_dump(), "updated_at": now(), "status": "failed", "error": error}
        )

    def get(self, run_id: str) -> Run:
        if run_id in self.master_runs:
            return self.master(run_id)
        if run_id not in self.runs:
            raise Problem(404, "run_not_found")
        return self.runs[run_id]

    async def website(self, request):
        """Keep a small, separate cache for the larger browser evidence sets."""
        from website.agent import investigate

        return await self._specialist(request, investigate, self.website_runs, 75)

    async def analyze_reviews(self, request):
        from reviews.agent import investigate

        return await self._specialist(request, investigate, self.review_runs, 95)

    def get_analysis(self, run_id):
        if run_id not in self.review_runs:
            raise Problem(404, "run_not_found")
        return self.review_runs[run_id]

    async def prices(self, request):
        from pricing.agent import investigate

        return await self._specialist(request, investigate, self.price_runs, 95)

    async def _specialist(self, request, investigate, cache, timeout):
        from playwright.async_api import Error as BrowserError

        kind = (
            "website"
            if cache is self.website_runs
            else "pricing"
            if cache is self.price_runs
            else "reviews"
        )
        if (kind == "website" and self.website_busy) or self.limits.slots[kind].locked():
            raise Problem(503, "busy")
        try:
            async with asyncio.timeout(timeout), self.limits.browsers, self.limits.slots[kind]:
                report, images = await investigate(request)
        except TimeoutError:
            raise Problem(504, "timeout") from None
        except BrowserError:
            raise Problem(503, "browser_unavailable") from None
        if len(cache) >= min(self.capacity, 4):
            oldest = next(iter(cache))
            del cache[oldest]
            self.images.pop(oldest, None)
        key = str(report.run_id)
        cache[key] = report
        self.images[key] = images
        return report

    def get_website(self, run_id):
        if run_id not in self.website_runs:
            raise Problem(404, "run_not_found")
        return self.website_runs[run_id]

    def get_prices(self, run_id):
        if run_id not in self.price_runs:
            raise Problem(404, "run_not_found")
        return self.price_runs[run_id]

    def image(self, run_id: str, evidence_id: str) -> bytes:
        if run_id in self.master_runs:
            run = self.master(run_id)
            if run.status in ("queued", "running"):
                raise Problem(409, "run_pending")
            proof = run.result.evidence.get(evidence_id) if run.result else None
            data = self.images.get(run_id, {}).get(evidence_id)
            if not proof or not data or sha256(data).hexdigest() != proof.sha256:
                raise Problem(404, "image_unavailable")
            return data
        if run_id in self.review_runs:
            result = self.review_runs[run_id]
        elif run_id in self.price_runs:
            result = self.price_runs[run_id]
        elif run_id in self.website_runs:
            result = self.website_runs[run_id]
        else:
            run = self.get(run_id)
            if run.status in ("queued", "running"):
                raise Problem(409, "run_pending")
            result = run.result
        if not result or evidence_id not in result.evidence:
            raise Problem(404, "evidence_not_found")
        ref = result.evidence[evidence_id].image
        data = self.images.get(run_id, {}).get(evidence_id)
        if not ref or not data or sha256(data).hexdigest() != ref.sha256:
            raise Problem(404, "image_unavailable")
        return data

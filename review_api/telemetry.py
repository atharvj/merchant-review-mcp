"""Per-task model accounting. Never store prompts, raw errors or generated text."""

import os
from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter

from .contract import Model


class Inference(Model):
    provider: str | None = None
    identifier: str | None = None
    mode: str = "deterministic"
    attempts: int = 0
    successful: int = 0
    accepted: int = 0
    rejected: int = 0
    fallbacks: int = 0
    seconds: float = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = 0


current = ContextVar("model_metrics", default=None)


def configured():
    m = current.get()
    return (m.identifier if m.provider == "ollama" else None) if m else os.getenv("WEBSITE_LOCAL_MODEL")


@contextmanager
def lane(usage, name, provider=None, tag=None):
    m = usage.models.setdefault(name, Inference())
    if provider is not None:
        m.provider = "ollama" if tag else type(provider).__name__
        m.identifier = tag or type(provider).__name__
        m.cost_usd = 0 if tag else None
    token = current.set(m)
    try:
        yield
    finally:
        current.reset(token)


@contextmanager
def attempt():
    m = current.get()
    start = perf_counter()
    if m:
        m.attempts += 1
        before = m.successful
        m.mode = "assisted"
    try:
        yield
    except BaseException:
        if m:
            m.fallbacks += 1
            if m.successful > before:
                m.rejected += 1
            if not m.accepted:
                m.mode = "fallback"
        raise
    finally:
        if m:
            m.seconds = round(m.seconds + perf_counter() - start, 4)


def inferred(response=None):
    m = current.get()
    if m:
        m.successful += 1
        for key, prop in (("prompt_eval_count", "input_tokens"), ("eval_count", "output_tokens")):
            n = (response or {}).get(key)
            old = getattr(m, prop)
            if isinstance(n, int) and n >= 0 and (old is not None or m.successful == 1):
                setattr(m, prop, (old or 0) + n)
            else:
                setattr(m, prop, None)


def decision(accepted):
    m = current.get()
    if m:
        m.accepted += int(accepted)
        m.rejected += int(not accepted)

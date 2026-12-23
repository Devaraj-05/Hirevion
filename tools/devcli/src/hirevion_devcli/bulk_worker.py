"""The processes of `hv load-resumes` (ADR-0132): the real API, and the real background workers with
a stand-in for the AI vendor. The stand-in answers as a perfect reader would, but takes a real
vendor's time, refuses calls beyond its limit a minute and sometimes fails. Each process writes
down how much memory it uses.

    python -m hirevion_devcli.bulk_worker api|worker"""

from __future__ import annotations

import asyncio
import json
import math
import os
import random
import re
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import select

from hirevion_core.ai import AiServices, build_ai
from hirevion_core.ai.mock import PROVIDER, MockEmbeddings, MockLLM, MockOCR
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import (
    AiContext,
    AiUnavailable,
    ChatMessage,
    Embeddings,
    LlmResult,
    OcrPage,
    Tier,
    Usage,
)
from hirevion_core.db.session import Database
from hirevion_core.documents import resume
from hirevion_core.mail.runner import run_workers
from hirevion_core.models import Document
from hirevion_core.screening import evidence
from hirevion_core.settings import load_core_settings

from .screening_eval import LexicalReader, bag

MEMORY = "hv:bulk:memory"
# A call's usual time in seconds, and how far it spreads (the standard deviation of its logarithm).
TIMES = {
    resume.PURPOSE: (6.0, 0.35),
    evidence.PURPOSE: (8.0, 0.35),
    "resume.ocr": (4.0, 0.3),
    "embedding": (0.4, 0.4),
}
FAILS = 0.005
QUICK_RETRIES = (1.0, 2.0)
"""The vendor's library asks again twice before it gives up."""


def resident_bytes() -> int:
    """This process's memory in use."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                *((f"size_{number}", ctypes.c_size_t) for number in range(8)),
            ]

        counters = Counters(cb=ctypes.sizeof(Counters))
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        read = kernel.K32GetProcessMemoryInfo
        read.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        read(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
        return int(counters.size_1)  # WorkingSetSize
    found = re.search(r"VmRSS:\s+(\d+) kB", Path("/proc/self/status").read_text(encoding="ascii"))
    return int(found.group(1)) * 1024 if found else 0


async def report_memory(redis: Redis, role: str, every: float = 2.0) -> None:
    peak = 0
    name = f"{role}:{os.getpid()}"
    while True:
        now = resident_bytes()
        peak = max(peak, now)
        await redis.hset(MEMORY, name, json.dumps({"now": now, "peak": peak, "at": time.time()}))
        await asyncio.sleep(every)


class Vendor:
    """What a real vendor does to a caller."""

    def __init__(self, redis: Redis, per_minute: int, speed: float = 1.0) -> None:
        self.redis = redis
        self.per_minute = per_minute
        self.speed = speed
        self.random = random.Random()  # noqa: S311

    async def _asked(self) -> None:
        minute = f"hv:bulk:calls:{int(time.time() // 60)}"
        calls = int(await self.redis.incr(minute))
        await self.redis.expire(minute, 180)
        if calls > self.per_minute:
            await self.redis.incr("hv:bulk:refused")
            raise AiUnavailable("the vendor answered 429")
        if self.random.random() < FAILS:
            await self.redis.incr("hv:bulk:failed")
            raise AiUnavailable("the vendor answered 503")

    async def answer(self, kind: str) -> None:
        for wait in (*QUICK_RETRIES, None):
            try:
                await self._asked()
                break
            except AiUnavailable:
                if wait is None:
                    raise
                await asyncio.sleep(wait * self.speed)
        usual, spread = TIMES.get(kind, TIMES["embedding"])
        await asyncio.sleep(usual * self.speed * math.exp(self.random.gauss(0, spread)))


class Known:
    """Who each document is about, by its file."""

    def __init__(self, db: Database, manifest: Path) -> None:
        self.db = db
        self.manifest: dict[str, dict[str, Any]] = json.loads(manifest.read_text(encoding="utf-8"))

    async def of(self, ctx: AiContext) -> Mapping[str, Any]:
        async with self.db.tenant(ctx.organization_id) as session:
            sha = await session.scalar(
                select(Document.sha256).where(Document.id == UUID(ctx.input_refs["document"]))
            )
        return self.manifest.get(str(sha), {})


def _line(text_lines: Sequence[str], *parts: str) -> str | None:
    return next((line for line in text_lines if all(part in line for part in parts)), None)


def answer(truth: Mapping[str, Any], text: str) -> dict[str, Any]:
    """The parse a perfect reader would give, each item quoted from the text it was sent."""
    text_lines = [line.strip() for line in text.splitlines() if line.strip()]

    def quoted(value: str) -> dict[str, str] | None:
        return {"value": value, "quote": value} if value in text else None

    phone = re.search(r"\+?[\d][\d \-]{8,}\d", text)
    positions = []
    for job in [*truth["positions"], *truth.get("internships", [])]:
        line = _line(text_lines, job["title"], job["company"])
        if line is None:
            continue
        after = text_lines[text_lines.index(line) + 1 :]
        duties: list[dict[str, str]] = []
        for own in after:
            if not own.startswith(("- ", "Tech stack:")) or len(duties) == 15:
                break
            duties.append({"text": own.removeprefix("- "), "quote": own})
        positions.append(
            {
                "company": job["company"],
                "title": job["title"],
                "start": str(job["start"]),
                "end": None if job["end"] is None else str(job["end"]),
                "current": job["end"] is None,
                "quote": line,
                "responsibilities": duties,
                "technologies": [
                    name for name in job["technologies"] if name in line + str(duties)
                ],
            }
        )
    skills = [
        {"name": name, "quote": line}
        for name in truth["skills"]
        if (line := _line(text_lines, name))
    ]
    education = [
        {"institution": school, "degree": degree, "quote": line}
        for school, degree in zip(truth["institutions"], truth["degrees"], strict=True)
        if (line := _line(text_lines, school))
    ]
    return {
        "name": quoted(truth["name"]),
        "email": quoted(truth["email"]),
        "phone": {"value": phone.group(), "quote": phone.group()} if phone else None,
        "location": quoted(truth["location"]),
        "summary": quoted(truth["summary"]),
        "skills": skills,
        "positions": positions,
        "education": education,
        "certifications": [{"name": c, "quote": c} for c in truth["certifications"] if c in text],
        "languages": [{"name": one, "quote": one} for one in truth["languages"] if one in text],
    }


class SlowLLM(MockLLM):
    def __init__(self, inner: MockLLM, vendor: Vendor, known: Known) -> None:
        super().__init__(inner.recorder, inner.settings)
        self.vendor, self.known = vendor, known
        self.reader = LexicalReader()

    async def complete[T: BaseModel](
        self,
        ctx: AiContext,
        messages: Sequence[ChatMessage],
        schema: type[T],
        tier: Tier = "strong",
    ) -> LlmResult[T]:
        async def run() -> LlmResult[T]:
            await self.vendor.answer(ctx.purpose)
            sent = messages[-1]["content"]
            if ctx.purpose == resume.PURPOSE:
                truth = (await self.known.of(ctx)).get("truth")
                given: Any = answer(truth, sent) if truth else {}
            else:
                given = self.reader(messages)
            value = schema.model_validate(given)
            asked = sum(len(message["content"]) for message in messages)
            asked += len(json.dumps(schema.model_json_schema()))
            return LlmResult(value, "mock-llm", asked // 4, len(value.model_dump_json()) // 4)

        return await self.recorder.call(
            ctx,
            "llm",
            PROVIDER,
            "mock-llm",
            run,
            lambda r: Usage(r.input_tokens, r.output_tokens, model_version=r.model),
            lambda r: r.value.model_dump(mode="json"),
        )


class SlowEmbeddings(MockEmbeddings):
    def __init__(self, inner: MockEmbeddings, vendor: Vendor) -> None:
        super().__init__(inner.recorder, inner.settings)
        self.vendor = vendor

    async def embed(self, ctx: AiContext, texts: Sequence[str]) -> Embeddings:
        async def run() -> Embeddings:
            await self.vendor.answer("embedding")
            vectors = bag(texts, self.settings.embedding_dimensions)
            return Embeddings(vectors, self.model, max(1, sum(len(text) for text in texts) // 4))

        return await self.recorder.call(
            ctx,
            "embedding",
            PROVIDER,
            self.model,
            run,
            lambda r: Usage(input_tokens=r.input_tokens, model_version=r.model),
            lambda r: {"count": len(r.vectors)},
        )


class SlowOCR(MockOCR):
    def __init__(self, inner: MockOCR, vendor: Vendor, known: Known) -> None:
        super().__init__(inner.recorder, inner.settings)
        self.vendor, self.known = vendor, known

    async def read_page(self, ctx: AiContext, image: bytes, content_type: str) -> OcrPage:
        async def run() -> OcrPage:
            await self.vendor.answer(ctx.purpose)
            return OcrPage((await self.known.of(ctx)).get("text", ""), 0.97, "mock-vision")

        return await self.recorder.call(
            ctx,
            "ocr",
            PROVIDER,
            "mock-vision",
            run,
            # A page this size is about a thousand tokens for today's vision models.
            lambda r: Usage(1_000, len(r.text) // 4, model_version=r.model),
            lambda r: {"characters": len(r.text), "confidence": r.confidence},
        )


def slow_ai(vendor: Vendor, manifest: Path) -> Callable[[Database], AiServices]:
    def make(db: Database) -> AiServices:
        ai = build_ai(AiSettings(profile="mock"), db)  # type: ignore[call-arg]
        if not (
            isinstance(ai.llm, MockLLM)
            and isinstance(ai.embeddings, MockEmbeddings)
            and isinstance(ai.ocr, MockOCR)
        ):
            raise TypeError("the stand-ins take the mock AI's place")
        known = Known(db, manifest)
        return replace(
            ai,
            llm=SlowLLM(ai.llm, vendor, known),
            embeddings=SlowEmbeddings(ai.embeddings, vendor),
            ocr=SlowOCR(ai.ocr, vendor, known),
        )

    return make


async def work() -> None:
    core = load_core_settings()
    redis = Redis.from_url(core.valkey_url())
    vendor = Vendor(
        redis, int(os.environ["HV_BULK_PER_MINUTE"]), float(os.environ.get("HV_BULK_SPEED", "1"))
    )
    memory = asyncio.create_task(report_memory(redis, "worker"))
    try:
        ai = slow_ai(vendor, Path(os.environ["HV_BULK_MANIFEST"]))
        await run_workers(core, asyncio.Event(), ai=ai)
    finally:
        memory.cancel()
        await redis.aclose()


async def serve(port: int) -> None:
    import uvicorn

    redis = Redis.from_url(load_core_settings().valkey_url())
    memory = asyncio.create_task(report_memory(redis, "api"))
    try:
        config = uvicorn.Config(
            "hirevion_api.main:app", host="127.0.0.1", port=port, access_log=False
        )
        await uvicorn.Server(config).serve()
    finally:
        memory.cancel()
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(serve(int(sys.argv[2])) if sys.argv[1] == "api" else work())

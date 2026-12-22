"""The live interview's connection to its AI vendor stays open between answers (Q22, ADR-0113)."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from pydantic import SecretStr

from hirevion_core.ai import AiServices
from hirevion_core.ai.fallback import Fallback
from hirevion_core.ai.openai_compat import KEEP_ALIVE_SECONDS, OpenAICompatible
from hirevion_core.ai.routing import PurposeRouter
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import AiContext
from hirevion_core.engine.analysis import AnswerAnalysis

ANSWER = {"correctness": 0.5, "completeness": 0.5, "depth": 0.5, "quality": "partial"}


class Recorder:
    """Runs the call and writes nothing down."""

    async def call(self, *call: Any) -> Any:
        _ctx, _service, _provider, _model, run, _usage, _output = call
        return await run()


def served_at(url: str) -> OpenAICompatible:
    settings = AiSettings(profile="dev", gemini_api_key=SecretStr("test-key"), gemini_base_url=url)
    return OpenAICompatible(settings, Recorder(), "gemini")  # type: ignore[arg-type]


class Vendor:
    """An OpenAI-compatible server that counts the connections it is given."""

    def __init__(self) -> None:
        self.connections = 0
        self.paths: list[str] = []

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        while head := await self._head(reader):
            lines = head.split("\r\n")
            self.paths.append(lines[0].split(" ")[1])
            size = next((int(x[15:]) for x in lines if x.lower().startswith("content-length:")), 0)
            await reader.readexactly(size)
            reply: dict[str, Any] = {"object": "list", "data": []}
            if "chat" in self.paths[-1]:
                message = {"role": "assistant", "content": json.dumps(ANSWER)}
                choice = {"index": 0, "finish_reason": "stop", "message": message}
                reply = {"id": "1", "object": "chat.completion", "created": 1, "model": "m"}
                reply["choices"] = [choice]
            body = json.dumps(reply).encode()
            writer.write(
                b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\n"
                + f"content-length: {len(body)}\r\n\r\n".encode()
                + body
            )
            await writer.drain()

    @staticmethod
    async def _head(reader: asyncio.StreamReader) -> str:
        try:
            return (await reader.readuntil(b"\r\n\r\n")).decode()
        except asyncio.IncompleteReadError:
            return ""


async def test_an_answer_finds_the_connection_open() -> None:
    vendor = Vendor()
    server = await asyncio.start_server(vendor.serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    model = served_at(f"http://127.0.0.1:{port}/v1")
    try:
        await model.warm()
        await model.warm()  # it was opened a moment ago
        assert vendor.paths == ["/v1/models"]
        await model.complete(
            AiContext(uuid4(), "interview.answer_analysis"),
            [{"role": "user", "content": "x"}],
            AnswerAnalysis,
            tier="fast",
        )
        assert vendor.connections == 1
        assert vendor.paths[1:] == ["/v1/chat/completions"]
    finally:
        await model.aclose()
        server.close()
    assert KEEP_ALIVE_SECONDS >= 180  # longer than any spoken answer


async def test_a_vendor_that_is_down_does_not_stop_the_interview() -> None:
    model = served_at("http://127.0.0.1:9/v1")
    await model.warm()
    await model.aclose()


async def test_only_the_live_interviews_own_vendor_is_warmed() -> None:
    warmed: list[str] = []

    def vendor(name: str) -> Any:
        async def warm() -> None:
            warmed.append(name)

        return SimpleNamespace(warm=warm)

    def services(llm: Any) -> AiServices:
        return AiServices(llm, *[SimpleNamespace()] * 5)  # type: ignore[arg-type]

    both = Fallback(vendor("interview"), vendor("backup"))
    await services(PurposeRouter(vendor("screening"), both)).warm()
    assert warmed == ["interview"]
    await services(SimpleNamespace()).warm()  # the mock profile has nothing to open

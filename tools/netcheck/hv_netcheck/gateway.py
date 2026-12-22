"""Runs inside the test's own containers, with nothing but the standard library.

`forward` stands between the two people and the media server, as a home router does: everything
the test sends passes through it, so one `tc` rule on its way out slows the voice and the uploads
together. `sink` takes the uploads, counts them and keeps nothing.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

RECEIVED = Path("/tmp/received")  # noqa: S108 (inside a container of its own)


class Back(asyncio.DatagramProtocol):
    """The router's side of one sender's packets: what comes back goes to that sender."""

    def __init__(self, front: asyncio.DatagramTransport, sender: Any) -> None:
        self.front, self.sender = front, sender

    def datagram_received(self, data: bytes, addr: Any) -> None:
        self.front.sendto(data, self.sender)

    def error_received(self, exc: Exception) -> None:
        print(f"udp: {exc}", flush=True)


class Front(asyncio.DatagramProtocol):
    def __init__(self, host: str, port: int) -> None:
        self.target = (host, port)
        self.backs: dict[Any, asyncio.DatagramTransport] = {}
        self.waiting: dict[Any, list[bytes]] = {}
        self.tasks: set[asyncio.Task[None]] = set()

    def connection_made(self, transport: Any) -> None:
        self.transport: asyncio.DatagramTransport = transport

    def datagram_received(self, data: bytes, addr: Any) -> None:
        back = self.backs.get(addr)
        if back is not None:
            back.sendto(data)
        elif addr in self.waiting:
            self.waiting[addr].append(data)
        else:
            self.waiting[addr] = [data]
            task = asyncio.ensure_future(self._open(addr))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)

    async def _open(self, addr: Any) -> None:
        loop = asyncio.get_running_loop()
        back, _ = await loop.create_datagram_endpoint(
            lambda: Back(self.transport, addr), remote_addr=self.target
        )
        self.backs[addr] = back
        for data in self.waiting.pop(addr):
            back.sendto(data)


async def _pump(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65_536):
            writer.write(data)
            await writer.drain()
    except ConnectionError:
        pass
    finally:
        writer.close()


async def _tcp(port: int, host: str, target: int) -> None:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            back_reader, back_writer = await asyncio.open_connection(host, target)
        except OSError as failed:
            print(f"tcp {host}:{target}: {failed}", flush=True)
            writer.close()
            return
        await asyncio.gather(_pump(reader, back_writer), _pump(back_reader, writer))

    server = await asyncio.start_server(handle, "0.0.0.0", port)  # noqa: S104 (a container)
    await server.serve_forever()


async def forward(media: str, signal_port: int, udp_port: int, sink_host: str, sink: int) -> None:
    loop = asyncio.get_running_loop()
    await loop.create_datagram_endpoint(
        lambda: Front(media, udp_port),
        local_addr=("0.0.0.0", udp_port),  # noqa: S104 (a container)
    )
    print("ready", flush=True)
    await asyncio.gather(_tcp(signal_port, media, signal_port), _tcp(sink, sink_host, sink))


async def take(port: int) -> None:
    total = 0

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal total
        try:
            while data := await reader.read(65_536):
                total += len(data)
        except ConnectionError:
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "0.0.0.0", port)  # noqa: S104 (a container)
    print("ready", flush=True)
    async with server:
        while True:
            RECEIVED.write_text(str(total))
            await asyncio.sleep(0.2)


if __name__ == "__main__":
    if sys.argv[1] == "forward":
        media, signal, udp, sink_host, sink = sys.argv[2:7]
        asyncio.run(forward(media, int(signal), int(udp), sink_host, int(sink)))
    else:
        asyncio.run(take(int(sys.argv[2])))

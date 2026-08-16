"""Shared proxy helpers."""

from __future__ import annotations

import asyncio
import socket
import struct


async def open_connection(host: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Open a TCP connection to host:port."""
    return await asyncio.open_connection(host, port)


async def bidirectional_relay(
    a_reader: asyncio.StreamReader,
    a_writer: asyncio.StreamWriter,
    b_reader: asyncio.StreamReader,
    b_writer: asyncio.StreamWriter,
) -> None:
    async def forward(
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                writer.write(data)
                await writer.drain()
        except (asyncio.CancelledError, ConnectionResetError, BrokenPipeError):
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    await asyncio.gather(
        forward(a_reader, b_writer),
        forward(b_reader, a_writer),
    )


def pack_address(host: str, port: int) -> bytes:
    """Pack host/port for SOCKS5 reply."""
    try:
        packed = socket.inet_aton(host)
        return b"\x01" + packed + struct.pack("!H", port)
    except OSError:
        host_bytes = host.encode("idna")
        return b"\x03" + bytes([len(host_bytes)]) + host_bytes + struct.pack("!H", port)

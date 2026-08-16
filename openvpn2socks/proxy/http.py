"""Minimal HTTP CONNECT proxy."""

from __future__ import annotations

import asyncio

from .common import bidirectional_relay, open_connection


async def _handle_client(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
) -> None:
    try:
        request_line = await reader.readline()
        if not request_line:
            return

        parts = request_line.decode("latin-1", errors="replace").strip().split()
        if len(parts) < 3:
            return

        method, target, _version = parts[0], parts[1], parts[2]
        if method.upper() != "CONNECT":
            writer.write(b"HTTP/1.1 405 Method Not Allowed\r\nConnection: close\r\n\r\n")
            await writer.drain()
            return

        if ":" in target:
            host, port_str = target.rsplit(":", 1)
            port = int(port_str)
        else:
            host, port = target, 443

        while True:
            line = await reader.readline()
            if line in (b"\r\n", b"\n", b""):
                break

        try:
            remote_reader, remote_writer = await open_connection(host, port)
        except OSError as exc:
            print(f"HTTP: connect to {host}:{port} failed: {exc}", flush=True)
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n")
            await writer.drain()
            return

        writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        await writer.drain()

        await bidirectional_relay(reader, writer, remote_reader, remote_writer)
    except (asyncio.IncompleteReadError, ConnectionResetError, BrokenPipeError, ValueError):
        pass
    finally:
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass


async def serve(host: str, port: int) -> asyncio.Server:
    return await asyncio.start_server(_handle_client, host, port)

"""Minimal SOCKS5 proxy (CONNECT, no auth)."""

from __future__ import annotations

import asyncio
import socket
import struct

from .common import bidirectional_relay, open_connection, pack_address


async def _handle_client(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
) -> None:
    try:
        header = await reader.readexactly(2)
        if header[0] != 0x05:
            return

        methods = await reader.readexactly(header[1])
        if 0x00 not in methods:
            writer.write(b"\x05\xFF")
            await writer.drain()
            return

        writer.write(b"\x05\x00")
        await writer.drain()

        request = await reader.readexactly(4)
        if request[1] != 0x01:  # CONNECT only
            writer.write(b"\x05\x07\x00\x01" + b"\x00" * 6)
            await writer.drain()
            return

        atyp = request[3]
        if atyp == 0x01:
            addr_bytes = await reader.readexactly(4)
            host = ".".join(str(b) for b in addr_bytes)
        elif atyp == 0x03:
            length = (await reader.readexactly(1))[0]
            host = (await reader.readexactly(length)).decode("idna")
        elif atyp == 0x04:
            addr_bytes = await reader.readexactly(16)
            host = socket.inet_ntop(socket.AF_INET6, addr_bytes)
        else:
            writer.write(b"\x05\x08\x00\x01" + b"\x00" * 6)
            await writer.drain()
            return

        port = struct.unpack("!H", await reader.readexactly(2))[0]

        try:
            remote_reader, remote_writer = await open_connection(host, port)
        except OSError as exc:
            print(f"SOCKS5: connect to {host}:{port} failed: {exc}", flush=True)
            writer.write(b"\x05\x05\x00\x01" + b"\x00" * 6)
            await writer.drain()
            return

        local = remote_writer.get_extra_info("sockname")
        bind_host = local[0] if local else "0.0.0.0"
        bind_port = local[1] if local else 0

        writer.write(b"\x05\x00\x00" + pack_address(bind_host, bind_port))
        await writer.drain()

        await bidirectional_relay(reader, writer, remote_reader, remote_writer)
    except (asyncio.IncompleteReadError, ConnectionResetError, BrokenPipeError):
        pass
    finally:
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass


async def serve(host: str, port: int) -> asyncio.Server:
    return await asyncio.start_server(_handle_client, host, port)

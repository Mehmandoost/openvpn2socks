"""Host-side TCP relay from localhost into the namespace."""

from __future__ import annotations

import asyncio


async def _pipe(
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


async def _handle_client(
    client_reader: asyncio.StreamReader,
    client_writer: asyncio.StreamWriter,
    remote_host: str,
    remote_port: int,
) -> None:
    try:
        remote_reader, remote_writer = await asyncio.open_connection(
            remote_host,
            remote_port,
        )
    except OSError:
        client_writer.close()
        await client_writer.wait_closed()
        return

    await asyncio.gather(
        _pipe(client_reader, remote_writer),
        _pipe(remote_reader, client_writer),
    )


async def serve(
    listen_host: str,
    listen_port: int,
    remote_host: str,
    remote_port: int,
) -> asyncio.Server:
    return await asyncio.start_server(
        lambda r, w: _handle_client(r, w, remote_host, remote_port),
        listen_host,
        listen_port,
    )


async def serve_many(
    listen_host: str,
    remote_host: str,
    socks_port: int,
    http_port: int,
) -> tuple[asyncio.Server, asyncio.Server]:
    socks = await serve(listen_host, socks_port, remote_host, socks_port)
    http = await serve(listen_host, http_port, remote_host, http_port)
    return socks, http

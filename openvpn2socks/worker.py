"""Worker process that runs inside the network namespace."""

from __future__ import annotations

import argparse
import asyncio
import signal
import subprocess
import sys
from pathlib import Path

from openvpn2socks import netns
from openvpn2socks import openvpn as ovpn
from openvpn2socks.netns import NetnsConfig
from openvpn2socks.proxy import http, socks5


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="OpenVPN2Socks namespace worker")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--auth-file", type=Path, default=None)
    parser.add_argument("--netns-name", default=NetnsConfig.name)
    parser.add_argument("--socks-port", type=int, default=1080)
    parser.add_argument("--http-port", type=int, default=8080)
    parser.add_argument("--bind", default="0.0.0.0", help="Bind address inside namespace")
    return parser.parse_args(argv)


async def _run_proxies(
    bind: str,
    socks_port: int,
    http_port: int,
    proc: subprocess.Popen[str],
) -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    def request_stop() -> None:
        stop.set()
        if proc.poll() is None:
            proc.terminate()

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, request_stop)

    socks_server = await socks5.serve(bind, socks_port)
    http_server = await http.serve(bind, http_port)

    async with socks_server, http_server:
        await stop.wait()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.config.is_file():
        print(f"Config not found: {args.config}", file=sys.stderr)
        return 1

    cfg = NetnsConfig(name=args.netns_name)
    proc = ovpn.start(args.config, auth_file=args.auth_file)

    try:
        session = ovpn.wait_until_ready(proc)
        resolv = netns.update_dns(cfg, session.dns_servers)
        print(f"OpenVPN connected on {session.tun_device}", flush=True)
        if session.dns_servers:
            print(f"Using VPN DNS: {', '.join(session.dns_servers)}", flush=True)
        print(f"Namespace resolv.conf: {resolv.read_text().strip()}", flush=True)
        print(
            f"Proxy servers listening on {args.bind}:{args.socks_port} (SOCKS5) "
            f"and {args.bind}:{args.http_port} (HTTP)",
            flush=True,
        )
        asyncio.run(_run_proxies(args.bind, args.socks_port, args.http_port, proc))
    except (RuntimeError, TimeoutError) as exc:
        print(exc, file=sys.stderr)
        return 1
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

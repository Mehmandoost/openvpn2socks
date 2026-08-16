"""CLI entry point."""

from __future__ import annotations

import argparse
import asyncio
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

from openvpn2socks import netns, relay
from openvpn2socks.netns import NetnsConfig


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="openvpn2socks",
        description=(
            "Connect to an OpenVPN server inside an isolated network namespace "
            "and expose SOCKS5 / HTTP CONNECT proxies on localhost."
        ),
    )
    parser.add_argument(
        "--config",
        "-c",
        type=Path,
        required=True,
        help="Path to OpenVPN client configuration file",
    )
    parser.add_argument(
        "--auth-file",
        type=Path,
        default=None,
        help="Optional username/password file for --auth-user-pass",
    )
    parser.add_argument(
        "--socks-port",
        type=int,
        default=1080,
        help="Local SOCKS5 proxy port (default: 1080)",
    )
    parser.add_argument(
        "--http-port",
        type=int,
        default=8080,
        help="Local HTTP CONNECT proxy port (default: 8080)",
    )
    parser.add_argument(
        "--listen",
        default="127.0.0.1",
        help="Host address to bind local proxies on (default: 127.0.0.1)",
    )
    return parser.parse_args(argv)


def _require_root() -> None:
    if os.geteuid() != 0:
        print("openvpn2socks must be run as root (sudo).", file=sys.stderr)
        raise SystemExit(1)


def _require_openvpn() -> None:
    if subprocess.run(["which", "openvpn"], capture_output=True).returncode != 0:
        print("openvpn is not installed or not in PATH.", file=sys.stderr)
        raise SystemExit(1)


def _subnet(cfg: NetnsConfig) -> str:
    return f"{cfg.host_ip.rsplit('.', 1)[0]}.0/24"


def _enable_forwarding(cfg: NetnsConfig) -> None:
    netns.run(["sysctl", "-w", "net.ipv4.ip_forward=1"])
    subnet = _subnet(cfg)
    if (
        netns.run(
            ["iptables", "-t", "nat", "-C", "POSTROUTING", "-s", subnet, "-j", "MASQUERADE"],
            check=False,
        ).returncode
        != 0
    ):
        netns.run(["iptables", "-t", "nat", "-A", "POSTROUTING", "-s", subnet, "-j", "MASQUERADE"])


def _disable_forwarding(cfg: NetnsConfig) -> None:
    netns.run(
        ["iptables", "-t", "nat", "-D", "POSTROUTING", "-s", _subnet(cfg), "-j", "MASQUERADE"],
        check=False,
    )


def _worker_command(args: argparse.Namespace, cfg: NetnsConfig) -> list[str]:
    cmd = [
        sys.executable,
        "-m",
        "openvpn2socks.worker",
        "--config",
        str(args.config.resolve()),
        "--netns-name",
        cfg.name,
        "--socks-port",
        str(args.socks_port),
        "--http-port",
        str(args.http_port),
    ]
    if args.auth_file is not None:
        cmd.extend(["--auth-file", str(args.auth_file.resolve())])
    return cmd


def _drain_worker_output(proc: subprocess.Popen[str]) -> None:
    assert proc.stdout is not None
    for line in proc.stdout:
        print(line, end="", flush=True)


def _stop_worker(worker: subprocess.Popen[str]) -> None:
    if worker.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(worker.pid), signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        worker.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(worker.pid), signal.SIGKILL)
        except ProcessLookupError:
            pass
        worker.wait(timeout=2)


async def _run_until_signal(
    args: argparse.Namespace,
    cfg: NetnsConfig,
    worker: subprocess.Popen[str],
) -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    def request_stop() -> None:
        stop.set()
        _stop_worker(worker)

    loop.add_signal_handler(signal.SIGINT, request_stop)
    loop.add_signal_handler(signal.SIGTERM, request_stop)

    socks_server, http_server = await relay.serve_many(
        args.listen,
        cfg.ns_ip,
        args.socks_port,
        args.http_port,
    )

    async with socks_server, http_server:
        await stop.wait()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    _require_root()
    _require_openvpn()

    if not args.config.is_file():
        print(f"Config not found: {args.config}", file=sys.stderr)
        return 1
    if args.auth_file is not None and not args.auth_file.is_file():
        print(f"Auth file not found: {args.auth_file}", file=sys.stderr)
        return 1

    cfg = NetnsConfig()
    worker: subprocess.Popen[str] | None = None
    log_thread: threading.Thread | None = None

    try:
        print("Setting up isolated network namespace...")
        netns.setup(cfg)
        resolv = Path("/etc/netns") / cfg.name / "resolv.conf"
        if resolv.is_file():
            print(f"Bootstrap DNS: {resolv.read_text().strip()}")
        _enable_forwarding(cfg)

        worker = subprocess.Popen(
            ["ip", "netns", "exec", cfg.name, *_worker_command(args, cfg)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            preexec_fn=os.setsid,
        )

        assert worker.stdout is not None
        while True:
            line = worker.stdout.readline()
            if not line:
                break
            print(line, end="", flush=True)
            if "Proxy servers listening" in line:
                break

        if worker.poll() is not None:
            remaining = worker.stdout.read()
            if remaining:
                print(remaining, end="")
            print("\nOpenVPN failed to connect. Check the log above.", file=sys.stderr)
            return 1

        log_thread = threading.Thread(target=_drain_worker_output, args=(worker,), daemon=True)
        log_thread.start()

        print(
            f"\nReady.\n"
            f"  SOCKS5: socks5://{args.listen}:{args.socks_port}\n"
            f"  HTTP:   http://{args.listen}:{args.http_port}\n"
            f"\nPress Ctrl+C to stop.\n"
        )

        asyncio.run(_run_until_signal(args, cfg, worker))
    except KeyboardInterrupt:
        pass
    finally:
        if worker is not None:
            _stop_worker(worker)
        _disable_forwarding(cfg)
        netns.teardown(cfg)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

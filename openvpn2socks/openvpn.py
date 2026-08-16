"""OpenVPN process management."""

from __future__ import annotations

import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

_PUSH_DNS = re.compile(r"dhcp-option DNS (\S+)")
_ROUTE_GATEWAY = re.compile(r"route-gateway (\S+)")


@dataclass(frozen=True)
class OpenVPNSession:
    tun_device: str
    dns_servers: list[str]


def start(config: Path, *, auth_file: Path | None = None) -> subprocess.Popen[str]:
    """Launch OpenVPN in the current network namespace."""
    cmd = [
        "openvpn",
        "--config",
        str(config),
        "--dev",
        "tun",
        "--persist-tun",
        "--verb",
        "3",
    ]
    if auth_file is not None:
        cmd.extend(["--auth-user-pass", str(auth_file)])

    return subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def _parse_dns(line: str, collected: list[str]) -> None:
    for match in _PUSH_DNS.finditer(line):
        server = match.group(1)
        if server not in collected:
            collected.append(server)
    gateway = _ROUTE_GATEWAY.search(line)
    if gateway and gateway.group(1) not in collected:
        collected.append(gateway.group(1))


def wait_until_ready(
    proc: subprocess.Popen[str],
    *,
    timeout: float = 120.0,
    poll_interval: float = 0.5,
) -> OpenVPNSession:
    """Wait until OpenVPN reports a successful connection."""
    deadline = time.monotonic() + timeout
    output: list[str] = []
    dns_servers: list[str] = []
    tun_device = "tun0"

    while time.monotonic() < deadline:
        if proc.poll() is not None:
            tail = "".join(output[-50:])
            raise RuntimeError(f"OpenVPN exited early:\n{tail}")

        line = proc.stdout.readline() if proc.stdout else ""
        if line:
            output.append(line)
            print(line, end="", flush=True)
            _parse_dns(line, dns_servers)

            if "TUN/TAP device" in line and "opened" in line:
                parts = line.split()
                for idx, part in enumerate(parts):
                    if part == "device" and idx + 1 < len(parts):
                        tun_device = parts[idx + 1]
                        break

            if "Initialization Sequence Completed" in line:
                return OpenVPNSession(tun_device=tun_device, dns_servers=dns_servers)

        if not line:
            time.sleep(poll_interval)

    tail = "".join(output[-50:])
    raise TimeoutError(f"Timed out waiting for OpenVPN:\n{tail}")

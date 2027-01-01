"""Which address the boards should use: the machine's LAN IPs (VPNs skipped)."""

from __future__ import annotations

import re
import socket
import subprocess
from pathlib import Path
from typing import Optional

# The board's local settings — read only to show its PROCESSOR_HOST at start-up.
BOARD_CONFIG = Path(__file__).resolve().parent.parent / "display-controller" / "config.h"
# An uncommented `constexpr const char* PROCESSOR_HOST = "…";` line.
PROCESSOR_HOST_LINE = re.compile(r'^\s*constexpr\s+const\s+char\s*\*\s*PROCESSOR_HOST\s*=\s*"([^"]*)"', re.M)

# Interface name prefixes that are tunnels/virtual, never the LAN the boards are on.
VIRTUAL_IFACE_PREFIXES = (
    "lo", "utun", "tun", "tap", "wg", "ppp", "ipsec", "tailscale",
    "zt", "docker", "veth", "br-", "virbr", "awdl", "llw", "gif", "stf",
)


def local_ip() -> str:
    """IP of the interface used for internet traffic (may be a VPN tunnel)."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        return ip
    except OSError:
        return "127.0.0.1"


def _is_private_ipv4(ip: str) -> bool:
    try:
        a, b = (int(part) for part in ip.split(".")[:2])
    except ValueError:
        return False
    return a == 10 or (a == 172 and 16 <= b <= 31) or (a == 192 and b == 168)


def _parse_ifconfig(output: str) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    iface = ""
    for line in output.splitlines():
        header = re.match(r"^(\S+?):? ", line)
        if header and not line.startswith(("\t", " ")):
            iface = header.group(1)
        addr = re.search(r"\binet (?:addr:)?(\d+\.\d+\.\d+\.\d+)", line)
        if addr and iface:
            pairs.append((iface, addr.group(1)))
    return pairs


def _parse_ip_addr(output: str) -> list[tuple[str, str]]:
    # "2: wlan0    inet 192.168.1.20/24 ..."
    return [
        (match.group(1), match.group(2))
        for match in re.finditer(r"^\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+)", output, re.M)
    ]


def _interface_ipv4s() -> list[tuple[str, str]]:
    """(interface, ipv4) pairs from ifconfig (macOS) or `ip` (Linux / Raspberry Pi)."""
    commands = ((["ifconfig"], _parse_ifconfig), (["ip", "-4", "-o", "addr", "show"], _parse_ip_addr))
    for command, parse in commands:
        try:
            output = subprocess.run(command, capture_output=True, text=True, timeout=2, check=True).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        pairs = parse(output)
        if pairs:
            return pairs
    return []


def board_config_host() -> Optional[str]:
    """PROCESSOR_HOST from display-controller/config.h, or None if there's no such file.

    Only the file: the board may still run an older flash.
    """
    try:
        match = PROCESSOR_HOST_LINE.search(BOARD_CONFIG.read_text(encoding="utf-8"))
    except OSError:
        return None
    return match.group(1) if match else None


def lan_ips() -> list[str]:
    """Private IPv4 addresses on real (non-VPN, non-loopback) interfaces."""
    ips = [
        ip
        for iface, ip in _interface_ipv4s()
        if not iface.startswith(VIRTUAL_IFACE_PREFIXES) and _is_private_ipv4(ip)
    ]
    if not ips:
        # Fallback: the internet-route address, if it looks like a LAN address.
        ip = local_ip()
        if _is_private_ipv4(ip):
            ips = [ip]
    return list(dict.fromkeys(ips))

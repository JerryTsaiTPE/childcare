#!/usr/bin/env python3
"""Health-check probes for the NAS HA nginx entry and upstream VPS jump hosts."""

from __future__ import annotations

import json
import socket
import ssl
import sys
import time
from pathlib import Path

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parents[1]
PROXY_NODES_CONFIG_FILE = ROOT / "config" / "proxy_nodes.json"
DEFAULT_TARGET_HOST = "lovebaby.sw.ntpc.gov.tw"

DEFAULT_NODES: list[dict] = [
    {
        "id": "nas_entry",
        "name": "NAS 入口 (lovebaby-proxy)",
        "host": "192.168.68.58",
        "port": 443,
        "role": "entry",
    },
    {
        "id": "vps_primary",
        "name": "主跳板 (vps-1016)",
        "host": "100.85.96.12",
        "port": 443,
        "role": "primary",
    },
    {
        "id": "vps_backup",
        "name": "備援跳板 (twlite3)",
        "host": "100.90.208.90",
        "port": 443,
        "role": "backup",
    },
]


def load_proxy_nodes(config_path: Path = PROXY_NODES_CONFIG_FILE) -> list[dict]:
    """Load monitored proxy nodes from config/proxy_nodes.json or fall back to defaults."""
    if config_path.exists():
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list) and data:
                return [dict(item) for item in data if isinstance(item, dict) and item.get("host")]
        except Exception as error:
            print(f"⚠️ [ProxyHealth] 無法讀取 {config_path}，改用預設節點：{error}", file=sys.stderr)
    return [dict(item) for item in DEFAULT_NODES]


def probe_tls_sni_node(
    host: str,
    port: int = 443,
    *,
    server_hostname: str = DEFAULT_TARGET_HOST,
    timeout: float = 5.0,
) -> tuple[bool, int, str | None]:
    """Verify TCP connect + TLS SNI handshake through an SNI proxy without sending an HTTP API call."""
    started = time.monotonic()
    context = ssl._create_unverified_context()
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            with context.wrap_socket(sock, server_hostname=server_hostname):
                duration_ms = round((time.monotonic() - started) * 1000)
                return True, duration_ms, None
    except Exception as error:
        duration_ms = round((time.monotonic() - started) * 1000)
        return False, duration_ms, f"{type(error).__name__}: {error}"


def check_proxy_nodes(
    nodes: list[dict] | None = None,
    *,
    server_hostname: str = DEFAULT_TARGET_HOST,
    timeout: float = 5.0,
    retry_delay: float = 1.0,
    probe_fn=None,
    sleep_fn=time.sleep,
) -> list[dict]:
    """Probe each configured HA proxy node once, retrying a single transient failure."""
    node_list = load_proxy_nodes() if nodes is None else nodes
    prober = probe_tls_sni_node if probe_fn is None else probe_fn
    results: list[dict] = []

    for node in node_list:
        host = str(node["host"])
        port = int(node.get("port", 443))
        ok, duration_ms, error = prober(
            host, port, server_hostname=server_hostname, timeout=timeout
        )
        if not ok and retry_delay >= 0:
            if retry_delay > 0:
                sleep_fn(retry_delay)
            ok, duration_ms, error = prober(
                host, port, server_hostname=server_hostname, timeout=timeout
            )

        results.append({
            "id": str(node.get("id") or f"{host}:{port}"),
            "name": str(node.get("name") or host),
            "host": host,
            "port": port,
            "role": str(node.get("role") or "upstream"),
            "ok": bool(ok),
            "duration_ms": int(duration_ms),
            "error": error,
        })

    return results


def format_node_status_summary(results: list[dict]) -> str:
    """Return a concise multi-line status summary for logs and failure details."""
    lines: list[str] = []
    for item in results:
        icon = "🟢" if item.get("ok") else "🔴"
        label = f"{item.get('name')} ({item.get('host')}:{item.get('port')})"
        if item.get("ok"):
            lines.append(f"{icon} {label} - 正常 ({item.get('duration_ms', 0)} ms)")
        else:
            lines.append(f"{icon} {label} - 失敗 ({item.get('error')})")
    return "\n".join(lines)


def main() -> int:
    results = check_proxy_nodes()
    print(format_node_status_summary(results))
    return 0 if all(item["ok"] for item in results) else 1


if __name__ == "__main__":
    sys.exit(main())

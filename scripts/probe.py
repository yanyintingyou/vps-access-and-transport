#!/usr/bin/env python3
"""L0/L1 探测：ICMP 可达性 + 多端口 TCP 连通性。

用法:
    python probe.py <host> [port ...]
    python probe.py 203.0.113.10 22 443 80

输出每一层的结论，用于判断故障发生在 IP 层、端口层还是链路层。
只用标准库，不读取 HTTP_PROXY 等代理变量。
"""

import socket
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler, Request

CONNECT_TIMEOUT = 6.0


def icmp(host: str, count: int = 8) -> None:
    cmd = ["ping", "-n" if sys.platform == "win32" else "-c", str(count), host]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=count * 3).stdout
    except subprocess.TimeoutExpired:
        print("ICMP: 超时，无法判定")
        return
    for line in out.splitlines():
        low = line.lower()
        if "loss" in low or "丢失" in low or "rtt" in low or "平均" in low:
            print(f"  {line.strip()}")


def probe_port(host: str, port: int) -> tuple[str, float]:
    """返回 (状态, 毫秒)。状态: OPEN / REFUSED / TIMEOUT"""
    start = time.monotonic()
    try:
        with socket.create_connection((host, port), timeout=CONNECT_TIMEOUT):
            return "OPEN", (time.monotonic() - start) * 1000
    except ConnectionRefusedError:
        return "REFUSED", (time.monotonic() - start) * 1000
    except (socket.timeout, TimeoutError):
        return "TIMEOUT", (time.monotonic() - start) * 1000
    except OSError as exc:
        elapsed = (time.monotonic() - start) * 1000
        return f"ERR({exc.errno})", elapsed


def egress_ip() -> None:
    opener = build_opener(ProxyHandler({}))  # 忽略环境变量里的代理
    try:
        req = Request("https://api.ipify.org", headers={"User-Agent": "probe"})
        print(f"本机出口 IP: {opener.open(req, timeout=10).read().decode().strip()}")
    except Exception as exc:
        print(f"本机出口 IP: 查询失败 ({type(exc).__name__})")


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    host = sys.argv[1]
    ports = [int(p) for p in sys.argv[2:]] or [22]

    print(f"目标: {host}\n")
    print("[L0] ICMP")
    icmp(host)

    print("\n本机出口")
    egress_ip()

    print("\n[L1] TCP 端口")
    results = {}
    for port in ports:
        state, ms = probe_port(host, port)
        results[port] = state
        print(f"  {port:<6} {state:<14} {ms:.0f} ms")

    print("\n判读")
    if all(s == "TIMEOUT" for s in results.values()):
        print("  全端口超时 → 包在链路中被丢弃，先做外部多节点验证（见 references/diagnose.md）")
    elif any(s == "OPEN" for s in results.values()):
        print("  存在可连端口 → 网络路径正常，问题在具体服务")
    elif any(s.startswith("REFUSED") for s in results.values()):
        print("  RST 能回来 → 回程通畅，目标端口无服务监听")
    else:
        print("  混合结果，逐个端口对照判据矩阵")
    return 0


if __name__ == "__main__":
    sys.exit(main())

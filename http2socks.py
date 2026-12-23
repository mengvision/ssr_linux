#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本机 HTTP 代理：白名单/中国大陆直连，其余转到 SSR SOCKS5。

Cursor CLI / Node.js 只认 http:// 代理，不认 socks5://。
监听 127.0.0.1:8118，上游 SOCKS5 为 127.0.0.1:1080。
"""
from __future__ import annotations

import argparse
import bisect
import ipaddress
import json
import os
import random
import select
import signal
import socket
import socketserver
import struct
import threading
import time
from pathlib import Path


BUF = 65536
ROOT = Path(__file__).resolve().parent
LAN_NETWORKS = [
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
]
LOCAL_SUFFIXES = (
    "local", "lan", "internal", "intranet", "corp", "home", "localhost",
)


def socks5_connect(socks_host: str, socks_port: int, dest_host: str, dest_port: int,
                   timeout: float = 15.0) -> socket.socket:
    s = socket.create_connection((socks_host, socks_port), timeout)
    s.settimeout(timeout)
    s.sendall(b"\x05\x01\x00")
    resp = s.recv(2)
    if resp != b"\x05\x00":
        s.close()
        raise OSError("SOCKS5 handshake failed: %r" % resp)

    host_b = dest_host.encode("idna")
    if len(host_b) > 255:
        s.close()
        raise OSError("hostname too long")
    req = b"\x05\x01\x00\x03" + bytes([len(host_b)]) + host_b + struct.pack("!H", dest_port)
    s.sendall(req)

    hdr = _recv_exact(s, 4)
    if hdr[1] != 0:
        s.close()
        raise OSError("SOCKS5 connect failed: %r" % hdr)
    atyp = hdr[3]
    if atyp == 1:
        _recv_exact(s, 6)
    elif atyp == 3:
        ln = _recv_exact(s, 1)[0]
        _recv_exact(s, ln + 2)
    elif atyp == 4:
        _recv_exact(s, 18)
    s.settimeout(None)
    return s


def direct_connect(dest_host: str, dest_port: int, timeout: float = 15.0) -> socket.socket:
    s = socket.create_connection((dest_host, dest_port), timeout)
    s.settimeout(None)
    return s


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise OSError("connection closed")
        buf += chunk
    return buf


def pipe(a: socket.socket, b: socket.socket) -> None:
    sockets = [a, b]
    try:
        while True:
            readable, _, exceptional = select.select(sockets, [], sockets, 300)
            if exceptional or not readable:
                break
            for src in readable:
                dst = b if src is a else a
                data = src.recv(BUF)
                if not data:
                    return
                dst.sendall(data)
    except OSError:
        return
    finally:
        for sock in (a, b):
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass


def _encode_dns_name(name: str) -> bytes:
    out = b""
    for label in name.rstrip(".").split("."):
        raw = label.encode("idna")
        out += bytes([len(raw)]) + raw
    return out + b"\x00"


def dns_query_tcp(name: str, qtype: int, dns_server: str, socks_host: str,
                  socks_port: int, timeout: float = 8.0) -> list[str]:
    """通过 SOCKS5 向公共 DNS 做 TCP 查询，避免本地 DNS 污染。"""
    tid = random.randint(0, 65535)
    header = struct.pack("!HHHHHH", tid, 0x0100, 1, 0, 0, 0)
    question = _encode_dns_name(name) + struct.pack("!HH", qtype, 1)
    payload = header + question
    sock = socks5_connect(socks_host, socks_port, dns_server, 53, timeout)
    try:
        sock.settimeout(timeout)
        sock.sendall(struct.pack("!H", len(payload)) + payload)
        ln = struct.unpack("!H", _recv_exact(sock, 2))[0]
        data = _recv_exact(sock, ln)
    finally:
        sock.close()

    if len(data) < 12:
        return []
    _, flags, qd, an, _, _ = struct.unpack("!HHHHHH", data[:12])
    if flags & 0x000F:
        return []
    offset = 12
    for _ in range(qd):
        _, offset = _read_dns_name(data, offset)
        offset += 4
    ips: list[str] = []
    for _ in range(an):
        _, offset = _read_dns_name(data, offset)
        if offset + 10 > len(data):
            break
        rtype, _, _, rdlen = struct.unpack("!HHIH", data[offset:offset + 10])
        offset += 10
        rdata = data[offset:offset + rdlen]
        offset += rdlen
        if rtype == 1 and rdlen == 4:
            ips.append(socket.inet_ntoa(rdata))
        elif rtype == 28 and rdlen == 16:
            ips.append(socket.inet_ntop(socket.AF_INET6, rdata))
    return ips


def _read_dns_name(data: bytes, offset: int) -> tuple[str, int]:
    labels = []
    jumped = False
    end = offset
    seen = 0
    while True:
        if offset >= len(data) or seen > 20:
            break
        seen += 1
        ln = data[offset]
        if ln == 0:
            offset += 1
            if not jumped:
                end = offset
            break
        if ln & 0xC0 == 0xC0:
            ptr = ((ln & 0x3F) << 8) | data[offset + 1]
            if not jumped:
                end = offset + 2
            offset = ptr
            jumped = True
            continue
        offset += 1
        labels.append(data[offset:offset + ln].decode("ascii", "replace"))
        offset += ln
        if not jumped:
            end = offset
    return ".".join(labels), end


class ChinaIPSet:
    def __init__(self) -> None:
        self.ranges: list[tuple[int, int]] = []

    def load(self, path: Path) -> int:
        ranges: list[tuple[int, int]] = []
        if path.is_file():
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                try:
                    net = ipaddress.ip_network(line, strict=False)
                except ValueError:
                    continue
                if net.version != 4:
                    continue
                ranges.append((int(net.network_address), int(net.broadcast_address)))
        ranges.sort()
        merged: list[tuple[int, int]] = []
        for start, end in ranges:
            if merged and start <= merged[-1][1] + 1:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))
        self.ranges = merged
        return len(merged)

    def contains(self, ip: str) -> bool:
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return False
        if addr.version != 4:
            return False
        value = int(addr)
        starts = self.ranges
        idx = bisect.bisect_right(starts, (value, 1 << 32)) - 1
        if idx < 0:
            return False
        start, end = starts[idx]
        return start <= value <= end


class Router:
    def __init__(self, root: Path, socks_host: str, socks_port: int) -> None:
        self.root = root
        self.socks_host = socks_host
        self.socks_port = socks_port
        self.lock = threading.Lock()
        self.bypass_china = True
        self.direct_cn_tld = True
        self.dns_server = "8.8.8.8"
        self.dns_cache_ttl = 300
        self.domain_suffixes: list[str] = []
        self.exact_hosts: set[str] = set()
        self.ip_networks: list[ipaddress._BaseNetwork] = []
        self.china = ChinaIPSet()
        self.dns_cache: dict[str, tuple[float, list[str]]] = {}
        self.reload()

    def reload(self) -> None:
        cfg_path = self.root / "etc" / "routing.json"
        cfg = {
            "bypass_china": True,
            "direct_cn_tld": True,
            "dns_server": "8.8.8.8",
            "dns_cache_ttl": 300,
            "whitelist_file": "etc/direct-list.txt",
            "china_cidr_file": "etc/china-cidr.txt",
        }
        if cfg_path.is_file():
            try:
                cfg.update(json.loads(cfg_path.read_text(encoding="utf-8")))
            except json.JSONDecodeError:
                pass

        whitelist = self.root / cfg.get("whitelist_file", "etc/direct-list.txt")
        cidr_file = self.root / cfg.get("china_cidr_file", "etc/china-cidr.txt")

        domains: list[str] = []
        hosts: set[str] = set()
        networks: list[ipaddress._BaseNetwork] = []
        if whitelist.is_file():
            for raw in whitelist.read_text(encoding="utf-8", errors="replace").splitlines():
                line = raw.split("#", 1)[0].strip().lower()
                if not line:
                    continue
                if "/" in line:
                    try:
                        networks.append(ipaddress.ip_network(line, strict=False))
                    except ValueError:
                        pass
                    continue
                try:
                    ipaddress.ip_address(line)
                    hosts.add(line)
                    continue
                except ValueError:
                    pass
                line = line.lstrip("*.")
                if line:
                    domains.append(line)

        china = ChinaIPSet()
        n = china.load(cidr_file)
        with self.lock:
            self.bypass_china = bool(cfg.get("bypass_china", True))
            self.direct_cn_tld = bool(cfg.get("direct_cn_tld", True))
            self.dns_server = str(cfg.get("dns_server", "8.8.8.8"))
            self.dns_cache_ttl = int(cfg.get("dns_cache_ttl", 300))
            self.domain_suffixes = sorted(set(domains), key=len, reverse=True)
            self.exact_hosts = hosts
            self.ip_networks = networks
            self.china = china
            self.dns_cache.clear()
        print("routing reloaded: whitelist=%d china_nets=%d bypass_china=%s" % (
            len(domains) + len(hosts) + len(networks), n, self.bypass_china), flush=True)

    def decide(self, host: str) -> tuple[str, str]:
        host = host.strip("[]").rstrip(".").lower()
        if not host:
            return "PROXY", "empty-host"

        if self._is_local_name(host):
            return "DIRECT", "local"

        ip_obj = None
        try:
            ip_obj = ipaddress.ip_address(host)
        except ValueError:
            pass

        with self.lock:
            exact_hosts = set(self.exact_hosts)
            networks = list(self.ip_networks)
            suffixes = list(self.domain_suffixes)
            bypass_china = self.bypass_china
            direct_cn_tld = self.direct_cn_tld
            china = self.china

        if host in exact_hosts:
            return "DIRECT", "whitelist-host"
        if ip_obj is not None:
            if self._is_lan_ip(host):
                return "DIRECT", "lan-ip"
            for net in networks:
                if ip_obj in net:
                    return "DIRECT", "whitelist-cidr"
            if bypass_china and china.contains(host):
                return "DIRECT", "china-ip"
            return "PROXY", "overseas-ip"

        for suffix in suffixes:
            if host == suffix or host.endswith("." + suffix):
                return "DIRECT", "whitelist-domain"

        sys_ips = self._resolve_system(host)
        if sys_ips and all(self._is_lan_ip(ip) for ip in sys_ips):
            return "DIRECT", "lan-dns"

        if direct_cn_tld and (host.endswith(".cn") or host.endswith(".中国")
                              or host.endswith(".公司") or host.endswith(".网络")):
            return "DIRECT", "cn-tld"

        if bypass_china:
            ips = self._resolve(host)
            if ips and all(china.contains(ip) or self._is_lan_ip(ip) for ip in ips):
                return "DIRECT", "china-dns"
        return "PROXY", "overseas-domain"

    def _is_local_name(self, host: str) -> bool:
        if host in ("localhost",):
            return True
        try:
            ipaddress.ip_address(host)
            return False
        except ValueError:
            pass
        if "." not in host:
            return True
        return any(host == suffix or host.endswith("." + suffix)
                   for suffix in LOCAL_SUFFIXES)

    def _is_lan_ip(self, ip: str) -> bool:
        try:
            obj = ipaddress.ip_address(ip)
        except ValueError:
            return False
        if obj.is_private or obj.is_loopback or obj.is_link_local:
            return True
        return any(obj in net for net in LAN_NETWORKS)

    def _resolve_system(self, host: str) -> list[str]:
        ips: list[str] = []
        try:
            for info in socket.getaddrinfo(host, None):
                ip = info[4][0]
                if ip not in ips:
                    ips.append(ip)
        except OSError:
            return []
        return ips

    def _resolve(self, host: str) -> list[str]:
        now = time.time()
        with self.lock:
            cached = self.dns_cache.get(host)
            ttl = self.dns_cache_ttl
            dns_server = self.dns_server
        if cached and now - cached[0] < ttl:
            return cached[1]
        ips: list[str] = []
        try:
            ips = dns_query_tcp(host, 1, dns_server, self.socks_host, self.socks_port)
            if not ips:
                ips = dns_query_tcp(host, 28, dns_server, self.socks_host, self.socks_port)
        except OSError:
            ips = []
        with self.lock:
            self.dns_cache[host] = (now, ips)
        return ips


ROUTER: Router | None = None


class Handler(socketserver.StreamRequestHandler):
    socks_host = "127.0.0.1"
    socks_port = 1080

    def handle(self) -> None:
        try:
            first = self.rfile.readline(65536)
            if not first:
                return
            parts = first.decode("iso-8859-1", "replace").split()
            if len(parts) < 2:
                return
            method, target = parts[0].upper(), parts[1]
            headers = [first]
            while True:
                line = self.rfile.readline(65536)
                headers.append(line)
                if line in (b"\r\n", b"\n", b""):
                    break

            if method == "CONNECT":
                host, port = self._split_host_port(target, 443)
                self._tunnel(host, port)
                return

            host, port, path = self._parse_http_target(target, headers)
            self._forward_http(method, host, port, path, headers)
        except Exception:
            try:
                self.wfile.write(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n")
            except Exception:
                pass

    def _split_host_port(self, target: str, default_port: int) -> tuple[str, int]:
        if target.startswith("["):
            host, _, rest = target[1:].partition("]")
            port = int(rest[1:]) if rest.startswith(":") else default_port
            return host, port
        if target.count(":") == 1:
            host, port_s = target.split(":")
            return host, int(port_s)
        return target, default_port

    def _parse_http_target(self, target: str, headers: list[bytes]) -> tuple[str, int, str]:
        if target.startswith("http://"):
            rest = target[7:]
            hostport, _, path = rest.partition("/")
            host, port = self._split_host_port(hostport, 80)
            return host, port, "/" + path
        host = ""
        for h in headers:
            if h.lower().startswith(b"host:"):
                host = h.split(b":", 1)[1].decode("iso-8859-1").strip()
                break
        hostname, port = self._split_host_port(host, 80)
        return hostname, port, target

    def _connect_upstream(self, host: str, port: int) -> socket.socket:
        action, reason = ("PROXY", "default")
        if ROUTER is not None:
            action, reason = ROUTER.decide(host)
        if os.environ.get("SSR_ROUTE_LOG") == "1":
            print("%s %s:%s %s" % (action, host, port, reason), flush=True)
        if action == "DIRECT":
            return direct_connect(host, port)
        return socks5_connect(self.socks_host, self.socks_port, host, port)

    def _tunnel(self, host: str, port: int) -> None:
        upstream = self._connect_upstream(host, port)
        self.wfile.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        self.wfile.flush()
        pipe(self.connection, upstream)

    def _forward_http(self, method: str, host: str, port: int, path: str,
                      headers: list[bytes]) -> None:
        upstream = self._connect_upstream(host, port)
        req = ("%s %s HTTP/1.1\r\n" % (method, path)).encode("iso-8859-1")
        upstream.sendall(req)
        for h in headers[1:]:
            if h.lower().startswith(b"proxy-connection:"):
                continue
            upstream.sendall(h)
        pipe(self.connection, upstream)


class ThreadingServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> int:
    global ROUTER
    ap = argparse.ArgumentParser(description="HTTP proxy with China/whitelist split routing")
    ap.add_argument("--listen", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8118)
    ap.add_argument("--socks-host", default="127.0.0.1")
    ap.add_argument("--socks-port", type=int, default=1080)
    ap.add_argument("--decide", help="只判断某个主机走直连还是代理，然后退出")
    args = ap.parse_args()

    Handler.socks_host = args.socks_host
    Handler.socks_port = args.socks_port
    ROUTER = Router(ROOT, args.socks_host, args.socks_port)

    if args.decide:
        action, reason = ROUTER.decide(args.decide)
        print("%s %s %s" % (action, args.decide, reason))
        return 0

    def _reload(_signum, _frame) -> None:
        if ROUTER is not None:
            ROUTER.reload()

    signal.signal(signal.SIGHUP, _reload)

    server = ThreadingServer((args.listen, args.port), Handler)
    print("HTTP proxy listening on %s:%d -> socks5://%s:%d" % (
        args.listen, args.port, args.socks_host, args.socks_port), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

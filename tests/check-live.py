#!/usr/bin/env python3
"""
Kiểm tra kit đã chạy đúng sau khi install — chạy NGAY TRÊN VPS:

    /opt/locket/venv/bin/python /opt/locket/../tests/check-live.py
    hoặc:  python3 tests/check-live.py --config /opt/locket/config.json

Nó kiểm 4 thứ, không cần iPhone:
  1. DoH trả đúng IP VPS cho domain MITM  (api.revenuecat.com)
  2. DoH trả 0.0.0.0 cho domain chặn ads (doubleclick.net)
  3. DoH vẫn forward được domain ngoài danh sách (google.com)
  4. Cổng 8443 có nghe (mitmproxy sống)

Nếu (1) sai -> iPhone cài profile xong cũng không có Gold: DNS chưa đi đúng.
"""
from __future__ import annotations

import argparse
import json
import socket
import ssl
import sys
import urllib.request

try:
    from dnslib import DNSRecord, QTYPE
except Exception:
    print("Cần dnslib: /opt/locket/venv/bin/pip install dnslib")
    sys.exit(2)


def dns_query(domain: str, qtype: str = "A", doh: str = "", timeout: int = 6) -> list[str]:
    q = DNSRecord.question(domain, qtype).pack()
    req = urllib.request.Request(
        doh, data=q,
        headers={"content-type": "application/dns-message", "accept": "application/dns-message"},
        method="POST",
    )
    # cert của DoH do mitmproxy ký -> bỏ verify khi tự kiểm tra nội bộ
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        rec = DNSRecord.parse(resp.read())
    return [str(rr.rdata) for rr in rec.rr]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="/opt/locket/config.json")
    ap.add_argument("--port", type=int, default=443)
    args = ap.parse_args()

    cfg = json.load(open(args.config, encoding="utf-8"))
    host = cfg["doh_host"]
    ip = cfg["vps_ip"]
    doh = f"https://{host}/dns-query" if args.port == 443 else f"https://{host}:{args.port}/dns-query"

    print(f"config: {args.config}\nDoH   : {doh}\nVPS IP: {ip}\n")
    fails = 0

    def check(name, ok, extra=""):
        nonlocal fails
        print(("  PASS  " if ok else "  FAIL  ") + name + (f"   {extra}" if extra else ""))
        if not ok:
            fails += 1

    # 1
    try:
        ips = dns_query("api.revenuecat.com", "A", doh)
        check("MITM domain -> IP VPS", ip in ips, str(ips))
    except Exception as exc:
        check("MITM domain -> IP VPS", False, repr(exc))

    # 2
    try:
        ips = dns_query("doubleclick.net", "A", doh)
        check("domain chặn -> 0.0.0.0", ips == ["0.0.0.0"], str(ips))
    except Exception as exc:
        check("domain chặn -> 0.0.0.0", False, repr(exc))

    # 3
    try:
        ips = dns_query("google.com", "A", doh)
        check("domain ngoài -> forward được", len(ips) > 0, str(ips[:3]))
    except Exception as exc:
        check("domain ngoài -> forward được", False, repr(exc))

    # 4
    s = socket.socket()
    s.settimeout(3)
    alive = s.connect_ex(("127.0.0.1", 8443)) == 0
    s.close()
    check("mitmproxy nghe :8443", alive)

    print()
    if fails:
        print(f"CÓ {fails} MỤC SAI — sửa xong mới phát profile cho máy iOS.")
        print("Gợi ý: systemctl status locket-kit ; journalctl -u locket-kit -n 50 ; ss -lntp | grep 8443")
        return 1
    print("OK hết — phát .mobileconfig cho iPhone được rồi.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

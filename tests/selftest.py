#!/usr/bin/env python3
"""Self-test: chạy không cần điện thoại, không cần VPS.
   python3 tests/selftest.py
"""
from __future__ import annotations

import base64
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

os.environ.setdefault("LOCKET_CONFIG", os.path.join(tempfile.gettempdir(), "locket-test-config.json"))
CFG = {
    "vps_ip": "203.0.113.9",
    "doh_host": "dns.test.local",
    "doh_path": "/dns-query",
    "mitm_domains": ["revenuecat.com", "firebaseremoteconfig.googleapis.com"],
    "block_domains": ["doubleclick.net"],
    "capture_file": os.path.join(tempfile.gettempdir(), "locket-capture.log"),
    "ai_filter": {"mode": "capture", "default_preset": "photobooth"},
}
with open(os.environ["LOCKET_CONFIG"], "w") as fh:
    json.dump(CFG, fh)

from mitmproxy.test import tflow  # noqa: E402
from mitmproxy import http  # noqa: E402
from dnslib import DNSRecord, QTYPE  # noqa: E402

import addon_locket  # noqa: E402
import filters as fx  # noqa: E402
from PIL import Image  # noqa: E402
import io  # noqa: E402

ok = 0
fail = 0


def check(name, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  PASS  {name}")
    else:
        fail += 1
        print(f"  FAIL  {name} {extra}")


print("== DoH ==")
kit = addon_locket.LocketKit()
q = DNSRecord.question("api.revenuecat.com", "A")
flow = tflow.tflow(req=http.Request.make("POST", "https://dns.test.local/dns-query", bytes(q.pack())))
kit.request(flow)
check("có response DoH", flow.response is not None)
if flow.response:
    rec = DNSRecord.parse(flow.response.content)
    ips = [str(a.rdata) for a in rec.rr]
    check("route domain MITM về IP VPS", CFG["vps_ip"] in ips, ips)

q2 = DNSRecord.question("doubleclick.net", "A")
f2 = tflow.tflow(req=http.Request.make("POST", "https://dns.test.local/dns-query", bytes(q2.pack())))
kit.request(f2)
rec2 = DNSRecord.parse(f2.response.content)
check("chặn domain ads -> 0.0.0.0", [str(a.rdata) for a in rec2.rr] == ["0.0.0.0"])

q3 = DNSRecord.question("google.com", "A")
f3 = tflow.tflow(req=http.Request.make("POST", "https://dns.test.local/dns-query", bytes(q3.pack())))
try:
    kit.request(f3)
    check("domain ngoài danh sách -> forward (không lỗi)", f3.response is not None)
except Exception as exc:
    check("domain ngoài danh sách -> forward", False, str(exc))

print("== RevenueCat ==")
rc_body = json.dumps({
    "request_date": "2026-01-01T00:00:00Z",
    "subscriber": {"entitlements": {}, "subscriptions": {}, "original_app_user_id": "$RCAnonymousID:abc"},
}).encode()
flow_rc = tflow.tflow(
    req=http.Request.make("GET", "https://api.revenuecat.com/v1/subscribers/abc",
                          headers=[(b"user-agent", b"Locket/2.34.0 CFNetwork/1490 Darwin/23.0")]),
    resp=tflow.tresp(content=rc_body, headers=[(b"content-type", b"application/json")]),
)
kit.response(flow_rc)
obj = json.loads(flow_rc.response.content)
ent = obj["subscriber"]["entitlements"]
check("entitlements.Gold tồn tại", "Gold" in ent, list(ent))
check("hạn > 2090", ent.get("Gold", {}).get("expires_date", "").startswith("2099"))
check("subscription Gold", "Gold" in obj["subscriber"]["subscriptions"])
check("product id gốc", "com.locket02.premium.yearly" in obj["subscriber"]["subscriptions"])

print("== Remote Config ==")
rc = {
    "entries": {
        "photobooth_enabled": {"value": "false"},
        "max_video_duration": {"value": "15"},
        "caption_sets": {"value": "1"},
    },
    "state": "UPDATE",
}
flow_fb = tflow.tflow(
    req=http.Request.make("POST", "https://firebaseremoteconfig.googleapis.com/v1/projects/x/namespaces/firebase:fetch"),
    resp=tflow.tresp(content=json.dumps(rc).encode(), headers=[(b"content-type", b"application/json")]),
)
kit.response(flow_fb)
out = json.loads(flow_fb.response.content)
e = out["entries"]
check("flag false -> true", e["photobooth_enabled"]["value"] == "true")
check("duration 15 -> 45", e["max_video_duration"]["value"] == "45")
check("caption 1 -> số lớn", e["caption_sets"]["value"] == "999")
check("thêm key Gold", e.get("gold", {}).get("value") == "true")
check("không mất key cũ", len(e) >= 4)

print("== Filters ==")
buf = io.BytesIO()
Image.new("RGB", (600, 400), (120, 90, 200)).save(buf, "JPEG")
src = buf.getvalue()
for preset in ["photobooth", "bw", "sepia", "vintage", "film", "cyber", "fisheye"]:
    try:
        out_bytes = fx.apply_preset(src, preset)
        im = Image.open(io.BytesIO(out_bytes))
        check(f"preset {preset}", im.size[0] > 100, im.size)
    except Exception as exc:
        check(f"preset {preset}", False, str(exc))

print("== gen_profile ==")
import subprocess

with tempfile.TemporaryDirectory() as td:
    cert = os.path.join(td, "ca.pem")
    ssl_env = dict(os.environ)
    if not os.path.exists("/usr/lib/ssl/openssl.cnf"):
        ssl_env.setdefault("OPENSSL_CONF", "/dev/null")
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
         "-keyout", os.path.join(td, "k.pem"), "-out", cert, "-subj", "/CN=Test CA"],
        check=True, capture_output=True, env=ssl_env,
    )
    out = os.path.join(td, "p.mobileconfig")
    r = subprocess.run(
        [sys.executable, os.path.join(ROOT, "gen_profile.py"),
         "--domain", "dns.test.local", "--ca", cert, "--out", out, "--block", "ads,ai"],
        capture_output=True, text=True,
    )
    check("gen_profile chạy", r.returncode == 0, r.stderr[-300:])
    if os.path.exists(out):
        import plistlib
        with open(out, "rb") as fh:
            p = plistlib.load(fh)
        check("có payload DoH", p["PayloadContent"][0]["PayloadType"] == "com.apple.dnsSettings.managed")
        check("có payload CA", p["PayloadContent"][1]["PayloadType"] == "com.apple.security.root")
        check("domain AI bị chặn có trong list",
              "chatgpt.com" in p["PayloadContent"][0]["DNSSettings"]["SupplementalMatchDomains"])

print(f"\n{ok} pass, {fail} fail")
sys.exit(1 if fail else 0)

#!/usr/bin/env python3
"""
Sinh file .mobileconfig (DoH + Root CA) cho kit Locket.

Ví dụ:
  python3 gen_profile.py --domain dns.may.com --ip 1.2.3.4 --ca /opt/locket/ca/mitmproxy-ca-cert.pem \
      --out LocketGold.mobileconfig --brand "MyMod"

  # chỉ chặn ads / chặn AI, không MITM (không cần CA):
  python3 gen_profile.py --domain dns.may.com --no-ca --block ads,ai --only-block --out DNSOnly.mobileconfig
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import plistlib
import re
import sys
import uuid

DEFAULT_MITM = [
    "revenuecat.com", "rc-backup.com",
    "firebaseremoteconfig.googleapis.com", "firebaseremoteconfigrealtime.googleapis.com",
    "us-central1-locket-4252a.cloudfunctions.net", "locketcamera.com",
]

DEFAULT_ADS = [
    "googlesyndication.com", "doubleclick.net", "googleadservices.com", "adservice.google.com",
    "2mdn.net", "admob.com", "imasdk.googleapis.com", "ads.youtube.com", "ads.facebook.com",
    "pixel.facebook.com", "unityads.unity3d.com", "ads.unity3d.com", "applovin.com", "applvn.com",
    "ironsrc.com", "supersonicads.com", "vungle.com", "liftoff.io", "chartboost.com", "inmobi.com",
    "mintegral.com", "rayjump.com", "mobvista.com", "adcolony.com", "digitalturbine.com",
    "mopub.com", "fyber.com", "smaato.com", "smaato.net", "tapjoy.com", "pangleglobal.com",
    "pglstatp-toutiao.com", "amazon-adsystem.com", "youtubei.googleapis.com",
]

DEFAULT_AI = [
    "chatgpt.com", "openai.com", "gemini.google.com", "bard.google.com", "claude.ai",
    "anthropic.com", "copilot.microsoft.com", "perplexity.ai", "x.ai", "grok.com",
    "poe.com", "character.ai", "deepseek.com", "midjourney.com", "leonardo.ai",
]


def der_from_pem(path: str) -> bytes:
    with open(path, "rb") as fh:
        raw = fh.read()
    txt = raw.decode("utf-8", "ignore")
    m = re.search(r"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----", txt, re.S)
    if m:
        return base64.b64decode(re.sub(r"\s+", "", m.group(1)))
    if raw[:1] == b"\x30":
        return raw
    raise SystemExit("Không đọc được certificate trong " + path)


def build(args: argparse.Namespace) -> dict:
    uid = uuid.uuid4().hex[:8]
    org = args.brand

    domains: list[str] = []
    if not args.only_block:
        domains += DEFAULT_MITM
    if args.block:
        domains += DEFAULT_ADS
        if "ai" in args.block:
            domains += DEFAULT_AI
    if args.extra:
        domains += [d.strip() for d in args.extra.split(",") if d.strip()]

    seen: set[str] = set()
    domains = [d for d in domains if not (d in seen or seen.add(d))]

    server_url = f"https://{args.domain}/dns-query" if args.port == 443 else f"https://{args.domain}:{args.port}/dns-query"

    dns_payload = {
        "PayloadType": "com.apple.dnsSettings.managed",
        "PayloadVersion": 1,
        "PayloadIdentifier": f"com.{uid}.doh",
        "PayloadUUID": str(uuid.uuid4()).upper(),
        "PayloadDisplayName": f"{org} DNS Engine ({len(domains)} domains)",
        "PayloadDescription": "Split DNS: domain trong danh sách đi qua DoH của bạn, còn lại đi thẳng.",
        "DNSSettings": {
            "DNSProtocol": "HTTPS",
            "ServerURL": server_url,
            "SupplementalMatchDomains": domains,
        },
    }
    content = [dns_payload]

    if not args.no_ca:
        ca = der_from_pem(args.ca)
        content.append({
            "PayloadType": "com.apple.security.root",
            "PayloadVersion": 1,
            "PayloadIdentifier": f"com.{uid}.ca",
            "PayloadUUID": str(uuid.uuid4()).upper(),
            "PayloadDisplayName": f"{org} Root CA",
            "PayloadDescription": (
                "Vào Cài đặt > Cài đặt chung > Giới thiệu > Cài đặt tin cậy chứng nhận "
                f"và bật xanh {org} Root CA."
            ),
            "PayloadCertificateFileName": "root.cer",
            "PayloadContent": ca,
        })

    return {
        "PayloadDisplayName": args.name,
        "PayloadDescription": args.desc or f"{org} • DoH + MITM kit",
        "PayloadIdentifier": f"com.{uid}.profile",
        "PayloadOrganization": org,
        "PayloadRemovalDisallowed": False,
        "PayloadType": "Configuration",
        "PayloadUUID": str(uuid.uuid4()).upper(),
        "PayloadVersion": 1,
        "PayloadContent": content,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--domain", required=True, help="domain DoH, vd dns.may.com")
    ap.add_argument("--ip", default="", help="IP VPS (in ra hướng dẫn)")
    ap.add_argument("--ca", default="/opt/locket/ca/mitmproxy-ca-cert.pem")
    ap.add_argument("--out", default="LocketGold.mobileconfig")
    ap.add_argument("--name", default="Locket Gold")
    ap.add_argument("--desc", default="")
    ap.add_argument("--brand", default="ZakaMod")
    ap.add_argument("--port", type=int, default=443)
    ap.add_argument("--extra", default="", help="domain thêm, cách nhau dấu phẩy")
    ap.add_argument("--block", default="ads", help="ads,ai (mặc định ads)")
    ap.add_argument("--no-ca", action="store_true", help="không nhúng CA (chỉ DoH)")
    ap.add_argument("--only-block", action="store_true", help="chỉ chặn, không thêm domain MITM")
    args = ap.parse_args()

    if not args.no_ca and not os.path.exists(args.ca):
        raise SystemExit(f"Không thấy CA: {args.ca} — chạy install.sh trước, hoặc dùng --no-ca")

    if args.only_block or args.no_ca:
        print(
            "!! LƯU Ý QUAN TRỌNG: DoH server vẫn chạy qua mitmproxy nên TLS của nó do CA của bạn ký.\n"
            "   Profile kiểu '--no-ca' chỉ chạy được khi DoH host có cert công khai thật\n"
            "   (vd: certbot --nginx -d " + args.domain + " rồi đặt cert+key gộp thành\n"
            "   /opt/locket/ca/" + args.domain + ".pem để mitmproxy dùng cert đó cho host này).\n"
            "   Không làm bước đó thì iOS sẽ không resolve được DNS -> mất mạng các domain trong list.",
            file=sys.stderr,
        )
    if args.no_ca and not args.only_block:
        print(
            "!! --no-ca + vẫn có domain MITM: app sẽ thấy cert lạ và từ chối kết nối.\n"
            "   Muốn MITM thì phải nhúng CA và bật 'Cài đặt tin cậy chứng nhận' trên máy.",
            file=sys.stderr,
        )

    profile = build(args)
    data = plistlib.dumps(profile, fmt=plistlib.FMT_XML)
    with open(args.out, "wb") as fh:
        fh.write(data)

    print(json.dumps({
        "out": os.path.abspath(args.out),
        "size": len(data),
        "domains": len(profile["PayloadContent"][0]["DNSSettings"]["SupplementalMatchDomains"]),
        "ca_embedded": not args.no_ca,
        "doh": profile["PayloadContent"][0]["DNSSettings"]["ServerURL"],
        "vps_ip": args.ip,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

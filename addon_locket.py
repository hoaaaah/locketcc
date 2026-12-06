"""
locket-kit — mitmproxy addon
3 tầng can thiệp:
  1) RevenueCat  -> mở khoá entitlement Gold (response JSON)
  2) Firebase Remote Config -> bật flag (video 45s, photobooth, khung widget...)
  3) Cloud Functions AI filter -> chế độ capture (ghi lại schema) hoặc local (tự render bằng Pillow)
Kèm DoH server nội bộ (phục vụ /dns-query ngay trong mitmproxy, không cần nginx).

Chạy: mitmdump -s addon_locket.py --mode transparent --listen-port 443 --set confdir=/opt/locket/ca
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import time
import uuid
from collections import OrderedDict
from typing import Any

from mitmproxy import ctx, http

# dnslib: chỉ cần khi bật DoH
try:
    from dnslib import A, AAAA, DNSRecord, QTYPE, RR
except Exception:  # pragma: no cover
    DNSRecord = None

import filters as fx

CONFIG_PATH = os.environ.get("LOCKET_CONFIG", "/opt/locket/config.json")

DEFAULT_CONFIG: dict[str, Any] = {
    "vps_ip": "127.0.0.1",
    "doh_host": "dns.example.com",
    "doh_path": "/dns-query",
    "upstream_doh": "https://1.1.1.1/dns-query",
    "public_base_url": "https://dns.example.com",
    "mitm_domains": [
        "revenuecat.com", "rc-backup.com",
        "firebaseremoteconfig.googleapis.com",
        "firebaseremoteconfigrealtime.googleapis.com",
        "us-central1-locket-4252a.cloudfunctions.net",
        "locketcamera.com",
    ],
    "block_domains": [],
    "gold": {
        "enabled": True,
        "entitlement": "Gold",
        "product_id": "com.locket02.premium.yearly",
        "expires": "2099-12-18T01:04:17Z",
        "purchase": "2025-09-02T01:04:17Z",
    },
    "remote_config": {
        "enabled": True,
        "set": {
            "gold": "true",
            "is_gold": "true",
            "isGold": "true",
            "premium": "true",
            "photobooth_enabled": "true",
            "photoboothEnabled": "true",
            "ai_filter_enabled": "true",
            "aiFiltersEnabled": "true",
            "max_video_duration": "45",
            "maxVideoDuration": "45",
            "video_duration": "45",
            "videoDurationSeconds": "45",
            "max_video_length": "45",
            "allow_gallery_video": "true",
            "allowGalleryVideo": "true",
            "allow_mic_audio": "true",
            "caption_sets": "5",
        },
    },
    "ai_filter": {
        "mode": "capture",          # capture | local | passthrough
        "default_preset": "photobooth",
        "response_template": {
            "imageBase64": "{{b64}}",
            "imageUrl": "{{url}}",
        },
        "api": {                     # bật nếu muốn dùng model ảnh bên ngoài
            "enabled": False,
            "url": "",
            "key_env": "LOCKET_AI_KEY",
            "model": "",
        },
    },
    "capture_file": "/opt/locket/capture.log",
    "verbose": True,
}

AI_PATH_RE = re.compile(
    r"/(generateFilteredImage|generateFilter|applyFilter|aiFilter|getFilters|createFilter|changeProfileInfo)"
)
RC_PATH_RE = re.compile(r"/v1/(receivers|receipts|subscribers)(/.*)?$")
RC_HOST_RE = re.compile(r"(^|\.)(revenuecat|rc-backup)\.com$")
RC_HOST_RE2 = re.compile(r"(api|rc-backup)\.revenuecat\.com$", re.I)
FIREBASE_RC_RE = re.compile(r"firebaseremoteconfig", re.I)

NUM_KEY_RE = re.compile(
    r"(duration|second|max|limit|count|size|length|quota|times"
    r"|caption|preset|theme|template|font|sets?\b|slots?|frames?|lives?|credits?)",
    re.I,
)
TRUE_KEY_RE = re.compile(r"(enabl|unlock|premium|gold|pro|plus|vip|unlimit|allow|active|is_|has_|show)", re.I)


def _log(msg: str, level: str = "info") -> None:
    """Log an toàn: chạy được cả trong mitmdump lẫn khi test."""
    lg = getattr(ctx, "log", None)
    if lg is None:
        print(msg)
        return
    getattr(lg, level, lg.info)(msg)


def _deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
            cfg = _deep_merge(cfg, json.load(fh))
    except FileNotFoundError:
        _log(f"[locket] không thấy {CONFIG_PATH}, dùng config mặc định", "warn")
    except Exception as exc:
        _log(f"[locket] config lỗi: {exc}", "error")
    return cfg


def _log_line(path: str, payload: dict) -> None:
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False)[:200000] + "\n")
    except Exception:
        pass


class LocketKit:
    IMAGE_CACHE_MAX = 120

    def __init__(self) -> None:
        self.cfg = load_config()
        self.images: "OrderedDict[str, bytes]" = OrderedDict()
        self._cfg_mtime = self._stat_config()
        self._loaded_mode = self.cfg["ai_filter"]["mode"]

    @staticmethod
    def _stat_config() -> float:
        try:
            return os.path.getmtime(CONFIG_PATH)
        except OSError:
            return 0.0

    def _maybe_reload(self) -> None:
        """Sửa config.json rồi không phải restart service (VPS 1GB restart mitmproxy hơi lâu)."""
        m = self._stat_config()
        if m and m != self._cfg_mtime:
            self._cfg_mtime = m
            self.cfg = load_config()
            _log("[locket] config.json đổi -> đã nạp lại")

    def running(self) -> None:
        ctx.log.info(
            "[locket] kit chạy — DoH host=%s, IP=%s, AI mode=%s"
            % (self.cfg["doh_host"], self.cfg["vps_ip"], self.cfg["ai_filter"]["mode"])
        )

    # ------------------------------------------------------------------ utils
    def _is_doh(self, req: http.Request) -> bool:
        host = req.pretty_host.lower()
        return host == self.cfg["doh_host"].lower() and req.path.startswith(self.cfg["doh_path"])

    def _serve_doH(self, flow: http.HTTPFlow) -> bool:
        if DNSRecord is None:
            return False
        req = flow.request
        body = req.content
        if req.method.upper() == "GET":
            q = req.query.get("dns")
            if not q:
                return False
            pad = "=" * (-len(q) % 4)
            try:
                body = base64.urlsafe_b64decode(q + pad)
            except Exception:
                return False
        if not body:
            return False
        try:
            query = DNSRecord.parse(body)
        except Exception:
            return False

        qname = str(query.q.qname).rstrip(".").lower()
        qtype = query.q.qtype
        reply = query.reply()
        reply.header.ra = 1

        def adds(ip: str, aaaa: str = "") -> None:
            """Chỉ trả ĐÚNG loại record mà client hỏi.

            Bản gốc trả ::1 cho mọi truy vấn AAAA — đó là bẫy: iOS Happy Eyeballs
            thử IPv6 trước, connect vào ::1 (chính máy nó) rồi mới fallback IPv4,
            mỗi request chậm 1-2s, nhiều trường hợp fail luôn. Không có IPv6 thì
            trả NOERROR + 0 answer để client dùng thẳng A.
            """
            if qtype == QTYPE.A:
                reply.add_answer(RR(query.q.qname, QTYPE.A, rclass=1, ttl=60, rdata=A(ip)))
            elif qtype == QTYPE.AAAA:
                if aaaa:
                    reply.add_answer(RR(query.q.qname, QTYPE.AAAA, rclass=1, ttl=60, rdata=AAAA(aaaa)))
                # không có aaaa -> trả rỗng, KHÔNG bịa ::1
            elif qtype == QTYPE.ANY:
                reply.add_answer(RR(query.q.qname, QTYPE.A, rclass=1, ttl=60, rdata=A(ip)))
            # QTYPE.HTTPS (65) / SVCB: trả rỗng — nhét A record vào là sai loại, client bỏ qua

        blocked = any(qname == d or qname.endswith("." + d) for d in self.cfg.get("block_domains", []))
        mitmed = any(qname == d or qname.endswith("." + d) for d in self.cfg.get("mitm_domains", []))

        if blocked:
            adds("0.0.0.0")
        elif mitmed:
            adds(self.cfg["vps_ip"])
        else:
            flow.response = self._forward_doh(body)
            return True

        flow.response = http.Response.make(
            200, bytes(reply.pack()), {"content-type": "application/dns-message", "cache-control": "no-store"}
        )
        return True

    def _forward_doh(self, body: bytes) -> http.Response:
        import ssl
        import urllib.request

        try:
            req = urllib.request.Request(
                self.cfg["upstream_doh"],
                data=body,
                headers={"content-type": "application/dns-message", "accept": "application/dns-message"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5, context=ssl.create_default_context()) as resp:
                return http.Response.make(
                    200, resp.read(), {"content-type": "application/dns-message", "cache-control": "no-store"}
                )
        except Exception as exc:
            _log(f"[locket] upstream DoH lỗi: {exc}", "warn")
            return self._forward_udp(body)

    def _forward_udp(self, body: bytes) -> http.Response:
        """Fallback: upstream DoH chết thì hỏi DNS thường, để máy không mất mạng."""
        import socket

        for server in ("1.1.1.1", "8.8.8.8", "9.9.9.9", "208.67.222.222"):
            sock = None
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.settimeout(3)
                sock.sendto(body, (server, 53))
                data, _ = sock.recvfrom(4096)
                return http.Response.make(
                    200, data, {"content-type": "application/dns-message", "cache-control": "no-store"}
                )
            except Exception:
                continue
            finally:
                if sock is not None:
                    sock.close()
        _log("[locket] không hỏi được DNS nào", "warn")
        return http.Response.make(502, b"", {"content-type": "text/plain"})

    def _serve_image(self, flow: http.HTTPFlow) -> bool:
        path = flow.request.path
        if not path.startswith("/locket-img/"):
            return False
        name = path.rsplit("/", 1)[-1].split("?")[0]
        data = self.images.get(name)
        if not data:
            return False
        flow.response = http.Response.make(200, data, {"content-type": "image/jpeg", "cache-control": "max-age=600"})
        return True

    @staticmethod
    def _is_rc(host: str, path: str) -> bool:
        """Nhận diện traffic RevenueCat kể cả khi host bị đổi (reverse proxy / CNAME riêng)."""
        if RC_HOST_RE2.search(host) or "revenuecat" in host:
            return True
        return path.startswith("/v1/subscribers") or path.startswith("/v1/receipts")

    # ----------------------------------------------------------------- request
    def request(self, flow: http.HTTPFlow) -> None:
        self._maybe_reload()
        if self._serve_image(flow) or self._is_doh(flow.request) and self._serve_doH(flow):
            return

        host = flow.request.pretty_host.lower()
        path = flow.request.path.split("?")[0]

        # tránh 304 làm script không đọc được body
        if self._is_rc(host, path) or FIREBASE_RC_RE.search(host):
            for h in ("If-None-Match", "If-Modified-Since", "X-RevenueCat-ETag", "ETag"):
                if h in flow.request.headers:
                    del flow.request.headers[h]

        # AI filter
        if AI_PATH_RE.search(path) and self.cfg["ai_filter"]["mode"] in ("capture", "local"):
            if self._handle_ai(flow):
                return

    def _handle_ai(self, flow: http.HTTPFlow) -> bool:
        mode = self.cfg["ai_filter"]["mode"]
        raw = flow.request.content or b""
        info: dict[str, Any] = {
            "ts": time.strftime("%FT%T"),
            "type": "ai-request",
            "host": flow.request.pretty_host,
            "path": flow.request.path,
            "ua": flow.request.headers.get("user-agent", ""),
            "ctype": flow.request.headers.get("content-type", ""),
            "len": len(raw),
        }
        payload: Any = None
        if raw:
            try:
                payload = json.loads(raw)
            except Exception:
                payload = None
        if isinstance(payload, dict):
            info["keys"] = list(payload.keys())
            info["shape"] = {k: (type(v).__name__ if not isinstance(v, str) else f"str[{len(v)}]") for k, v in payload.items()}
        _log_line(self.cfg["capture_file"], info)

        if mode == "capture":
            return False

        img_bytes, preset_hint = self._extract_image(payload)
        if img_bytes is None:
            return False
        preset = (preset_hint or self.cfg["ai_filter"].get("default_preset") or "photobooth").lower()
        try:
            out = fx.apply_preset(img_bytes, preset)
        except Exception as exc:
            _log(f"[locket] filter lỗi: {exc}", "warn")
            return False

        name = f"{uuid.uuid4().hex}.jpg"
        self.images[name] = out
        while len(self.images) > self.IMAGE_CACHE_MAX:
            self.images.popitem(last=False)
        url = f"{self.cfg['public_base_url'].rstrip('/')}/locket-img/{name}"
        b64 = base64.b64encode(out).decode()
        tpl = self.cfg["ai_filter"].get("response_template") or {}
        body = json.loads(json.dumps(tpl).replace("{{b64}}", b64).replace("{{url}}", url))
        flow.response = http.Response.make(
            200, json.dumps(body).encode(), {"content-type": "application/json"}
        )
        _log_line(self.cfg["capture_file"], {"ts": info["ts"], "type": "ai-served", "preset": preset, "bytes": len(out)})
        return True

    @staticmethod
    def _extract_image(payload: Any) -> tuple[bytes | None, str | None]:
        if not isinstance(payload, dict):
            return None, None
        hint = None
        for k in ("filter", "filterId", "filter_id", "preset", "style", "effect", "name"):
            if isinstance(payload.get(k), str):
                hint = payload[k]
                break
        def _try(v: str) -> bytes | None:
            s = v.split(",", 1)[-1] if v.startswith("data:") else v
            try:
                return base64.b64decode(s + "=" * (-len(s) % 4), validate=False)
            except Exception:
                return None

        keys = ("image", "imageBase64", "image_base64", "base64", "photo", "data", "imageData", "img")
        for k in keys:
            v = payload.get(k)
            if isinstance(v, str) and len(v) > 200:
                out = _try(v)
                if out:
                    return out, hint
        # key long 1 cap: {"image": {"data": "..."}} / {"photo": {"base64": "..."}}
        for k in keys:
            v = payload.get(k)
            if isinstance(v, dict):
                for k2 in keys:
                    v2 = v.get(k2)
                    if isinstance(v2, str) and len(v2) > 200:
                        out = _try(v2)
                        if out:
                            return out, hint
        return None, hint

    # ---------------------------------------------------------------- response
    def response(self, flow: http.HTTPFlow) -> None:
        host = flow.request.pretty_host.lower()
        path = flow.request.path.split("?")[0]
        ctype = (flow.response.headers.get("content-type") or "").lower()

        if self._is_rc(host, path):
            self._patch_revenuecat(flow)
        elif FIREBASE_RC_RE.search(host) or "namespaces/firebase:fetch" in flow.request.path:
            self._patch_remote_config(flow)
        elif AI_PATH_RE.search(path):
            self._log_ai_response(flow, ctype)

    def _patch_revenuecat(self, flow: http.HTTPFlow) -> None:
        if not self.cfg["gold"]["enabled"]:
            return
        try:
            obj = json.loads(flow.response.content)
        except Exception:
            return
        if not isinstance(obj, dict) or "subscriber" not in obj:
            return

        g = self.cfg["gold"]
        sub = obj.setdefault("subscriber", {})
        ent = sub.setdefault("entitlements", {})
        subs = sub.setdefault("subscriptions", {})
        ua = flow.request.headers.get("user-agent", "")
        key = g["entitlement"] if "locket" in ua.lower() else "pro"

        sub_obj = {
            "is_sandbox": False,
            "ownership_type": "PURCHASED",
            "billing_issues_detected_at": None,
            "period_type": "normal",
            "expires_date": g["expires"],
            "grace_period_expires_date": None,
            "unsubscribe_detected_at": None,
            "original_purchase_date": g["purchase"],
            "purchase_date": g["purchase"],
            "store": "app_store",
        }
        ent_obj = {
            "grace_period_expires_date": None,
            "purchase_date": g["purchase"],
            "product_identifier": key,
            "expires_date": g["expires"],
        }
        # ghi nhiều alias: mỗi bản Locket/RevenueCat dùng identifier khác nhau
        aliases = g.get("entitlement_aliases") or ["Gold", "gold", "pro", "premium"]
        if key not in aliases:
            aliases = [key] + list(aliases)
        for a in aliases:
            subs[a] = dict(sub_obj)
            ent[a] = dict(ent_obj, product_identifier=g["product_id"])
        subs[g["product_id"]] = sub_obj
        obj["Attention"] = "Locket Gold • local kit"

        body = json.dumps(obj).encode()
        flow.response.content = body
        flow.response.headers["content-type"] = "application/json"
        flow.response.headers["content-length"] = str(len(body))
        for h in ("etag", "x-revenuecat-etag", "last-modified"):
            if h in flow.response.headers:
                del flow.response.headers[h]
        if self.cfg.get("verbose"):
            _log(f"[locket] RC patched -> {key}")

    def _patch_remote_config(self, flow: http.HTTPFlow) -> None:
        if not self.cfg["remote_config"]["enabled"]:
            return
        try:
            obj = json.loads(flow.response.content)
        except Exception:
            _log_line(self.cfg["capture_file"], {"ts": time.strftime("%FT%T"), "type": "rc-nonjson",
                                                 "host": flow.request.pretty_host,
                                                 "head": flow.response.content[:300].decode("latin1")})
            return
        if not isinstance(obj, dict):
            return
        entries = obj.get("entries")
        if not isinstance(entries, dict):
            return

        changed = 0
        for k, v in list(entries.items()):
            if not isinstance(v, dict) or "value" not in v:
                continue
            val = v["value"]
            if not isinstance(val, str):
                continue
            low = val.strip().lower()
            if low in ("false", "0", "", "off", "none", "disabled"):
                v["value"] = "999" if NUM_KEY_RE.search(k) else "true"
                changed += 1
            elif re.fullmatch(r"\d+", low):
                n = int(low)
                if NUM_KEY_RE.search(k):
                    target = 45 if re.search(r"video|clip", k, re.I) else 999
                    if n < target:
                        v["value"] = str(target)
                        changed += 1
            elif TRUE_KEY_RE.search(k) and low in ("locked", "hidden"):
                v["value"] = "true"
                changed += 1

        for k, val in (self.cfg["remote_config"].get("set") or {}).items():
            if k not in entries:
                entries[k] = {"value": str(val)}
                changed += 1

        body = json.dumps(obj).encode()
        flow.response.content = body
        flow.response.headers["content-type"] = "application/json"
        flow.response.headers["content-length"] = str(len(body))
        for h in ("etag", "cache-control", "last-modified"):
            if h in flow.response.headers:
                del flow.response.headers[h]
        if self.cfg.get("verbose"):
            _log(f"[locket] RemoteConfig patched ({changed} flags, {len(entries)} entries)")
        _log_line(self.cfg["capture_file"], {"ts": time.strftime("%FT%T"), "type": "rc-keys",
                                              "keys": sorted(entries.keys())})

    def _log_ai_response(self, flow: http.HTTPFlow, ctype: str) -> None:
        try:
            head = flow.response.content[:1200].decode("utf-8", "replace")
        except Exception:
            head = ""
        _log_line(self.cfg["capture_file"], {
            "ts": time.strftime("%FT%T"),
            "type": "ai-response",
            "path": flow.request.path,
            "status": flow.response.status_code,
            "ctype": ctype,
            "shape": head[:1200],
        })


addons = [LocketKit()]

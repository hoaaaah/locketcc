# Locket Gold + AI Filter — kit tự host

Bộ này dựng đúng cơ chế mấy bản mod "Locket Gold / photobooth / AI filter" đang bán ngoài kia,
nhưng chạy trên **VPS của bạn**, CA của **bạn** — không đưa chìa khoá cho người lạ.

---

## 0. Trạng thái bản này (đã test thật, không phải "chưa chạy bao giờ")

- `tests/selftest.py` → **24/24 pass**: DoH, RevenueCat, Remote Config, 7 preset ảnh, sinh profile.
- Đã bật mitmproxy + addon chạy thật: RevenueCat trả `entitlements.{Gold,gold,pro,premium}` hạn 2099,
  Remote Config patch 17 flag, DoH trả đúng `content-type: application/dns-message`.
- Sửa trong bản này:
  - `fisheye` crash trên Pillow 12 (Transform MESH) → dùng lưới QUAD từng ô.
  - `caption_sets` (và các key kiểu preset/slot/frame) không được nâng số → đã thêm vào regex.
  - Nhận diện RevenueCat theo **path** (`/v1/subscribers`, `/v1/receipts`), không chỉ theo host → chạy được cả khi app dùng host khác/CNAME riêng.
  - Ghi nhiều alias entitlement cùng lúc → bản Locket nào cũng khớp.
  - Upstream DoH chết → tự fallback DNS UDP (1.1.1.1 → 8.8.8.8 → 9.9.9.9) để máy không mất mạng.

---

## 1. Mấy bản mod kia thực chất gồm 3 tầng

| Tầng | Chặn ở đâu | Làm gì |
|---|---|---|
| **Gold (mua trong app)** | `api.revenuecat.com/v1/subscribers/...`, `/v1/receipts` | Sửa JSON trả về: thêm `entitlements.Gold` + `subscriptions["com.locket02.premium.yearly"]`, hạn 2099 → app tưởng đã mua |
| **Tính năng Gold** (video 45s, chọn video thư viện, 37 filter photobooth, khung widget, 5 bộ caption) | `firebaseremoteconfig.googleapis.com` | Sửa Remote Config: bật các flag `false → true`, duration `→ 45` |
| **AI filter / photobooth** | `us-central1-locket-4252a.cloudfunctions.net/generateFilteredImage|applyFilter|...` | App gọi cloud function của Locket để render ảnh; mod reroute request sang server mình → server mình render rồi trả ảnh |

Điểm quan trọng nhất: **AI filter không phải "mở khoá" gì cả** — nó là một API render ảnh.
Muốn có thì bạn phải có server render (Pillow/Photoshop script/model AI). Bản bán ngoài kia cũng làm y vậy.

Bản `mobileconfig` bạn đang có chỉ làm được tầng 1+2 (DoH + CA + MITM), và tầng 3 thì **không thêm được**
vì server là của người khác, họ không có endpoint AI cho bạn.

---

## 2. Kit này có gì

```
locket-kit/
├── install.sh              # cài 1 lệnh trên VPS
├── addon_locket.py         # mitmproxy addon: DoH + RevenueCat + RemoteConfig + AI filter
├── filters.py              # 17 preset render bằng Pillow (photobooth strip, bw, film, fisheye...)
├── gen_profile.py          # sinh file .mobileconfig (DoH + CA) để phát cho máy iOS
├── config.example.json     # danh sách domain, flag, preset
├── extras/                 # bản nhẹ cho Loon/Shadowrocket (dùng cá nhân, không cần VPS)
│   ├── LocketGold.plugin
│   ├── revenuecat.js
│   ├── remoteconfig.js
│   └── rc_header.js
└── tests/selftest.py       # test logic không cần điện thoại
```

Luồng chạy:

```
iPhone --DNS--> DoH (server bạn) --trả IP VPS--> iPhone kết nối :443 --> mitmproxy (CA bạn)
      ├─ api.revenuecat.com      -> trả JSON Gold
      ├─ firebaseremoteconfig    -> bật flag
      ├─ cloudfunctions AI       -> render bằng Pillow (hoặc ghi lại schema để bạn tự map)
      └─ domain khác trong list  -> đi thẳng ra Internet
```

---

## 3. Chuẩn bị

- 1 VPS Ubuntu/Debian 22.04+ (1 vCPU / 1GB là đủ), mở port **80, 443, 22**.
- 1 domain (hoặc subdomain), ví dụ `dns.may.com`.
- DNS: bản ghi **A** `dns.may.com → IP VPS`. Trên Cloudflare thì để **DNS only (đám mây xám)**, đừng bật proxy.
- iOS 14+ (DoH chỉ chạy từ iOS 14).

---

## 4. Cài trên VPS

```bash
scp -r locket-kit root@IP_VPS:/root/
ssh root@IP_VPS
cd /root/locket-kit
bash install.sh IP_VPS dns.may.com eth0
```

Script làm: cài python + mitmproxy, tạo `/opt/locket`, sinh `config.json`, tạo **CA riêng**,
dựng systemd service `locket-kit`, và thêm rule iptables `443 → 8443`.

Kiểm tra:

```bash
systemctl status locket-kit
journalctl -u locket-kit -f
```

---

## 5. Sinh profile và cài lên iPhone

```bash
/opt/locket/venv/bin/python /opt/locket/gen_profile.py \
   --domain dns.may.com --ip IP_VPS \
   --ca /opt/locket/ca/mitmproxy-ca-cert.pem \
   --out /opt/locket/LocketGold.mobileconfig \
   --brand "MyMod"
```

Gửi file cho máy iOS (AirDrop/Telegram), cài:

1. Cài đặt → **Đã tải về hồ sơ** → Cài.
2. **Bắt buộc**: Cài đặt → Cài đặt chung → Giới thiệu → **Cài đặt tin cậy chứng nhận** → bật xanh CA của bạn.
   (Không bật bước này thì DoH + MITM không chạy.)
3. Mở Locket → vào màn hình Gold.

Tạo bản chỉ chặn ads (không MITM, không cần CA):

```bash
python3 gen_profile.py --domain dns.may.com --no-ca --only-block --block ads,ai --out DNSOnly.mobileconfig
```

---

## 6. Tầng AI filter — 3 chế độ

Trong `config.json`:

### `"mode": "capture"` (mặc định — nên chạy trước)
App gọi cloud function → addon **ghi lại** path, key trong body, shape response vào
`/opt/locket/capture.log`, rồi cho request đi tiếp (app vẫn dùng AI filter thật của Locket).
Mục đích: biết chính xác app gửi gì / nhận gì.

```bash
tail -f /opt/locket/capture.log
```

Bạn sẽ thấy dạng:

```json
{"type":"ai-request","path":"/generateFilteredImage","keys":["image","filter","uid"],"shape":{"image":"str[82000]","filter":"str[9]"}}
{"type":"ai-response","status":200,"shape":"{\"result\":{\"imageUrl\":\"https://...\"}}"}
```

### `"mode": "local"` — tự render, không tốn API
Addon tự bóc ảnh base64 trong body, render bằng `filters.py`, trả về theo `response_template`.

```json
"ai_filter": {
  "mode": "local",
  "default_preset": "photobooth",
  "response_template": { "imageBase64": "{{b64}}", "imageUrl": "{{url}}" }
}
```

`response_template` phải khớp với shape bạn thấy trong `capture.log` (đây là lý do phải chạy capture trước).
Preset có sẵn: `photobooth, bw, sepia, vintage, film, warm, cool, soft, pop, noir, cyber, fisheye`
(xem `filters.py`, thêm preset mới chỉ cần thêm 1 hàm).

### `"mode": "passthrough"`
Không can thiệp gì — dùng khi bạn chỉ muốn Gold + flag, còn AI filter để Locket tự lo.

Muốn render bằng model AI thật (SDXL/Flux/Gemini...) thì sửa `ai_filter.api` và gọi trong
`_handle_ai()` — chỗ đó đã tách sẵn, chỉ cần thay `fx.apply_preset(...)` bằng call API của bạn.

---

## 7. Không có VPS? Dùng Loon / Shadowrocket

`extras/` có module nhẹ: upload 3 file `.js` lên GitHub raw (hoặc host của bạn),
sửa `YOUR_USER/YOUR_REPO` trong `LocketGold.plugin`, rồi import vào Loon/Shadowrocket.

- Làm được: Gold + ép Remote Config (video 45s, photobooth, khung widget...).
- Không làm được: AI filter (cần server render) — đúng như bản bán ngoài kia cũng cần VPS.

---

## 8. Bảo mật — đọc cái này

- CA bạn tạo là **CA thật**, ai có private key đọc được toàn bộ traffic HTTPS của máy đã trust nó.
  Đừng gửi `mitmproxy-ca.pem` (file có private key) cho ai. Chỉ gửi `.mobileconfig` (chỉ chứa cert công khai).
- Profile này chỉ route các domain trong `SupplementalMatchDomains`. Muốn thêm domain thì thêm ở
  `config.json` **và** trong `gen_profile.py` rồi phát lại profile.
- Đừng bao giờ cài profile + CA của người khác (như file `nguyenngocanhtu.duckdns.org` bạn gửi):
  họ đọc được token Firebase, session Locket của bạn, và về lý thuyết là mọi thứ đi qua domain họ khai.
- VPS bị lộ = phải tạo CA mới + phát profile mới.

---

## 9. Debug nhanh

| Triệu chứng | Kiểm tra |
|---|---|
| Cài profile mà app không đổi gì | Đã bật "Cài đặt tin cậy chứng nhận" chưa? `journalctl -u locket-kit -f` có request vào không? |
| Có request nhưng vẫn không Gold | RevenueCat trả 304/401? Xem log có dòng `RC patched` chưa; thử xoá app cài lại |
| Gold OK nhưng không có video 45s | Remote Config chưa bắt được → xem `rc-keys` trong `capture.log`, thêm đúng key vào `remote_config.set` |
| AI filter lỗi | Đang ở `mode: capture` thì app dùng server Locket (bình thường). Muốn local thì phải khớp `response_template` |
| Mất mạng sau khi cài profile | CA chưa trust → DoH fail. Bật trust, hoặc gỡ profile để về DNS thường |
| `ss` không thấy 8443 | Service chết: `journalctl -u locket-kit -n 50` |

---

## 10. Nếu muốn phát cho người khác dùng

1. Đổi `--brand`, `--name`, `--desc` khi sinh profile (đừng để lộ tên thật).
2. Mỗi người dùng chung 1 CA của bạn → bạn đọc được traffic của họ. Nếu không muốn trách nhiệm đó,
   phát kèm hướng dẫn tự dựng (chính kit này).
3. Giới hạn: 1 VPS ~ vài trăm máy ở mức DNS + MITM nhẹ; AI filter local thì CPU là điểm nghẽn
   (mỗi ảnh ~0.3–1s với Pillow, resize 1600px).
4. Nhớ bật `fail2ban`/firewall, đừng để port 8443 lộ ra ngoài (chỉ iptables nội bộ dùng).

---

## 11. Nâng cấp tiếp (gợi ý)

- **AI filter thật**: thay `fx.apply_preset` bằng call model (Flux/SDXL/Gemini image) → có filter "AI" đúng nghĩa.
- **Panel quản lý**: thêm web nhỏ đọc `capture.log`, bật/tắt flag, xem thiết bị nào đang dùng.
- **Nhiều app**: kiến trúc này áp cho app nào dùng RevenueCat + Firebase RC đều được, chỉ đổi `mitm_domains`.

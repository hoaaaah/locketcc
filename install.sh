#!/usr/bin/env bash
# locket-kit installer — Ubuntu/Debian 22.04+ (chạy bằng root)
# Cách dùng:  bash install.sh <IP_VPS> <DOMAIN_DOH> [interface]
# Ví dụ:      bash install.sh 45.77.1.2 dns.may.com eth0
set -euo pipefail

IP="${1:-}"
DOH="${2:-}"
IFACE="${3:-$(ip route | awk '/default/ {print $5; exit}')}"

if [[ -z "$IP" || -z "$DOH" ]]; then
  echo "Dùng: bash install.sh <IP_VPS> <DOMAIN_DOH> [interface]"
  exit 1
fi
if [[ $EUID -ne 0 ]]; then
  echo "Chạy bằng root: sudo bash install.sh ..."
  exit 1
fi

echo "==> [1/7] Cài gói cần thiết"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip iptables curl ca-certificates >/dev/null

echo "==> [2/7] Tạo /opt/locket"
mkdir -p /opt/locket/{ca,logs}
cp -f addon_locket.py filters.py gen_profile.py /opt/locket/
cp -f config.example.json /opt/locket/config.example.json

echo "==> [3/7] Python venv + thư viện"
if [[ ! -d /opt/locket/venv ]]; then
  python3 -m venv /opt/locket/venv
fi
/opt/locket/venv/bin/pip -q install --upgrade pip
/opt/locket/venv/bin/pip -q install mitmproxy dnslib pillow requests

echo "==> [4/7] Sinh config.json"
if [[ ! -f /opt/locket/config.json ]]; then
  sed -e "s#\"vps_ip\": \"1.2.3.4\"#\"vps_ip\": \"$IP\"#" \
      -e "s#\"doh_host\": \"dns.may.com\"#\"doh_host\": \"$DOH\"#" \
      -e "s#\"public_base_url\": \"https://dns.may.com\"#\"public_base_url\": \"https://$DOH\"#" \
      /opt/locket/config.example.json > /opt/locket/config.json
  echo "    đã tạo /opt/locket/config.json"
else
  echo "    config.json đã có, giữ nguyên"
fi

echo "==> [5/7] Tạo CA (mitmproxy)"
/opt/locket/venv/bin/mitmdump --set confdir=/opt/locket/ca --listen-port 9999 -q &
CA_PID=$!
sleep 4
kill "$CA_PID" 2>/dev/null || true
sleep 1
if [[ ! -f /opt/locket/ca/mitmproxy-ca-cert.pem ]]; then
  echo "!! Không tạo được CA, kiểm tra lại mitmproxy"
  exit 1
fi
echo "    CA: /opt/locket/ca/mitmproxy-ca-cert.pem"

echo "==> [6/7] Tạo systemd service"
cat >/etc/systemd/system/locket-kit.service <<EOF
[Unit]
Description=Locket Kit (DoH + MITM)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
Environment=PYTHONUNBUFFERED=1
Environment=LOCKET_CONFIG=/opt/locket/config.json
ExecStartPre=-/sbin/iptables -t nat -D PREROUTING -i $IFACE -p tcp --dport 443 -j REDIRECT --to-port 8443
ExecStartPre=/sbin/iptables -t nat -I PREROUTING 1 -i $IFACE -p tcp --dport 443 -j REDIRECT --to-port 8443
ExecStartPre=-/sbin/iptables -D INPUT -i $IFACE -p udp --dport 443 -j DROP
ExecStartPre=/sbin/iptables -I INPUT 1 -i $IFACE -p udp --dport 443 -j DROP
ExecStart=/opt/locket/venv/bin/mitmdump -s /opt/locket/addon_locket.py \\
    --mode transparent --listen-host 0.0.0.0 --listen-port 8443 \\
    --set confdir=/opt/locket/ca --set connection_strategy=lazy \\
    --set block_global=false --set flow_detail=0
ExecStopPost=-/sbin/iptables -t nat -D PREROUTING -i $IFACE -p tcp --dport 443 -j REDIRECT --to-port 8443
ExecStopPost=-/sbin/iptables -D INPUT -i $IFACE -p udp --dport 443 -j DROP
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable locket-kit >/dev/null 2>&1 || true
systemctl restart locket-kit

echo "==> [7/7] Firewall + kiểm tra DNS"
# ufw đang bật thì mở 443 (nếu không mở, iPhone không vào được -> DoH chết)
if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -qi "Status: active"; then
  ufw allow 443/tcp >/dev/null 2>&1 || true
  ufw allow 80/tcp  >/dev/null 2>&1 || true
  echo "    ufw: đã mở 443/tcp + 80/tcp"
fi
# bản ghi A của domain phải trỏ đúng IP VPS
RESOLVED=$(getent hosts "$DOH" | awk '{print $1; exit}' || true)
if [[ "$RESOLVED" != "$IP" ]]; then
  echo "    !! $DOH đang trỏ về '${RESOLVED:-không phân giải được}', cần trỏ về $IP (Cloudflare: DNS only, tắt proxy)"
fi

sleep 3
systemctl --no-pager --lines=5 status locket-kit || true
ss -lntp | grep -E ':8443' || echo "!! chưa thấy port 8443"

cat <<EOF

Xong phần server.

Bước tiếp:
  1) Sinh profile:
     /opt/locket/venv/bin/python /opt/locket/gen_profile.py \\
        --domain $DOH --ip $IP \\
        --ca /opt/locket/ca/mitmproxy-ca-cert.pem \\
        --out /opt/locket/LocketGold.mobileconfig --brand "MyMod"
  2) Gửi file .mobileconfig cho máy iOS cài.
  3) TRUST CA ngay: Cài đặt > Cài đặt chung > Giới thiệu > Cài đặt tin cậy chứng nhận
     > bật công tắc cho CA của bạn.
  4) Mở Locket -> kiểm tra Gold. Xem log: journalctl -u locket-kit -f
  5) Xem dữ liệu AI filter thu được: tail -f /opt/locket/capture.log

Lưu ý DNS: bản ghi A của $DOH phải trỏ về $IP (Cloudflare để DNS only, không bật proxy).
EOF

#!/usr/bin/env bash
set -euo pipefail

# Chuẩn bị thư mục overlay `files/` nhúng toàn bộ Khanh Router OS vào ROM Xiaomi R3P
# Dùng được cả trong GitHub Actions lẫn máy Linux/WSL cục bộ.

SRC_DIR="${1:-$(pwd)}"
OUT_DIR="${2:-$(pwd)/rom/build/files}"
PY_VER="${3:-3.9}"

echo "==> Đang tạo rootfs overlay Khanh Router OS tại: $OUT_DIR (Python $PY_VER)"
rm -rf "$OUT_DIR"
mkdir -p \
  "$OUT_DIR/root/router_ui" \
  "$OUT_DIR/etc/init.d" \
  "$OUT_DIR/etc/rc.d" \
  "$OUT_DIR/etc/uci-defaults" \
  "$OUT_DIR/etc/opkg" \
  "$OUT_DIR/usr/lib/python${PY_VER}/site-packages"

# 1. Copy toàn bộ mã nguồn Khanh Router OS đã tách module
cp -f "$SRC_DIR/app.py" "$OUT_DIR/root/router_ui/app.py"
for d in core proxy network system web workers static templates; do
  if [ -d "$SRC_DIR/$d" ]; then
    cp -r "$SRC_DIR/$d" "$OUT_DIR/root/router_ui/$d"
  fi
done
find "$OUT_DIR/root/router_ui" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
find "$OUT_DIR/root/router_ui" -type f -name "*.pyc" -delete 2>/dev/null || true

# Đánh dấu đã cài đủ gói sẵn trong ROM (không hiện bảng hướng dẫn cài gói lúc mới mở web)
echo '{"done": true}' > "$OUT_DIR/root/router_ui/setup.json"
chmod 700 "$OUT_DIR/root/router_ui"

# 2. Nhúng sẵn thư viện pure-Python waitress & blinker (không cần pip3 trên router!)
echo "==> Nhúng thư viện pure-Python: waitress, blinker"
python3 -m pip install --no-deps --no-compile --target "$OUT_DIR/usr/lib/python${PY_VER}/site-packages" \
  "waitress==2.1.2" "blinker==1.6.3"
find "$OUT_DIR/usr/lib/python${PY_VER}/site-packages" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
find "$OUT_DIR/usr/lib/python${PY_VER}/site-packages" -type d -name "*.dist-info" -exec rm -rf {} + 2>/dev/null || true

# 3. Tạo dịch vụ tự động khởi động Khanh Router OS
cat << 'EOF' > "$OUT_DIR/etc/init.d/khanh-router"
#!/bin/sh /etc/rc.common
START=99
USE_PROCD=1
start_service() {
    procd_open_instance
    procd_set_param command /usr/bin/python3 /root/router_ui/app.py
    procd_set_param respawn 3600 5 0
    procd_set_param stdout 1
    procd_set_param stderr 1
    procd_close_instance
}
EOF
chmod 755 "$OUT_DIR/etc/init.d/khanh-router"
ln -sf "../init.d/khanh-router" "$OUT_DIR/etc/rc.d/S99khanh-router"

# 4. Kho mở rộng eko.one.pl (OpenWrt 21.02 mipsel_24kc)
cat << 'EOF' > "$OUT_DIR/etc/opkg/customfeeds.conf"
src/gz eko1 https://dl.eko.one.pl/openwrt-21.02/packages/mipsel_24kc/eko1
EOF

# 5. Banner thương hiệu Khanh Router OS
VER=$(sed -n "s/^VERSION = '\([^']*\)'.*/\1/p" "$SRC_DIR/app.py" | head -n1)
cat << EOF > "$OUT_DIR/etc/banner"
  _  ___   _    _    _   _ _   _   ____   ___  _   _ _____ _____ ____
 | |/ / | | |  / \\  | \\ | | | | | |  _ \\ / _ \\| | | |_   _| ____|  _ \\
 | ' /| |_| | / _ \\ |  \\| | |_| | | |_) | | | | | | | | | |  _| | |_) |
 | . \\|  _  |/ ___ \\| |\\  |  _  | |  _ <| |_| | |_| | | | | |___|  _ <
 |_|\\_\\_| |_/_/   \\_\\_| \\_|_| |_| |_| \\_\\\\___/ \\___/  |_| |_____|_| \\_\\

  KHANH ROUTER OS v${VER:-9.5.11} — Xiaomi Mi Router 3 Pro (R3P)
  Web UI: http://192.168.5.1  (Standalone Firmware · No LuCI)
 -----------------------------------------------------------------------
EOF

# 6. Script cấu hình lần khởi động đầu tiên (/etc/uci-defaults/99-khanh-router-os)
cat << 'EOF' > "$OUT_DIR/etc/uci-defaults/99-khanh-router-os"
#!/bin/sh

# Tên máy, múi giờ Việt Nam & NTP
uci set system.@system[0].hostname='KhanhRouter'
uci set system.@system[0].timezone='UTC-7'
uci set system.@system[0].zonename='Asia/Ho_Chi_Minh'
uci set system.ntp='timeserver'
uci set system.ntp.enabled='1'
uci set system.ntp.enable_server='0'
uci del system.ntp.server >/dev/null 2>&1
uci add_list system.ntp.server='0.openwrt.pool.ntp.org'
uci add_list system.ntp.server='1.openwrt.pool.ntp.org'
uci add_list system.ntp.server='time.google.com'
uci commit system

# Bật sẵn Wi-Fi 2.4G & 5G khi mới nạp ROM để dễ truy cập ngay
for r in radio0 radio1; do
    if [ "$(uci -q get wireless.$r)" = "wifi-device" ]; then
        uci set wireless.$r.disabled='0'
        uci set wireless.$r.country='VN'
    fi
done
if [ "$(uci -q get wireless.default_radio0)" = "wifi-iface" ]; then
    uci set wireless.default_radio0.ssid='KhanhRouter_2G'
    uci set wireless.default_radio0.encryption='psk2'
    uci set wireless.default_radio0.key='12345678'
fi
if [ "$(uci -q get wireless.default_radio1)" = "wifi-iface" ]; then
    uci set wireless.default_radio1.ssid='KhanhRouter_5G'
    uci set wireless.default_radio1.encryption='psk2'
    uci set wireless.default_radio1.key='12345678'
fi
uci commit wireless

# Cấu hình IP LAN mặc định 192.168.5.1 + Tailscale interface & firewall LAN
uci set network.lan.ipaddr='192.168.5.1'
uci set network.lan.netmask='255.255.255.0'
uci set network.tailscale=interface
uci set network.tailscale.proto='none'
uci set network.tailscale.device='tailscale0'
uci commit network

LAN_ZONE=$(uci -q show firewall | sed -n "s/^firewall\.\(@zone\[[0-9]*\]\)\.name='lan'$/\1/p" | head -n1)
[ -z "$LAN_ZONE" ] && LAN_ZONE='@zone[0]'
uci del_list firewall.$LAN_ZONE.network='tailscale' >/dev/null 2>&1
uci add_list firewall.$LAN_ZONE.network='tailscale'

WAN_ZONE=$(uci -q show firewall | sed -n "s/^firewall\.\(@zone\[[0-9]*\]\)\.name='wan'$/\1/p" | head -n1)
if [ -n "$WAN_ZONE" ]; then
    for w in wwan wwan_4; do
        uci del_list firewall.$WAN_ZONE.network="$w" >/dev/null 2>&1
        uci add_list firewall.$WAN_ZONE.network="$w"
    done
fi
uci commit firewall

# Vá sẵn lỗi kinh điển Dell DW5821e (`required pin: 3 - pin2`) trong /lib/netifd/proto/mbim.sh
if [ -f /lib/netifd/proto/mbim.sh ] && ! grep -q "KHANH_DW5821E_PIN2_FIX" /lib/netifd/proto/mbim.sh; then
    cp -f /lib/netifd/proto/mbim.sh /lib/netifd/proto/mbim.sh.orig
    python3 - << 'PYEOF'
import os, re
p = '/lib/netifd/proto/mbim.sh'
t = open(p).read()
def repl(m):
    ind, cmd = m.group(1), m.group(2).strip()
    return (
        f'{ind}# KHANH_DW5821E_PIN2_FIX\n'
        f'{ind}_kh_po=$({cmd} 2>&1); _kh_prc=$?\n'
        f'{ind}echo "$_kh_po"\n'
        f'{ind}[ "$_kh_prc" -eq 0 ] || [ "$_kh_prc" -eq 3 ] || echo "$_kh_po" | grep -qi "pin2" || {{'
    )
nt, n = re.subn(r'^([ \t]*)(umbim\b[^\n]*\bpinstate)[ \t]*\|\|[ \t]*\{[ \t]*$', repl, t, count=1, flags=re.M)
if n:
    open(p, 'w').write(nt)
    os.chmod(p, 0o755)
PYEOF
fi

# Dọn sạch hotplug usbmode nếu còn sót (tránh xung đột Dell DW5821e)
rm -f /etc/hotplug.d/usb/*usbmode* 2>/dev/null || true

# Đặt mật khẩu root mặc định (giống install.sh)
ROOT_PW='@Khanh2001'
printf '%s\n%s\n' "$ROOT_PW" "$ROOT_PW" | passwd root >/dev/null 2>&1
unset ROOT_PW

# Bật các dịch vụ cần thiết
/etc/init.d/sysntpd enable >/dev/null 2>&1
/etc/init.d/tailscale enable >/dev/null 2>&1
/etc/init.d/khanh-router enable >/dev/null 2>&1

exit 0
EOF
chmod 755 "$OUT_DIR/etc/uci-defaults/99-khanh-router-os"

echo "==> Đã hoàn tất overlay rootfs Khanh Router OS!"

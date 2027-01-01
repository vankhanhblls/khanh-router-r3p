#!/usr/bin/env bash
set -euo pipefail

# Chuẩn bị rootfs overlay KHANH OS Lite (4G & VPN Edition) cho đa nền tảng (Xiaomi, Newifi, JCG, HiWiFi, x86/x64, ARM64)
# Tích hợp mã hóa gói hệ thống (HMAC-SHA256-CTR) & chữ ký số RSA-2048 chống bung sửa ROM.

SRC_DIR="${1:-$(pwd)}"
OUT_DIR="${2:-$(pwd)/rom/build/files}"
PY_VER="${3:-3.9}"
BOARD_ID="${4:-r3p}"
KEY_DIR="${5:-/tmp/khanh_rom_keys}"
PKG_ARCH="${6:-mipsel_24kc}"
NATIVE_CC="${7:-}"
NATIVE_STRIP="${8:-}"

case "$BOARD_ID" in
  r3p)           BOARD_LABEL="Xiaomi Mi Router 3 Pro (R3P)" ;;
  r3g)           BOARD_LABEL="Xiaomi Mi Router 3G (R3G)" ;;
  mi4)           BOARD_LABEL="Xiaomi Mi Router 4" ;;
  mi-ac2100)     BOARD_LABEL="Xiaomi Mi Router AC2100" ;;
  redmi-ac2100)  BOARD_LABEL="Xiaomi Redmi Router AC2100" ;;
  newifi-d2)     BOARD_LABEL="Newifi D2 (Newifi 3)" ;;
  newifi-d1)     BOARD_LABEL="Newifi D1" ;;
  jcg-q20)       BOARD_LABEL="JCG Q20" ;;
  hiwifi-hc5962) BOARD_LABEL="HiWiFi HC5962 (B70)" ;;
  x86-64)        BOARD_LABEL="PC / Soft Router x86_64" ;;
  x86-32)        BOARD_LABEL="PC / Soft Router x86 32-bit" ;;
  nanopi-r2s)    BOARD_LABEL="NanoPi R2S (ARM64)" ;;
  rpi4)          BOARD_LABEL="Raspberry Pi 4 (ARM64)" ;;
  *)             BOARD_LABEL="KHANH Router ($BOARD_ID)" ;;
esac

echo "==> Đang tạo rootfs overlay KHANH OS ($BOARD_LABEL) tại: $OUT_DIR (Python $PY_VER)"
rm -rf "$OUT_DIR"
mkdir -p \
  "$OUT_DIR/root/router_ui" \
  "$OUT_DIR/etc/init.d" \
  "$OUT_DIR/etc/rc.d" \
  "$OUT_DIR/etc/uci-defaults" \
  "$OUT_DIR/etc/sysctl.d" \
  "$OUT_DIR/etc/opkg" \
  "$OUT_DIR/usr/lib/python${PY_VER}/site-packages"

# 1. Copy mã nguồn KHANH OS tối giản (chỉ 4G, VPN, Wi-Fi, LAN, WAN)
cp -f "$SRC_DIR/app.py" "$OUT_DIR/root/router_ui/app.py"
for d in core proxy network web workers static templates; do
  if [ -d "$SRC_DIR/$d" ]; then
    cp -r "$SRC_DIR/$d" "$OUT_DIR/root/router_ui/$d"
  fi
done
find "$OUT_DIR/root/router_ui" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
find "$OUT_DIR/root/router_ui" -type f -name "*.pyc" -delete 2>/dev/null || true
chmod 700 "$OUT_DIR/root/router_ui"

# 2. Nhúng sẵn waitress & blinker pure-Python
echo "==> Nhúng thư viện pure-Python: waitress, blinker"
python3 -m pip install --no-deps --no-compile --target "$OUT_DIR/usr/lib/python${PY_VER}/site-packages" \
  "waitress==2.1.2" "blinker==1.6.3"
find "$OUT_DIR/usr/lib/python${PY_VER}/site-packages" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
find "$OUT_DIR/usr/lib/python${PY_VER}/site-packages" -type d -name "*.dist-info" -exec rm -rf {} + 2>/dev/null || true

# 3. Ép múi giờ GMT+7 (ICT-7) sẵn trong /etc/TZ + tối ưu TCP/Network giảm ping VPN giống điện thoại
echo "ICT-7" > "$OUT_DIR/etc/TZ"

cat << 'EOF' > "$OUT_DIR/etc/sysctl.d/99-khanh-lowlatency.conf"
net.ipv4.tcp_fastopen = 3
net.ipv4.tcp_low_latency = 1
net.ipv4.tcp_slow_start_after_idle = 0
net.ipv4.tcp_tw_reuse = 1
net.ipv4.tcp_fin_timeout = 15
net.ipv4.tcp_keepalive_time = 60
net.core.rmem_max = 4194304
net.core.wmem_max = 4194304
net.ipv4.tcp_rmem = 4096 131072 4194304
net.ipv4.tcp_wmem = 4096 131072 4194304
net.netfilter.nf_conntrack_max = 32768
net.netfilter.nf_conntrack_tcp_timeout_established = 1800
net.netfilter.nf_conntrack_udp_timeout = 60
net.netfilter.nf_conntrack_udp_timeout_stream = 180
EOF

# Phân bổ ngắt mạng RPS đều sang cả 4 luồng CPU MT7621 & mở vùng phát Wi-Fi công suất cao khi khởi động
cat << 'EOF' > "$OUT_DIR/etc/rc.local"
for q in /sys/class/net/*/queues/rx-0/rps_cpus; do
    [ -w "$q" ] && echo f > "$q" 2>/dev/null
done
iw reg set BO >/dev/null 2>&1 || true
sysctl -p /etc/sysctl.d/99-khanh-lowlatency.conf >/dev/null 2>&1 || true
exit 0
EOF
chmod 755 "$OUT_DIR/etc/rc.local"

# 4. Dịch vụ tự khởi động KHANH OS
if [ -n "$NATIVE_CC" ]; then
cat << 'EOF' > "$OUT_DIR/etc/init.d/khanh-router"
#!/bin/sh /etc/rc.common
START=99
USE_PROCD=1
start_service() {
    procd_open_instance
    procd_set_param env TZ=ICT-7
    procd_set_param command /usr/sbin/khanh-core
    procd_set_param respawn 3600 5 0
    procd_set_param stdout 1
    procd_set_param stderr 1
    procd_close_instance
}
EOF
else
cat << 'EOF' > "$OUT_DIR/etc/init.d/khanh-router"
#!/bin/sh /etc/rc.common
START=99
USE_PROCD=1
start_service() {
    procd_open_instance
    procd_set_param env TZ=ICT-7
    procd_set_param command /usr/bin/python3 /root/router_ui/app.py
    procd_set_param respawn 3600 5 0
    procd_set_param stdout 1
    procd_set_param stderr 1
    procd_close_instance
}
EOF
fi
chmod 755 "$OUT_DIR/etc/init.d/khanh-router"
ln -sf "../init.d/khanh-router" "$OUT_DIR/etc/rc.d/S99khanh-router"

# 5. Kho mở rộng cài gói SMS & cấu hình giữ dữ liệu người dùng khi cập nhật OTA (sysupgrade)
cat << EOF > "$OUT_DIR/etc/opkg/customfeeds.conf"
src/gz eko1 https://dl.eko.one.pl/openwrt-21.02/packages/${PKG_ARCH}/eko1
EOF

cat << 'EOF' > "$OUT_DIR/etc/sysupgrade.conf"
/root/router_ui/proxy_data.json
/root/router_ui/auth.json
/root/router_ui/lte.json
/root/router_ui/sms_sent.json
/root/router_ui/ota.json
EOF

# 6. Banner KHANH OS
VER=$(sed -n "s/^VERSION = '\([^']*\)'.*/\1/p" "$SRC_DIR/core/config.py" | head -n1)
cat << EOF > "$OUT_DIR/etc/banner"
  _  ___   _    _    _   _ _   _    ___  ____
 | |/ / | | |  / \\  | \\ | | | | |  / _ \\/ ___|
 | ' /| |_| | / _ \\ |  \\| | |_| | | | | \\___ \\
 | . \\|  _  |/ ___ \\| |\\  |  _  | | |_| |___) |
 |_|\\_\\_| |_/_/   \\_\\_| \\_|_| |_|  \\___/|____/

  KHANH OS v${VER:-15.0.0} — Lite 4G & VPN Edition (${BOARD_LABEL})
  Web: http://192.168.5.1 · Wi-Fi: Van Khanh
 ---------------------------------------------------------------
EOF

# 7. Script cấu hình lần khởi động đầu tiên
cat << 'EOF' > "$OUT_DIR/etc/uci-defaults/99-khanh-router-os"
#!/bin/sh

# Ép cứng múi giờ GMT+7 (Asia/Ho_Chi_Minh / ICT-7)
echo "ICT-7" > /etc/TZ
uci set system.@system[0].hostname='KHANH'
uci set system.@system[0].timezone='ICT-7'
uci set system.@system[0].zonename='Asia/Ho_Chi_Minh'
uci set system.ntp='timeserver'
uci set system.ntp.enabled='1'
uci set system.ntp.enable_server='0'
uci del system.ntp.server >/dev/null 2>&1
uci add_list system.ntp.server='0.pool.ntp.org'
uci add_list system.ntp.server='1.pool.ntp.org'
uci add_list system.ntp.server='time.google.com'
uci commit system

# Địa chỉ LAN mặc định 192.168.5.1
uci set network.lan.ipaddr='192.168.5.1'
uci set network.lan.netmask='255.255.255.0'
uci commit network

# Bật Wi-Fi mặc định công suất cao (ẩn tối ưu phát sóng mạnh như Padavan):
# - Vùng BO mở ngưỡng 30 dBm (driver mt76 ghim tối đa PA EEPROM phần cứng R3P/R3G, không bị bóp 20 dBm)
# - Bật LDPC, STBC, Short-GI, noscan, SU/MU Beamforming & kênh 5G 149 (UNII-3 công suất đỉnh, 0s DFS)
RADIO_2G='radio0'
RADIO_5G='radio1'
for r in radio0 radio1; do
    if [ "$(uci -q get wireless.$r)" = "wifi-device" ]; then
        uci set wireless.$r.disabled='0'
        uci set wireless.$r.country='BO'
        uci set wireless.$r.txpower='28'
        uci set wireless.$r.noscan='1'
        uci set wireless.$r.ldpc='1'
        uci set wireless.$r.tx_stbc='1'
        uci set wireless.$r.rx_stbc='1'
        B=$(uci -q get wireless.$r.band)
        H=$(uci -q get wireless.$r.hwmode)
        [ "$B" = "2g" ] || [ "$H" = "11g" ] && RADIO_2G="$r"
        [ "$B" = "5g" ] || [ "$H" = "11a" ] && RADIO_5G="$r"
    fi
done

if [ "$(uci -q get wireless.$RADIO_2G)" = "wifi-device" ]; then
    uci set wireless.$RADIO_2G.htmode='HT40'
    uci set wireless.$RADIO_2G.short_gi_40='1'
    uci set wireless.default_${RADIO_2G}=wifi-iface
    uci set wireless.default_${RADIO_2G}.device="$RADIO_2G"
    uci set wireless.default_${RADIO_2G}.mode='ap'
    uci set wireless.default_${RADIO_2G}.network='lan'
    uci set wireless.default_${RADIO_2G}.ssid='Van Khanh'
    uci set wireless.default_${RADIO_2G}.encryption='none'
    uci -q delete wireless.default_${RADIO_2G}.key
    uci set wireless.default_${RADIO_2G}.wmm='1'
    uci -q delete wireless.default_${RADIO_2G}.disabled
fi
if [ "$(uci -q get wireless.$RADIO_5G)" = "wifi-device" ] && [ "$RADIO_5G" != "$RADIO_2G" ]; then
    uci set wireless.$RADIO_5G.channel='149'
    uci set wireless.$RADIO_5G.htmode='VHT80'
    uci set wireless.$RADIO_5G.short_gi_80='1'
    uci set wireless.$RADIO_5G.su_beamformer='1'
    uci set wireless.$RADIO_5G.su_beamformee='1'
    uci set wireless.$RADIO_5G.mu_beamformer='1'
    uci set wireless.$RADIO_5G.vht_max_a_mpdu_len_exp='7'
    uci set wireless.default_${RADIO_5G}=wifi-iface
    uci set wireless.default_${RADIO_5G}.device="$RADIO_5G"
    uci set wireless.default_${RADIO_5G}.mode='ap'
    uci set wireless.default_${RADIO_5G}.network='lan'
    uci set wireless.default_${RADIO_5G}.ssid='Van Khanh 5G'
    uci set wireless.default_${RADIO_5G}.encryption='none'
    uci -q delete wireless.default_${RADIO_5G}.key
    uci set wireless.default_${RADIO_5G}.wmm='1'
    uci -q delete wireless.default_${RADIO_5G}.disabled
fi
uci commit wireless
iw reg set BO >/dev/null 2>&1 || true

# Đưa giao diện 4G (wwan / wwan_4) vào vùng tường lửa WAN
WAN_ZONE=$(uci -q show firewall | sed -n "s/^firewall\.\(@zone\[[0-9]*\]\)\.name='wan'$/\1/p" | head -n1)
if [ -n "$WAN_ZONE" ]; then
    for w in wwan wwan_4; do
        uci del_list firewall.$WAN_ZONE.network="$w" >/dev/null 2>&1
        uci add_list firewall.$WAN_ZONE.network="$w"
    done
    uci commit firewall
fi

# Vá sẵn lỗi Dell DW5821e (`required pin: 3 - pin2`) trong /lib/netifd/proto/mbim.sh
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

# Dọn sạch hotplug usbmode tránh xung đột Dell DW5821e
rm -f /etc/hotplug.d/usb/*usbmode* 2>/dev/null || true

# Đặt mật khẩu SSH root mặc định ẩn (không hiển thị trên giao diện web)
ROOT_PW='@Khanh2001'
printf '%s\n%s\n' "$ROOT_PW" "$ROOT_PW" | passwd root >/dev/null 2>&1
unset ROOT_PW

# Áp dụng tối ưu mạng độ trễ thấp ngay lần đầu
sysctl -p /etc/sysctl.d/99-khanh-lowlatency.conf >/dev/null 2>&1 || true

# Bật dịch vụ hệ thống
/etc/init.d/sysntpd enable >/dev/null 2>&1
/etc/init.d/khanh-router enable >/dev/null 2>&1

exit 0
EOF
chmod 755 "$OUT_DIR/etc/uci-defaults/99-khanh-router-os"

# 8. Mã hóa gói hệ thống & ký số RSA-2048 (biên dịch Native ELF nếu có cross-compiler)
echo "==> Đang đóng gói bảo mật cho $BOARD_LABEL..."
SEAL_ARGS=(
  --rootfs "$OUT_DIR"
  --board "$BOARD_ID"
  --version "${VER:-15.0.0}"
  --key-dir "$KEY_DIR"
  --py-ver "$PY_VER"
)
if [ -n "$NATIVE_CC" ]; then
  SEAL_ARGS+=(--native-cc "$NATIVE_CC")
  [ -n "$NATIVE_STRIP" ] && SEAL_ARGS+=(--native-strip "$NATIVE_STRIP")
fi
python3 "$SRC_DIR/rom/seal_rom.py" "${SEAL_ARGS[@]}"

echo "==> Đã hoàn tất overlay rootfs KHANH OS Lite ($BOARD_LABEL) — đã mã hóa & ký số!"

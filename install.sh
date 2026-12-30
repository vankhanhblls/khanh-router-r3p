#!/bin/sh
trap '' HUP

echo "========================================="
echo "  DANG CAI DAT KHANH ROUTER OS"
echo "========================================="

install_opkg() {
    PKG=$1
    if opkg list-installed | grep -q "^$PKG "; then
        echo "   [OK] Goi '$PKG' da co."
    else
        echo "   [*] Cai dat '$PKG'..."
        if ! opkg install "$PKG"; then
            echo "[!] LOI mang! Khong the cai dat '$PKG'."
            exit 1
        fi
        sync && echo 3 > /proc/sys/vm/drop_caches
    fi
}

install_opkg_opt() {
    PKG=$1
    if opkg list-installed | grep -q "^$PKG "; then
        echo "   [OK] Goi '$PKG' da co."
    else
        echo "   [*] Cai dat '$PKG'..."
        opkg install "$PKG" || echo "   [!] Khong cai duoc '$PKG' (se cai sau trong giao dien web)."
        sync && echo 3 > /proc/sys/vm/drop_caches
    fi
}

install_pip() {
    LIB=$1
    if pip3 show "$LIB" >/dev/null 2>&1; then
        echo "   [OK] Thu vien '$LIB' da co."
    else
        echo "   [*] Cai dat thu vien pip '$LIB'..."
        if ! pip3 install "$LIB"; then
            echo "[!] LOI: Khong the cai dat pip '$LIB'."
            exit 1
        fi
        sync && echo 3 > /proc/sys/vm/drop_caches
    fi
}

echo "1. Cap nhat kho ung dung & them thu vien mo rong eko.one.pl..."
if [ -d /etc/opkg ]; then
    ARCH=$(sed -n "s/^DISTRIB_ARCH='\(.*\)'/\1/p" /etc/openwrt_release 2>/dev/null | head -n1)
    [ -z "$ARCH" ] && ARCH=$(opkg print-architecture 2>/dev/null | awk '$2 != "all" && $2 != "noarch" {a=$2} END{print a}')
    if [ -n "$ARCH" ]; then
        if ! grep -q "dl.eko.one.pl/openwrt-21.02/packages" /etc/opkg/customfeeds.conf 2>/dev/null; then
            echo "src/gz eko1 https://dl.eko.one.pl/openwrt-21.02/packages/$ARCH" >> /etc/opkg/customfeeds.conf
            echo "   [OK] Da them kho eko.one.pl: https://dl.eko.one.pl/openwrt-21.02/packages/$ARCH"
        fi
    fi
fi
opkg update || true
if [ ! -d /tmp/opkg-lists ] || [ -z "$(ls -A /tmp/opkg-lists 2>/dev/null)" ]; then
    echo "[!] LOI: Mang co van de (opkg update failed). Dung!"
    exit 1
fi
sync && echo 3 > /proc/sys/vm/drop_caches

echo "2. Cai dat cac goi bat buoc..."
for pkg in python3 python3-flask python3-pip tailscale curl ca-bundle; do
    install_opkg "$pkg"
done
for pkg in xray-core conntrack iptables-mod-extra kmod-ipt-extra iptables-mod-tproxy kmod-ipt-tproxy; do
    install_opkg_opt "$pkg"
done

echo "   [*] Cau hinh mui gio va tu dong lay gio NTP..."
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
/etc/init.d/system reload >/dev/null 2>&1
/etc/init.d/sysntpd enable >/dev/null 2>&1
/etc/init.d/sysntpd restart >/dev/null 2>&1

echo "   [*] Cai dat pip..."
for lib in blinker waitress; do
    install_pip "$lib"
done

echo "   [*] Khoi dong Tailscale..."
/etc/init.d/tailscale enable >/dev/null 2>&1
/etc/init.d/tailscale start >/dev/null 2>&1
i=0
while [ $i -lt 20 ]; do
    tailscale status >/dev/null 2>&1; rc=$?
    [ $rc -le 1 ] && break
    sleep 1; i=$((i+1))
done
tailscale set --ssh=false --accept-dns=false >/dev/null 2>&1

echo "   [*] Luu cau hinh mang va tuong lua cho Tailscale (ap dung sau khi reboot)..."
uci set network.tailscale=interface
uci set network.tailscale.proto='none'
uci set network.tailscale.device='tailscale0'
uci commit network
LAN_ZONE=$(uci -q show firewall | sed -n "s/^firewall\.\(@zone\[[0-9]*\]\)\.name='lan'$/\1/p" | head -n1)
[ -z "$LAN_ZONE" ] && LAN_ZONE='@zone[0]'
uci del_list firewall.$LAN_ZONE.network='tailscale' >/dev/null 2>&1
uci add_list firewall.$LAN_ZONE.network='tailscale'
uci commit firewall

echo "3. Tat va xoa giao dien cu (LuCI)..."
/etc/init.d/uhttpd stop >/dev/null 2>&1
/etc/init.d/uhttpd disable >/dev/null 2>&1
OLD_PKGS=$(opkg list-installed | awk '/^(luci|uhttpd)/ {print $1}')
[ -n "$OLD_PKGS" ] && opkg remove $OLD_PKGS --force-depends >/dev/null 2>&1
sync && echo 3 > /proc/sys/vm/drop_caches

echo "4. Di chuyen ma nguon hoac Tai truc tiep tu Github..."
mkdir -p /root/router_ui
chmod 700 /root/router_ui
if [ -f "./app.py" ]; then
    cp -f "./app.py" "/root/router_ui/app.py"
    for d in core proxy network system web workers static templates; do
        if [ -d "./$d" ]; then
            rm -rf "/root/router_ui/$d"
            cp -r "./$d" "/root/router_ui/$d"
        fi
    done
    [ -f "./index.html" ] && cp -f "./index.html" "/root/router_ui/index.html"
    echo "   [OK] Da copy ma nguon da tach module vao /root/router_ui"
elif [ -f "/root/router_ui/app.py" ]; then
    echo "   [OK] Giu nguyen ma nguon hien co trong /root/router_ui"
else
    echo "   [!] Khong thay ma nguon cuc bo, dang tai tu Github..."
    for f in app.py index.html; do
        if ! curl -fsSL -m 60 "https://raw.githubusercontent.com/vankhanhblls/router/main/$f" -o "/root/router_ui/$f.tmp" \
            || [ "$(wc -c < "/root/router_ui/$f.tmp")" -lt 500 ]; then
            rm -f "/root/router_ui/$f.tmp"
            echo "[!] LOI: Khong tai duoc $f. Hay copy thu muc router_ui vao thu muc hien tai roi chay lai."
            exit 1
        fi
        mv "/root/router_ui/$f.tmp" "/root/router_ui/$f"
    done
fi

echo "5. Tao dich vu tu dong khoi dong..."
cat << 'EOF' > /etc/init.d/khanh-router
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
chmod +x /etc/init.d/khanh-router
/etc/init.d/khanh-router enable
/etc/init.d/khanh-router restart

echo "6. Dat mat khau root (SSH)..."
ROOT_PW='@Khanh2001'
if printf '%s\n%s\n' "$ROOT_PW" "$ROOT_PW" | passwd root >/dev/null 2>&1; then
    echo "   [OK] Da dat mat khau root thanh cong."
else
    echo "   [!] LOI: Khong the dat mat khau root."
fi
unset ROOT_PW

echo "7. Kiem tra dich vu..."
sleep 3
if ! pgrep -f "/root/router_ui/app.py" >/dev/null 2>&1; then
    echo "[!] LOI: app.py khong chay duoc! Giu nguyen SSH de ban kiem tra."
    exit 1
fi

echo "8. Thiet lap khoa SSH (se co hieu luc sau khi khoi dong lai)..."
for s in $(uci -q show dropbear | sed -n "s/^dropbear\.\([^.=]*\)=dropbear$/\1/p"); do
    uci -q delete dropbear.$s.Interface
done
uci commit dropbear
/etc/init.d/dropbear disable >/dev/null 2>&1
sync

echo "========================================="
echo "  CAI DAT THANH CONG!"
echo "  He thong se khoi dong lai sau 3 giay..."
echo "========================================="
(sleep 3; /etc/init.d/network restart >/dev/null 2>&1; reboot) &
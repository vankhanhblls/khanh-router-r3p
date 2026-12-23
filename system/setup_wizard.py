import json
import os
import re
import shutil
import subprocess
import threading
import time

from core.config import PKG_RE, SETUP_DB, SETUP_LOG
from core.shell import bad, good, run_cmd, run_rc
from network.lte import USB_ALL_PKGS
from network.system_info import (
    has_bridge_iso,
    has_ip6_ext,
    has_ip_full,
    has_ipset,
    has_ipt_ext,
    has_tproxy,
    reset_caps,
)
from proxy.engine import apply_all

SETUP_ITEMS = [
    {"id": "python", "grp": "core", "name": "Python 3 + Flask + Waitress", "pkgs": [], "test": lambda: True,
     "why": "Chạy giao diện web này (đang chạy bình thường)."},
    {"id": "xray", "grp": "core", "name": "Xray core", "pkgs": ["xray-core"], "bins": ["xray"],
     "why": "Động cơ proxy / VPN (VMess, VLESS, Reality...)."},
    {"id": "curl", "grp": "core", "name": "curl + chứng chỉ HTTPS", "pkgs": ["curl", "ca-bundle"],
     "test": lambda: bool(shutil.which('curl')) and os.path.isdir('/etc/ssl/certs'),
     "why": "Test proxy, tải link Sub, đồng bộ giờ."},
    {"id": "iptables", "grp": "core", "name": "iptables + ip6tables", "pkgs": ["iptables-nft", "ip6tables-nft"],
     "bins": ["iptables", "ip6tables"],
     "why": "Nạp luật chuyển hướng traffic qua proxy."},
    {"id": "iptext", "grp": "core", "name": "iptables mở rộng (multiport, mac)",
     "pkgs": ["iptables-mod-extra", "kmod-ipt-extra"], "test": has_ipt_ext,
     "why": "Cổng đi thẳng, chặn WebRTC/STUN, định tuyến & chặn thiết bị theo MAC."},
    {"id": "ipfull", "grp": "core", "name": "ip-full (iproute2)", "pkgs": ["ip-full"], "test": has_ip_full,
     "why": "Cần cho UDP qua proxy (ip rule fwmark) và failover 4G."},
    {"id": "conntrack", "grp": "core", "name": "conntrack", "pkgs": ["conntrack"], "bins": ["conntrack"],
     "why": "Xả kết nối cũ chọn lọc cho đúng thiết bị vừa đổi định tuyến, không ảnh hưởng thiết bị khác."},
    {"id": "ip6ext", "grp": "opt", "name": "ip6tables mở rộng (chặn rò rỉ IPv6)",
     "pkgs": ["ip6tables-extra", "kmod-ip6tables-extra"], "test": has_ip6_ext,
     "why": "Chặn IPv6 theo MAC để không lộ IP thật khi dùng proxy."},
    {"id": "ipset", "grp": "opt", "name": "ipset", "pkgs": ["ipset", "kmod-ipt-ipset"], "test": has_ipset,
     "why": 'Tên miền "đi thẳng" (camera...) đi thẳng hoàn toàn mọi giao thức.'},
    {"id": "tproxy", "grp": "opt", "name": "TPROXY", "pkgs": ["iptables-mod-tproxy", "kmod-nf-tproxy"], "test": has_tproxy,
     "why": 'Chế độ "UDP qua proxy".'},
    {"id": "nftbridge", "grp": "opt", "name": "nftables bridge", "pkgs": ["kmod-nft-bridge"], "test": has_bridge_iso,
     "why": "Cô lập thiết bị trong cùng một bridge (thiết bị cắm dây cùng LAN)."},
    {"id": "traceroute", "grp": "opt", "name": "traceroute", "pkgs": ["traceroute"], "bins": ["traceroute"],
     "why": "Công cụ chẩn đoán Traceroute."},
    {"id": "usb4g", "grp": "usb", "name": "Driver USB 4G (RNDIS, QMI, MBIM, NCM, 3G, iPhone)", "pkgs": USB_ALL_PKGS,
     "test": lambda: all(shutil.which(t) for t in ('usbmode', 'uqmi', 'umbim', 'gcom')),
     "why": "Chỉ cần nếu dùng USB 4G. Có thể cài sau ở trang USB 4G."},
]


def setup_done():
    try:
        with open(SETUP_DB) as f:
            return bool(json.load(f).get('done'))
    except Exception:
        return False


def installed_pkgs():
    if shutil.which('apk'):
        out = run_cmd("apk info 2>/dev/null")
        return {l.strip().split()[0] for l in out.splitlines() if l.strip()}
    out = run_cmd("opkg list-installed 2>/dev/null")
    return {l.split(' - ')[0].strip() for l in out.splitlines() if ' - ' in l}


def setup_scan_items():
    reset_caps()
    inst = installed_pkgs()
    out = []
    for it in SETUP_ITEMS:
        try:
            if it.get('test'):
                ok = bool(it['test']())
            elif it.get('bins'):
                ok = all(shutil.which(b) for b in it['bins'])
            else:
                ok = bool(it['pkgs']) and all(p in inst for p in it['pkgs'])
        except Exception:
            ok = False
        out.append({
            "id": it['id'],
            "grp": it['grp'],
            "name": it['name'],
            "why": it['why'],
            "pkgs": it['pkgs'] if it['id'] != 'usb4g' else ['(nhiều gói, xem log)'],
            "ok": ok,
        })
    return out


def act_setup_scan(d):
    from proxy.smart_egress import discover_alive_proxies, wan_direct_healthy

    items = setup_scan_items()
    direct_ok = wan_direct_healthy(force=True)
    net_ok = direct_ok or bool(discover_alive_proxies(limit=1))
    return {
        "ok": True,
        "items": items,
        "pm": 'apk' if shutil.which('apk') else 'opkg',
        "done": setup_done(),
        "net": net_ok,
        "net_via": "Trực tiếp" if direct_ok else ("Proxy/VPN dự phòng" if net_ok else "Mất mạng"),
        "missing_core": sum(1 for i in items if i['grp'] == 'core' and not i['ok']),
    }


def act_setup_install(d):
    from proxy.smart_egress import open_temp_http_proxy, wan_direct_healthy

    by_id = {it['id']: it for it in SETUP_ITEMS}
    pk = []
    for i in (d.get('ids') or []):
        for p in by_id.get(i, {}).get('pkgs', []):
            if PKG_RE.match(p) and p not in pk:
                pk.append(p)
    if not pk:
        return bad("Chưa chọn gói nào để cài")
    try:
        if os.path.exists(SETUP_LOG) and '__DONE__' not in open(SETUP_LOG).read() and time.time() - os.path.getmtime(SETUP_LOG) < 900:
            return bad("Đang có tiến trình cài đặt chạy, hãy chờ xong")
    except Exception:
        pass
    upd, inst = ('apk update', 'apk add') if shutil.which('apk') else ('opkg update', 'opkg install')
    proxy_env = ''
    cleanup = (lambda: None)
    via_note = 'trực tiếp qua WAN'
    if not wan_direct_healthy():
        px_url, cleanup = open_temp_http_proxy()
        if px_url:
            proxy_env = f'export http_proxy="{px_url}" https_proxy="{px_url}" HTTP_PROXY="{px_url}" HTTPS_PROXY="{px_url}"\n'
            via_note = f'qua Proxy/VPN ({px_url})'

    from network.lte import build_eko_feed_shell
    eko_block = '' if shutil.which('apk') else build_eko_feed_shell()
    inst_line = f'{inst} $p || echo "!! LỖI: không cài được $p"' if shutil.which('apk') else f'{inst} $p || install_eko_ipk "$p" || echo "!! LỖI: không cài được $p"'

    sc = '/tmp/.khanh_setup.sh'
    script_content = f"""#!/bin/sh
{proxy_env}{eko_block}echo "== Đường tải gói: {via_note}"
echo "== Cập nhật danh sách gói"
{upd} || echo "!! LỖI: không cập nhật được danh sách gói"
for p in {' '.join(pk)}; do
  echo "== Cài $p"
  {inst_line}
done
rm -f /tmp/.eko_pkgs_*
echo "__DONE__"
"""
    with open(sc, 'w') as file_out:
        file_out.write(script_content)
    open(SETUP_LOG, 'w').close()

    def _run_and_cleanup():
        try:
            subprocess.call(f"sh {sc} > {SETUP_LOG} 2>&1", shell=True)
        finally:
            cleanup()

    threading.Thread(target=_run_and_cleanup, daemon=True).start()
    return good(f"Đang cài {len(pk)} gói ({via_note})…")


def act_setup_log(d):
    t = run_cmd(f"tail -n 120 {SETUP_LOG}") or "(chưa có log)"
    return {"ok": True, "out": t, "done": '__DONE__' in t, "fails": re.findall(r'!! LỖI: (.+)', t)}


def act_setup_finish(d):
    with open(SETUP_DB, 'w') as f:
        json.dump({"done": True, "ts": int(time.time())}, f)
    reset_caps()
    threading.Thread(target=lambda: apply_all(True), daemon=True).start()
    return good("Đã hoàn tất cài đặt ban đầu")

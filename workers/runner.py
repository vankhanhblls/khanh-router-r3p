"""Các luồng chạy nền (background workers) của Khanh Router OS."""

import json
import os
import socket
import threading
import time

from core.config import APPLY_LOCK, VERSION
from core.license import LIC_WINDOW, lic_refresh, license_url
from core.shell import log, run_cmd
from core.store import load_auth, load_proxy_data, save_proxy_data
from network.lte import lte_dash_refresh, lte_failover_tick, patch_openwrt_mbim_pin2
from network.system_info import PING, all_seen_devices, wan_devs
from network.tailscale import tailscale_worker
from network.usage import quota_compute, usage_tick
from network.wifi import vsched_tick
from proxy.dns_proxy import dns_worker
from proxy.engine import apply_all, used_ids
from proxy.firewall import (
    ISO_SIG,
    QUOTA_ACTIVE,
    SCHED_ACTIVE,
    acct_cycle,
    guard_off,
    iso_targets,
    sched_compute,
    sync_extra,
)
from proxy.parser import merge_sub, parse_sub, tcp_all
from proxy.rotation import ROT, do_rotate, ev, new_dev_scan
from system.updater import UPD, upd_check_job, upd_install_job


def sub_worker():
    while True:
        time.sleep(3600)
        pd = load_proxy_data()
        changed, now = False, int(time.time())
        for s in pd.get('subs', []):
            if s.get('auto') and now - s.get('last_up', 0) > 86400:
                try:
                    items = parse_sub(s['url'])
                    if items:
                        merge_sub(pd, s['url'], items)
                        s['last_up'] = now
                        changed = True
                except Exception:
                    pass
        if changed:
            save_proxy_data(pd)
            apply_all(include_extra=False)


def health_worker():
    fails = 0
    while True:
        time.sleep(max(1, load_proxy_data()['settings']['health_min']) * 60)
        try:
            d = load_proxy_data()
            s = d['settings']
            use = used_ids(d) | set(s['failover'])
            if not use:
                continue
            d = tcp_all(use)
            s = d['settings']
            if s.get('rotate_dead_on') or not (s['global_on'] and s['failover']):
                fails = 0
                continue
            gp = next((p for p in d['proxies'] if p['id'] == s['global_proxy']), None)
            fails = fails + 1 if (gp is None or gp.get('tcp', -1) < 0) else 0
            if fails >= 2:
                alive = sorted(
                    (p for p in d['proxies'] if p['id'] in s['failover'] and p.get('tcp', -1) >= 0),
                    key=lambda p: p['tcp'],
                )
                if alive:
                    s['global_proxy'] = alive[0]['id']
                    save_proxy_data(d)
                    apply_all(guard_global=True, include_extra=False)
                    fails = 0
        except Exception:
            pass


def guard_worker():
    """Tự chữa: firewall reload / đổi WAN làm mất luật -> nạp lại; dọn KH_GUARD bị kẹt."""
    last = ''
    while True:
        time.sleep(15)
        try:
            nat_pre = run_cmd("iptables -w -t nat -S PREROUTING")
            ok = ('PROXY_REDIRECT' in nat_pre) or ('PROXY_REDIRECT_N' in nat_pre)
            if ok and os.path.exists('/sys/class/net/tailscale0') and 'KH_TS' not in run_cmd("iptables -w -S INPUT"):
                ok = False
            if not APPLY_LOCK.locked() and 'KH_GUARD' in run_cmd("iptables -w -S FORWARD"):
                guard_off()
            wd = ','.join(wan_devs())
            if last and wd != last:
                ev(f"Đường ra Internet thay đổi: {last or '—'} → {wd or 'mất kết nối'}")
            if not ok or (last and wd != last):
                apply_all(force=False)
            last = wd
        except Exception:
            pass


def _route_ip_map(d):
    cur = {c['mac']: c['ip'] for c in all_seen_devices()}
    return {m.upper(): cur.get(m.upper(), '') for m in d.get('rules', {})}


def policy_worker():
    """Mỗi 30 giây: DHCP/ARP đổi IP thiết bị -> chỉ cập nhật đúng thiết bị đó (không đụng thiết bị khác)."""
    last_map = None
    while True:
        time.sleep(30)
        try:
            d = load_proxy_data()
            cur_map = _route_ip_map(d)
            if last_map is not None and cur_map != last_map:
                changed_macs = {m for m in set(cur_map) | set(last_map) if cur_map.get(m) != last_map.get(m)}
                changed_ips = {ip for m in changed_macs for ip in (cur_map.get(m), last_map.get(m)) if ip}
                last_map = cur_map
                if changed_macs:
                    apply_all(changed_macs=changed_macs, changed_ips=changed_ips, include_extra=False)
                continue
            last_map = cur_map
            macs, ips = iso_targets(d)
            if sched_compute(d) != SCHED_ACTIVE or quota_compute(d) != QUOTA_ACTIVE or json.dumps([sorted(macs), sorted(ips)]) != ISO_SIG:
                sync_extra()
            vsched_tick()
        except Exception:
            pass


def acct_worker():
    while True:
        try:
            acct_cycle()
        except Exception:
            pass
        try:
            usage_tick()
        except Exception:
            pass
        time.sleep(5)


def ping_worker():
    """Giám sát kết nối WAN trực tiếp; khi router vừa cắm điện lại sẽ tự đồng bộ giờ chính xác
    (tránh lỗi TLS/Reality/Bản quyền do OpenWrt không có pin CMOS), và khi WAN mất mạng sẽ tự dò Proxy/VPN sống."""
    from proxy.smart_egress import (
        EGRESS_STATE,
        probe_best_egress_proxy,
        smart_sync_time,
        wan_direct_healthy,
    )

    last_egress_probe = 0.0
    last_time_try = 0.0
    boot_time_synced = False
    while True:
        try:
            direct_ok = wan_direct_healthy(force=True)
            PING['ms'] = EGRESS_STATE['wan_ms'] if direct_ok else -1
            now = time.time()
            PING['t'] = now

            # Nếu mất mạng chính: chủ động dò tìm Proxy/VPN sống để mọi dịch vụ đi ngay không phải đợi
            if not direct_ok:
                gap = 60 if not EGRESS_STATE.get('proxy_id') else 300
                if now - last_egress_probe >= gap:
                    last_egress_probe = now
                    probe_best_egress_proxy(max_test=6)

            # Luôn đồng bộ giờ ít nhất 1 lần sau khi cắm điện lại (kể cả năm >= 2024 vì sysfixtime vẫn có thể lệch nhiều ngày,
            # làm hỏng TLS/VLESS Reality và khiến bản quyền báo lệch giờ!)
            need_sync = (not boot_time_synced) or (time.gmtime(now).tm_year < 2024)
            if need_sync and (direct_ok or EGRESS_STATE.get('proxy_id')) and (now - last_time_try >= 30):
                last_time_try = now
                before = time.time()
                ok_sync, _ = smart_sync_time(force=True)
                if ok_sync:
                    boot_time_synced = True
                    # Nếu đồng hồ vừa nhảy > 30 giây -> nạp lại proxy TLS/Reality & xác minh lại bản quyền ngay!
                    if abs(time.time() - before) > 30:
                        threading.Thread(target=lambda: apply_all(force=False, include_extra=False), daemon=True).start()
                        threading.Thread(target=lambda: lic_refresh(force=True), daemon=True).start()
        except Exception:
            PING['ms'] = -1
        time.sleep(10)


def license_worker():
    while True:
        time.sleep(600)
        try:
            a = load_auth()
            if a.get('hash') and license_url() and time.time() - float(a.get('lic_checked', 0) or 0) > LIC_WINDOW - 900:
                lic_refresh(force=True)
        except Exception:
            pass


def new_dev_worker():
    time.sleep(20)
    while True:
        try:
            new_dev_scan()
        except Exception as e:
            log('new_dev_scan lỗi:', repr(e))
        time.sleep(5)


def rotate_worker():
    while True:
        time.sleep(20)
        try:
            d = load_proxy_data()
            s = d['settings']
            now = time.time()
            if s.get('rotate_time_on'):
                try:
                    gap = max(1, int(s.get('rotate_min', 30))) * 60
                except Exception:
                    gap = 1800
                if now - ROT['last'] >= gap:
                    do_rotate("theo thời gian (toàn mạng)")
            d = load_proxy_data()
            s = d['settings']
            due = set()
            for mac, r in d['rules'].items():
                if r.get('use_proxy') and r.get('rot_time'):
                    try:
                        g = max(1, int(r.get('rot_min', 30))) * 60
                    except Exception:
                        g = 1800
                    if now - ROT['dev'].setdefault(mac, now) >= g:
                        due.add(mac)
            if due:
                do_rotate("theo thời gian (thiết bị)", macs=due, glob=False)
                for m in due:
                    ROT['dev'][m] = time.time()
                d = load_proxy_data()
                s = d['settings']
            dev_dead = {m for m, r in d['rules'].items() if r.get('use_proxy') and r.get('rot_dead')}
            if (s.get('rotate_dead_on') or dev_dead) and now - ROT['dchk'] >= 60:
                ROT['dchk'] = now
                use = used_ids(d)
                for i in list(ROT['fails']):
                    if i not in use:
                        ROT['fails'].pop(i, None)
                if not use:
                    continue
                d = tcp_all(use)
                px = {p['id']: p for p in d['proxies']}
                for i in use:
                    ROT['fails'][i] = (ROT['fails'].get(i, 0) + 1) if px.get(i, {}).get('tcp', 0) == -1 else 0
                dead = {i for i, n in ROT['fails'].items() if n >= 2}
                glob = bool(s.get('rotate_dead_on'))
                macs = {m for m in dev_dead if d['rules'].get(m, {}).get('proxy_id') in dead}
                if dead and (glob or macs):
                    n, msg = do_rotate("proxy đang dùng bị chết", dead, macs=macs, glob=glob)
                    if n:
                        for i in dead:
                            ROT['fails'].pop(i, None)
                    elif ROT['lastmsg'] != msg:
                        ROT['lastmsg'] = msg
                        ev(f"Proxy đang dùng bị chết nhưng không thay được: {msg}")
        except Exception as e:
            log('rotate_worker lỗi:', repr(e))


def upd_worker():
    time.sleep(180)
    while True:
        try:
            s = load_proxy_data()['settings']
            gap = 86400 if UPD['checked'] else 21600
            if s.get('upd_check', True) and not UPD['restarting'] and time.time() - UPD['tried'] >= gap:
                upd_check_job()
                lv = UPD['latest']
                if UPD['available'] and lv:
                    if s.get('upd_auto') and UPD['auto_tried'] != lv:
                        UPD['auto_tried'] = lv
                        upd_install_job()
                    elif UPD['notified'] != lv:
                        UPD['notified'] = lv
                        ev(f"Có phiên bản Khanh Router mới {lv} (đang dùng {VERSION}). Vào Hệ thống → Cập nhật phần mềm để cài.")
        except Exception as e:
            log('upd_worker lỗi:', repr(e))
        time.sleep(1800)


def lte_failover_worker():
    while True:
        time.sleep(20)
        try:
            lte_failover_tick()
        except Exception:
            pass


def lte_monitor_worker():
    """Cập nhật định kỳ mức sóng 4G & số SMS chưa đọc cho Trang chủ / Topbar ở nền (không gây trễ API)."""
    time.sleep(8)
    try:
        patched, pmsg = patch_openwrt_mbim_pin2()
        if patched:
            log(pmsg)
            run_cmd("(/etc/init.d/network reload; sleep 2; ifup wwan) >/dev/null 2>&1 &")
    except Exception:
        pass
    tick = 0
    while True:
        try:
            # Kiểm tra sóng mỗi 25s, kiểm tra hộp thư SMS mỗi 75s (3 chu kỳ)
            lte_dash_refresh(include_sms=(tick % 3 == 0))
            tick += 1
        except Exception:
            pass
        time.sleep(25)


def pppoe_server_worker():
    """Tự động khởi chạy & đồng bộ Proxy/VPN Server + bảng định tuyến Multi-PPPoE khi IP PPPoE thay đổi."""
    from proxy.server_mgr import apply_proxy_server

    time.sleep(6)
    while True:
        try:
            pd = load_proxy_data()
            srv = pd.get('proxy_server') or {}
            pp = pd.get('pppoe_multi') or {}
            if srv.get('enabled') or (pp.get('enabled') and pp.get('mode') == 'multi'):
                apply_proxy_server(force=False)
        except Exception as e:
            log('pppoe_server_worker lỗi:', repr(e))
        time.sleep(20)


def bg_apply():
    for i in range(3):
        try:
            apply_all(force=True)
            log("Đã nạp luật proxy/firewall")
            return
        except Exception as e:
            log(f"apply_all lỗi (lần {i + 1}): {e!r}")
            time.sleep(10)


def start_all_workers():
    for fn in (
        license_worker,
        sub_worker,
        dns_worker,
        health_worker,
        guard_worker,
        lte_failover_worker,
        policy_worker,
        acct_worker,
        ping_worker,
        new_dev_worker,
        rotate_worker,
        upd_worker,
        tailscale_worker,
        lte_monitor_worker,
        pppoe_server_worker,
        bg_apply,
    ):
        threading.Thread(target=fn, daemon=True).start()

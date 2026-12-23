import hmac
import os
import re
import socket
import sys
import time

from flask import session

from core.config import DIR, DT_RE, HOST_RE, TZ_RE, ZONES
from core.license import LIC_ROUTE, gsheet_call
from core.shell import apply_tz, bad, good, later, run, run_cmd, uci
from core.store import hash_password, load_auth, save_auth
from network.tailscale import TS_STATE, ts_direct_ok
from proxy.parser import smart_proxy_candidates, tcp_ping
from system.updater import UPD


def act_time(d):
    return bad("Tính năng này đã được thay thế. Vui lòng cập nhật giao diện.")


def act_time_web(d):
    ts = str(d.get('ts', ''))
    tz = str(d.get('tz', 'UTC-7')).strip()
    if not TZ_RE.match(tz):
        return bad("Múi giờ không hợp lệ")
    uci('set', f'system.@system[0].timezone={tz}')
    zn = ZONES.get(tz)
    uci('set', f'system.@system[0].zonename={zn}') if zn else uci('delete', 'system.@system[0].zonename')
    uci('commit', 'system')
    for fp in ('/etc/TZ', '/tmp/TZ'):
        try:
            with open(fp, 'w') as fh:
                fh.write(tz + '\n')
        except Exception:
            pass
    apply_tz(tz)

    if ts:
        if not ts.isdigit():
            return bad("Dữ liệu giờ không hợp lệ")
        run(['date', '-u', '-s', time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(int(ts)))])
        later("/etc/init.d/cron restart", 1)
        return good("Đã đồng bộ giờ thành công")
    manual_time = str(d.get('manual_time', '')).strip()
    if manual_time:
        if not DT_RE.match(manual_time):
            return bad("Giờ thủ công không hợp lệ (YYYY-MM-DD HH:MM)")
        run(['date', '-s', manual_time.replace('T', ' ')])
        later("/etc/init.d/cron restart", 1)
        return good("Đã cập nhật giờ thủ công")
    return bad("Thiếu dữ liệu thời gian")


def act_tool(d):
    h, t = d.get('host', '').strip(), d.get('tool')
    if not HOST_RE.match(h) or h.startswith('-'):
        return bad("Host không hợp lệ")
    cmd = {
        'ping': ['ping', '-c', '4', '-W', '2', h],
        'trace': ['traceroute', '-m', '15', '-w', '2', h],
        'dns': ['nslookup', h],
    }.get(t)
    return {"ok": True, "out": run(cmd, 40) or "(không có kết quả)"} if cmd else bad("Công cụ không hợp lệ")


def cron_hour():
    m = re.search(r'^0 (\d+) .*# khanh-reboot', run_cmd("cat /etc/crontabs/root 2>/dev/null"), re.M)
    return m.group(1) if m else ''


def act_cron(d):
    h, f = str(d.get('hour', '')).strip(), '/etc/crontabs/root'
    try:
        lines = [l for l in open(f).read().splitlines() if '# khanh-reboot' not in l]
    except Exception:
        lines = []
    if h != '' and not (h.isdigit() and 0 <= int(h) <= 23):
        return bad("Giờ không hợp lệ (0-23)")
    if h != '':
        lines.append(f'0 {int(h)} * * * sleep 5; reboot # khanh-reboot')
    os.makedirs('/etc/crontabs', exist_ok=True)
    with open(f, 'w') as fh:
        fh.write('\n'.join(lines) + '\n')
    run(['/etc/init.d/cron', 'enable'])
    run(['/etc/init.d/cron', 'restart'])
    return good(f"Router sẽ tự khởi động lại lúc {int(h)}:00 mỗi ngày" if h != '' else "Đã tắt lịch reboot")


def act_service(d):
    on, f = bool(d.get('on')), '/etc/init.d/khanh-router'
    with open(f, 'w') as fh:
        fh.write(f"""#!/bin/sh /etc/rc.common
START=99
USE_PROCD=1
start_service() {{
    procd_open_instance
    procd_set_param command {sys.executable or '/usr/bin/python3'} {os.path.join(DIR, 'app.py')}
    procd_set_param respawn 3600 5 0
    procd_set_param stdout 1
    procd_set_param stderr 1
    procd_close_instance
}}
""")
    os.chmod(f, 0o755)
    run([f, 'enable' if on else 'disable'])
    return good("Đã bật tự khởi động cùng router" if on else "Đã tắt tự khởi động")


def act_password(d):
    a = load_auth()
    if not hmac.compare_digest(hash_password(d.get('old', ''), a['salt']), a['hash']):
        return bad("Mật khẩu hiện tại sai")
    if len(d.get('new', '')) < 6:
        return bad("Mật khẩu mới tối thiểu 6 ký tự")
    sv = int(a.get('sv', 0) or 0) + 1
    a.update(hash=hash_password(d['new'], a['salt']), default=False, pw_synced=False, sv=sv)
    save_auth(a)
    session['sv'] = sv
    synced = False
    try:
        r = gsheet_call('change_password', a.get('user', ''), a.get('phone', ''), password=d['new'])
        synced = bool(r and r.get('status') == 'ok' and not r.get('offline'))
    except Exception:
        pass
    if synced:
        a['pw_synced'] = True
        save_auth(a)
        return good("Đã đổi mật khẩu đăng nhập")
    return good("Đã đổi mật khẩu đăng nhập đã cập nhật lại hệ thống")


def act_net_diag(d):
    from core.store import load_proxy_data
    from proxy.smart_egress import EGRESS_STATE, discover_alive_proxies, wan_direct_healthy

    res = {}
    direct_ok = wan_direct_healthy(force=True)
    res['wan_direct'] = f"OK ({EGRESS_STATE['wan_ms']}ms)" if direct_ok else "Mất mạng (tự động chuyển sang Proxy/VPN)"
    try:
        socket.gethostbyname('github.com')
        res['dns'] = "OK"
    except Exception:
        res['dns'] = "Lỗi DNS trực tiếp" + (" (dùng DNS qua Proxy/VPN)" if not direct_ok else "")
    res['ts_direct'] = "OK" if ts_direct_ok() else "Không kết nối được"

    total = len(load_proxy_data()['proxies'])
    alive_px = discover_alive_proxies(limit=20, include_dead=True)
    top_names = [px.get('name', px['id']) for px in alive_px[:5]]
    res['proxy_fallback'] = f"{len(alive_px)}/{total} phản hồi" + (": " + ", ".join(top_names) if top_names else "")
    res['egress_via'] = EGRESS_STATE.get('via') or 'Trực tiếp'
    res['ts_via'] = TS_STATE.get('via_name', 'Trực tiếp')
    res['lic_via'] = LIC_ROUTE.get('name', 'Trực tiếp')
    res['upd_via'] = UPD.get('via') or 'Chưa kiểm tra'
    res['time_via'] = EGRESS_STATE.get('time_via') or 'NTP / Hệ thống'
    return {"ok": True, "diag": res}


def act_egress_probe(d):
    """Dò song song toàn bộ kho Proxy/VPN, kiểm tra HTTP thực tế đầu-cuối để chọn đường dự phòng tốt nhất."""
    from proxy.smart_egress import (
        EGRESS_STATE,
        probe_best_egress_proxy,
        smart_sync_time,
        wan_direct_healthy,
    )

    direct_ok = wan_direct_healthy(force=True)
    winner, alive, tested = probe_best_egress_proxy(max_test=10)

    # Nếu giờ hệ thống bị lệch, tự đồng bộ luôn qua đường sống vừa tìm được
    smart_sync_time(force=False)

    # Nếu WAN trực tiếp mất mạng và Tailscale đang ở direct -> tự chuyển Tailscale qua Proxy/VPN sống
    ts_switched = False
    if not direct_ok and winner and TS_STATE.get('via') == 'direct':
        try:
            from network.tailscale import ts_bin, ts_switch
            if ts_bin():
                ts_switched = ts_switch('proxy', 'tự dò thấy Proxy/VPN sống khi mất mạng chính')
        except Exception:
            pass

    if winner:
        msg = f"Tìm thấy {len(alive)} server phản hồi — đang dùng dự phòng: {winner.get('name', winner['id'])}"
        if ts_switched:
            msg += " (đã tự chuyển Tailscale qua Proxy/VPN)"
        return {
            "ok": True,
            "msg": msg,
            "direct_ok": direct_ok,
            "alive": len(alive),
            "winner": winner.get('name', winner['id']),
            "via": EGRESS_STATE.get('via', ''),
            "tested": tested,
        }
    if direct_ok:
        return {
            "ok": True,
            "msg": "WAN chính đang hoạt động bình thường (chưa có Proxy/VPN nào ra được Internet)",
            "direct_ok": True,
            "alive": len(alive),
            "winner": "",
            "via": "Trực tiếp",
            "tested": tested,
        }
    return bad(f"WAN chính mất mạng và không có Proxy/VPN nào ra được Internet ({len(alive)} server phản hồi TCP)")

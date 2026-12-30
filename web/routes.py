"""HTTP API tối giản & bảo mật cho KHANH OS (Lite 4G & VPN Edition)."""

import mimetypes
import os
import time

from flask import Response, jsonify, request, send_file, session

from core.auth import ensure_csrf, need_auth, verify_login
from core.config import DEFAULT_LAN_IP, DEFAULT_WIFI_PASS, DEFAULT_WIFI_SSID, DIR, VERSION
from core.integrity import get_sealed_asset
from core.shell import bad, log, uci
from core.store import load_auth, load_proxy_data, save_proxy_data
from core.time_sync import TIME_STATE, enforce_gmt7, format_gmt7, sync_from_browser
from core.updater import apply_manual_uploaded_bin, get_ota_public_state
from network.lte import get_lte_dash_cache
from network.system_info import (
    PING,
    active_wan,
    all_seen_devices,
    detect_actual_wan_source,
    get_board_model,
    get_conns,
    get_cpu_data,
    get_mem,
    get_temp,
    get_uptime,
    has_tproxy,
    lan_info,
    read_netdev,
    wan_info,
)
from network.wifi import wifi_client_count, wifi_summary
from proxy.engine import vpn_uptime_sec
from proxy.xray_mgr import any_xray_running, get_running_proxy_ids
from web.actions import ACTIONS

_prev_cpu = {"idle": 0.0, "total": 0.0}
_prev_net = {"t": 0.0, "rx": 0, "tx": 0}
_rt_cache = {"t": 0.0, "aw": None, "clients": 0}
_BOARD_MODEL = None


def _board_model():
    global _BOARD_MODEL
    if _BOARD_MODEL is None:
        _BOARD_MODEL = get_board_model()
    return _BOARD_MODEL


def _active_vpn_summary(pd=None):
    if pd is None:
        pd = load_proxy_data()
    st = pd.get('settings') or {}
    pxs = pd.get('proxies') or []
    gid = st.get('global_proxy') or ''
    p = next((x for x in pxs if x['id'] == gid), None)
    if not p and pxs:
        p = next((x for x in pxs if x.get('status') == 'Live'), pxs[0])
    if not p:
        return None
    return {
        "id": p.get('id', ''),
        "name": p.get('name', ''),
        "type": p.get('type', ''),
        "ip": p.get('ip', ''),
        "port": p.get('port', ''),
        "status": p.get('status', ''),
        "ping": p.get('ping', ''),
        "tcp": p.get('tcp'),
        "icmp": p.get('icmp'),
        "ip_out": p.get('ip_out', ''),
        "country": p.get('country', ''),
        "dns_match": bool(p.get('dns_match')),
    }


def register_routes(app):
    @app.errorhandler(Exception)
    def _on_error(e):
        from werkzeug.exceptions import HTTPException
        if isinstance(e, HTTPException):
            if request.path.startswith('/api/'):
                return jsonify(ok=False, error=e.description or e.name), e.code
            return e
        log(f"LỖI {request.method} {request.path}: {e!r}")
        return jsonify(ok=False, error="Lỗi hệ thống nội bộ, vui lòng thử lại"), 500

    @app.after_request
    def _headers(r):
        if request.path.startswith('/api/'):
            r.headers['Cache-Control'] = 'no-store'
        r.headers['X-Content-Type-Options'] = 'nosniff'
        r.headers['X-Frame-Options'] = 'DENY'
        r.headers['Referrer-Policy'] = 'no-referrer'
        return r

    @app.route('/favicon.ico')
    def favicon():
        return '', 204

    @app.route('/')
    def index():
        raw = get_sealed_asset('templates/index.html')
        if raw is not None:
            return Response(raw, mimetype='text/html; charset=utf-8')
        p = os.path.join(DIR, 'templates', 'index.html')
        if os.path.exists(p):
            return send_file(p)
        return 'Thiếu templates/index.html', 404

    @app.route('/static/<path:filename>')
    def sealed_static(filename):
        safe = filename.replace('\\', '/').lstrip('/')
        if '..' in safe.split('/'):
            return '', 404
        raw = get_sealed_asset('static/' + safe)
        if raw is not None:
            mt, _ = mimetypes.guess_type(safe)
            return Response(raw, mimetype=mt or 'application/octet-stream')
        p = os.path.join(DIR, 'static', safe)
        if os.path.isfile(p):
            return send_file(p)
        return '', 404

    @app.route('/api/me')
    def me():
        a = load_auth()
        ts_hint = request.args.get('ts', '')
        if ts_hint.isdigit():
            sync_from_browser(int(ts_hint), force=False)
        return jsonify(
            ok=bool(session.get('ok')),
            user=a.get('user', 'admin'),
            is_default_pw=bool(a.get('is_default_pw')),
            first_run_done=bool(a.get('first_run_done')),
            ver=VERSION,
            time=format_gmt7(),
            csrf=ensure_csrf(),
        )

    @app.route('/api/login', methods=['POST'])
    def login():
        d = request.get_json(silent=True) or {}
        if d.get('ts'):
            sync_from_browser(d['ts'], force=False)
        ok, err = verify_login(d.get('user', ''), d.get('password', ''), request.remote_addr or '')
        if not ok:
            return jsonify(ok=False, error=err), 401
        session.clear()
        session.permanent = True
        session['ok'] = True
        tok = ensure_csrf()
        a = load_auth()
        return jsonify(
            ok=True,
            csrf=tok,
            first_run_done=bool(a.get('first_run_done')),
            is_default_pw=bool(a.get('is_default_pw')),
        )

    @app.route('/api/logout', methods=['POST'])
    def logout():
        session.clear()
        return jsonify(ok=True)

    @app.route('/api/state')
    @need_auth
    def state():
        enforce_gmt7()
        a = load_auth()
        pd = load_proxy_data()
        aw = active_wan(True)
        w = wan_info('wan')
        lan = lan_info()
        wifi = wifi_summary()
        clients = all_seen_devices()
        running_ids = sorted(get_running_proxy_ids())
        wan_proto = uci('get', 'network.wan.proto') or 'dhcp'
        wan_user = uci('get', 'network.wan.username') or ''
        w_ip = (w.get('ipv4-address') or [{}])[0].get('address', '')
        actual = detect_actual_wan_source(aw, wan_proto=wan_proto)
        rx_tot, tx_tot = read_netdev(aw['dev'] or 'eth0')
        ram_p, ram_t = get_mem()
        return jsonify(
            ver=VERSION,
            user=a.get('user', 'admin'),
            is_default_pw=bool(a.get('is_default_pw')),
            first_run_done=bool(a.get('first_run_done')),
            time={"now": format_gmt7(), "synced": bool(TIME_STATE['synced']), "source": TIME_STATE['source'], "tz": TIME_STATE['tz']},
            sys={
                "model": _board_model(),
                "uptime": get_uptime(),
                "temp": get_temp(),
                "ram": ram_p,
                "ram_t": ram_t,
                "rx_total": rx_tot,
                "tx_total": tx_tot,
            },
            ota=get_ota_public_state(),
            wan={
                "active_name": aw['name'],
                "mode": pd.get('settings', {}).get('internet_mode', 'auto'),
                "actual_kind": actual['kind'],
                "actual_label": actual['label'],
                "up": aw['up'],
                "ip": aw['ip'],
                "gw": aw['gw'],
                "dev": aw['dev'],
                "dns": aw['st'].get('dns-server') or [],
                "proto": wan_proto,
                "user": wan_user,
                "cable_up": bool(w.get('up')),
                "cable_ip": w_ip,
                "ping": PING['ms'],
            },
            lan=lan,
            wifi=wifi,
            wifi_clients=wifi_client_count(),
            clients=clients,
            lte_dash=get_lte_dash_cache(),
            vpn_running=any_xray_running(),
            vpn_uptime=vpn_uptime_sec(),
            vpn_server=_active_vpn_summary(pd),
            tproxy_supported=has_tproxy(),
            running_proxies=running_ids,
            data=pd,
            csrf=ensure_csrf(),
        )

    @app.route('/api/realtime')
    @need_auth
    def realtime():
        idle, total = get_cpu_data()
        cpu = (
            100 * ((total - _prev_cpu['total']) - (idle - _prev_cpu['idle'])) / (total - _prev_cpu['total'])
            if total > _prev_cpu['total'] else 0.0
        )
        _prev_cpu.update(idle=idle, total=total)
        ram_p, ram_t = get_mem()
        now = time.time()
        # Cache active_wan & danh sách thiết bị 12s để /api/realtime chỉ đọc /proc (0 fork tiến trình, cực nhẹ cho CPU MIPS!)
        if _rt_cache['aw'] is None or (now - _rt_cache['t'] >= 12):
            _rt_cache['aw'] = active_wan(False)
            _rt_cache['clients'] = len(all_seen_devices())
            _rt_cache['t'] = now
        aw = _rt_cache['aw']
        rx_tot, tx_tot = read_netdev(aw['dev'] or 'eth0')
        dt = max(0.5, now - _prev_net['t']) if _prev_net['t'] else 0
        rx_s = max(0, (rx_tot - _prev_net['rx']) / dt) if dt else 0
        tx_s = max(0, (tx_tot - _prev_net['tx']) / dt) if dt else 0
        _prev_net.update(t=now, rx=rx_tot, tx=tx_tot)
        pd = load_proxy_data()
        actual = detect_actual_wan_source(aw)
        return jsonify(
            cpu=round(cpu, 1),
            ram=ram_p,
            ram_t=ram_t,
            rx=int(rx_s),
            tx=int(tx_s),
            rx_total=rx_tot,
            tx_total=tx_tot,
            uptime=get_uptime(),
            temp=get_temp(),
            conns=get_conns(),
            clients=_rt_cache['clients'],
            ping=PING['ms'],
            wan_up=aw['up'],
            wan_name=aw['name'],
            wan_dev=aw['dev'],
            wan_mode=pd.get('settings', {}).get('internet_mode', 'auto'),
            wan_actual_kind=actual['kind'],
            wan_actual_label=actual['label'],
            wan_ip=aw['ip'],
            vpn_running=any_xray_running(),
            vpn_uptime=vpn_uptime_sec(),
            vpn_server=_active_vpn_summary(pd),
            model=_board_model(),
            ota=get_ota_public_state(),
            time=format_gmt7(),
            time_source=TIME_STATE['source'],
            lte_dash=get_lte_dash_cache(),
        )

    @app.route('/api/ping_vpn', methods=['GET', 'POST'])
    @need_auth
    def ping_vpn_main():
        """Test ping nhanh máy chủ VPN/Proxy đang dùng ngay từ giao diện chính (TCP + ICMP + Tunnel E2E)."""
        from proxy.smart_egress import check_proxy_multi_endpoint

        d = request.get_json(silent=True) or {}
        pid = str(d.get('id') or request.args.get('id') or '').strip()
        data = load_proxy_data()
        pxs = data.get('proxies') or []
        st = data.get('settings') or {}

        p = next((x for x in pxs if x['id'] == pid), None) if pid else None
        if not p and st.get('global_proxy'):
            p = next((x for x in pxs if x['id'] == st['global_proxy']), None)
        if not p and pxs:
            p = next((x for x in pxs if x.get('status') == 'Live'), pxs[0])
        if not p:
            return jsonify(ok=False, error="Chưa có máy chủ VPN nào — hãy vào mục VPN để thêm máy chủ")

        chk = check_proxy_multi_endpoint(p)
        data = load_proxy_data()
        p2 = next((x for x in data.get('proxies', []) if x['id'] == p['id']), None)
        if chk.get('ok'):
            upd = dict(
                status='Live',
                country=chk['country'],
                ping=chk['ping'],
                tcp=chk.get('tcp', -1),
                icmp=chk.get('icmp', -1),
                ip_out=chk['ip_out'],
                dns_ip=chk['dns_ip'],
                dns_geo=chk['dns_geo'],
                dns_match=chk['dns_match'],
                via_relay='',
            )
            if p2:
                p2.update(**upd)
                save_proxy_data(data)
            return jsonify(
                ok=True,
                id=p['id'],
                name=p.get('name', ''),
                type=p.get('type', ''),
                host=p.get('ip', ''),
                port=p.get('port', ''),
                **upd,
            )

        err_msg = chk.get('error') or 'Máy chủ VPN/Proxy không phản hồi'
        if p2:
            p2.update(
                status='Die',
                country='N/A',
                ping='Timeout',
                tcp=chk.get('tcp', -1),
                icmp=chk.get('icmp', -1),
                dns_ip='',
                dns_geo='',
                dns_match=False,
                via_relay='',
            )
            save_proxy_data(data)
        return jsonify(
            ok=False,
            id=p['id'],
            name=p.get('name', ''),
            type=p.get('type', ''),
            host=p.get('ip', ''),
            port=p.get('port', ''),
            status='Die',
            tcp=chk.get('tcp', -1),
            icmp=chk.get('icmp', -1),
            error=err_msg,
        )

    @app.route('/api/check_vpn/<pid>')
    @need_auth
    def check_vpn(pid):
        from proxy.smart_egress import check_proxy_multi_endpoint

        data = load_proxy_data()
        p = next((x for x in data['proxies'] if x['id'] == pid), None)
        if not p:
            return jsonify(status='error', error='Không tìm thấy máy chủ')
        chk = check_proxy_multi_endpoint(p)

        data = load_proxy_data()
        p = next((x for x in data['proxies'] if x['id'] == pid), None)
        if not p:
            return jsonify(status='error', error='Không tìm thấy máy chủ')
        if chk.get('ok'):
            via_r = chk.get('via_relay', '')
            upd = dict(
                status='Live',
                country=chk['country'],
                ping=chk['ping'],
                tcp=chk.get('tcp', -1),
                icmp=chk.get('icmp', -1),
                ip_out=chk['ip_out'],
                dns_ip=chk['dns_ip'],
                dns_geo=chk['dns_geo'],
                dns_match=chk['dns_match'],
                via_relay=via_r,
            )
            if upd['tcp'] is None or upd['tcp'] < 0:
                try:
                    upd['tcp'] = int(str(chk['ping']).replace('ms', '').strip())
                except Exception:
                    pass
            p.update(**upd)
            save_proxy_data(data)
            return jsonify(status='Live', **upd)
        p.update(
            status='Die',
            country='N/A',
            ping='Timeout',
            tcp=chk.get('tcp', -1),
            icmp=chk.get('icmp', -1),
            dns_ip='',
            dns_geo='',
            dns_match=False,
            via_relay='',
        )
        save_proxy_data(data)
        return jsonify(
            status='Die',
            tcp=chk.get('tcp', -1),
            icmp=chk.get('icmp', -1),
            error=chk.get('error', 'Không phản hồi'),
        )

    @app.route('/api/ota_upload', methods=['POST'])
    @need_auth
    def ota_upload():
        f = request.files.get('firmware')
        if not f:
            return jsonify(bad('Vui lòng chọn tệp cập nhật .bin'))
        return jsonify(apply_manual_uploaded_bin(f))

    @app.route('/api/do', methods=['POST'])
    @need_auth
    def do():
        d = request.get_json(silent=True) or {}
        fn = ACTIONS.get(d.get('a'))
        try:
            res = fn(d) if fn else bad("Hành động không tồn tại")
            return jsonify(res)
        except Exception as e:
            log(f"LỖI /api/do [{d.get('a')}]: {e!r}")
            return jsonify(bad("Lỗi xử lý yêu cầu"))

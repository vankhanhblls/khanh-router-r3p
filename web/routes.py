"""Tất cả Flask HTTP routes & hooks bảo mật cho Khanh Router OS."""

import hashlib
import hmac
import io
import json
import os
import re
import secrets
import time
from functools import wraps

from flask import jsonify, request, send_file, session

from core.config import DIR, FACTORY_SNAP, VERSION
from core.license import (
    LIC_ROUTE,
    device_id,
    gsheet_call,
    lic_eval,
    lic_status,
    lic_text,
    license_url,
)
from core.security import (
    FAILS,
    FAILS_LOCK,
    RESET_FAILS,
    SEC_DH_G,
    SEC_DH_P,
    SEC_LOCK,
    SEC_SESSIONS,
    SEC_TTL,
    attack_event,
    ensure_csrf,
    need_auth,
    sec_get_json,
    sec_resp,
    security_gate,
    ua_hash,
)
from core.shell import bad, good, later, log, run, run_cmd, uci
from core.store import (
    hash_password,
    load_auth,
    load_proxy_data,
    sanitize_restore,
    save_auth,
    save_proxy_data,
)
from network.lte import get_lte_dash_cache
from network.system_info import (
    PING,
    active_wan,
    all_seen_devices,
    get_cpu_data,
    get_leases,
    has_bridge_iso,
    has_ipset,
    has_tproxy,
    read_netdev,
    wan_dev,
    wan_info,
)
from network.wifi import (
    act_wifi_scan,
    act_wifi_wan,
    get_virtual_wifis,
    get_wifi_wan,
    main_wifi_list,
    radio_info,
    setup_radio_on,
    wifi_wan_purge,
)
from proxy.engine import apply_all
from proxy.firewall import ACCT, QUOTA_ACTIVE, SCHED_ACTIVE, conn_counts
from proxy.parser import proxy_session
from proxy.rotation import EVENTS, rot_info
from proxy.xray_mgr import any_xray_running, get_last_errors, get_running_proxy_ids
from system.maintenance import cron_hour
from system.setup_wizard import setup_done
from system.updater import UPD
from web.actions import ACTIONS

_prev_cpu = {"idle": 0.0, "total": 0.0}
_prev_net = {"t": 0.0, "rx": 0, "tx": 0}


def setup_only(f):
    @wraps(f)
    def w(*a, **k):
        if load_auth().get('hash'):
            return jsonify(ok=False, error="Router đã được đăng ký, hãy đăng nhập để dùng chức năng này"), 403
        if request.method == 'POST' and request.headers.get('X-Requested-With') != 'XMLHttpRequest':
            return jsonify(error='csrf'), 403
        return f(*a, **k)
    return w


def register_routes(app):
    @app.before_request
    def _before():
        return security_gate()

    @app.errorhandler(Exception)
    def _on_error(e):
        from werkzeug.exceptions import HTTPException
        if isinstance(e, HTTPException):
            if request.path.startswith('/api/'):
                return jsonify(ok=False, error=e.description or e.name), e.code
            return e
        log(f"LỖI {request.method} {request.path}: {e!r}")
        return jsonify(ok=False, error="Lỗi máy chủ nội bộ, vui lòng thử lại"), 500

    @app.after_request
    def _security_headers(r):
        if request.path.startswith('/api/'):
            r.headers['Cache-Control'] = 'no-store'
        r.headers['X-Content-Type-Options'] = 'nosniff'
        r.headers['X-Frame-Options'] = 'DENY'
        r.headers['Referrer-Policy'] = 'no-referrer'
        r.headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
        r.headers['Cross-Origin-Opener-Policy'] = 'same-origin'
        r.headers['Cross-Origin-Resource-Policy'] = 'same-origin'
        r.headers['X-Permitted-Cross-Domain-Policies'] = 'none'
        r.headers['Content-Security-Policy'] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
            "form-action 'self'; object-src 'none'"
        )
        return r

    @app.route('/favicon.ico')
    def favicon():
        return '', 204

    @app.route('/')
    def index():
        for p in (os.path.join(DIR, 'templates', 'index.html'), os.path.join(DIR, 'index.html')):
            if os.path.exists(p):
                return send_file(p)
        return 'Thiếu index.html (đặt trong templates/index.html hoặc cạnh app.py)', 404

    @app.route('/api/sec/handshake', methods=['GET', 'POST'])
    def sec_handshake():
        now = time.time()
        with SEC_LOCK:
            if len(SEC_SESSIONS) > 128:
                for k in [k for k, v in SEC_SESSIONS.items() if now - v['t'] > SEC_TTL]:
                    SEC_SESSIONS.pop(k, None)
                if len(SEC_SESSIONS) > 128:
                    oldest = sorted(SEC_SESSIONS.items(), key=lambda x: x[1]['t'])[:32]
                    for k, _ in oldest:
                        SEC_SESSIONS.pop(k, None)
        if request.method == 'GET':
            sid = secrets.token_hex(16)
            b = secrets.randbelow(SEC_DH_P - 4) + 2
            pub_b = pow(SEC_DH_G, b, SEC_DH_P)
            with SEC_LOCK:
                SEC_SESSIONS[sid] = {'b': b, 't': now, 'ready': False, 'ip': request.remote_addr or ''}
            return jsonify(
                ok=True, sid=sid, p=format(SEC_DH_P, 'x'), g=SEC_DH_G,
                B=format(pub_b, 'x'), ts=int(now), csrf=ensure_csrf(),
            )
        d = request.get_json(silent=True) or {}
        sid = str(d.get('sid', ''))
        a_hex = str(d.get('A', ''))
        if not (sid and re.fullmatch(r'[0-9a-fA-F]{16,512}', a_hex)):
            return jsonify(ok=False, error='Handshake không hợp lệ'), 400
        pub_a = int(a_hex, 16)
        if not (2 <= pub_a < SEC_DH_P - 1):
            return jsonify(ok=False, error='Khóa công khai không hợp lệ'), 400
        with SEC_LOCK:
            sess = SEC_SESSIONS.get(sid)
            if not sess or now - sess['t'] > 120:
                return jsonify(ok=False, error='Phiên handshake đã hết hạn'), 400
            shared = pow(pub_a, sess['b'], SEC_DH_P)
            s_hex = format(shared, 'x')
            sess['k_enc'] = hashlib.sha256(('enc|' + s_hex).encode('ascii')).digest()
            sess['k_mac'] = hashlib.sha256(('mac|' + s_hex).encode('ascii')).digest()
            sess['ready'] = True
            sess['t'] = now
            sess.pop('b', None)
        return jsonify(ok=True, sid=sid, ready=True, csrf=ensure_csrf())

    @app.route('/api/login', methods=['POST'])
    def login():
        ip = request.remote_addr
        try:
            d = sec_get_json()
        except ValueError as e:
            return jsonify(ok=False, error=str(e)), 400
        a = load_auth()
        user_input = str(d.get('user', '')).strip()
        pw_input = str(d.get('password', ''))

        if d.get('action') == 'register':
            if a.get('hash'):
                return jsonify(ok=False, error="Router đã có tài khoản, hãy đăng nhập (quên mật khẩu thì bấm 'Quên mật khẩu?')"), 409
            phone_input = str(d.get('phone', '')).strip()
            if not user_input or not phone_input or len(pw_input) < 6:
                return jsonify(ok=False, error="Nhập đủ Tên đăng nhập, SĐT và Mật khẩu (>= 6 ký tự)"), 400
            if not re.fullmatch(r'0\d{9}', phone_input):
                return jsonify(ok=False, error="Số điện thoại phải gồm đúng 10 chữ số và bắt đầu bằng số 0"), 400
            r = gsheet_call('register', user_input, phone_input, password=pw_input)
            if r is None:
                return jsonify(ok=False, error="Lỗi mạng: Không thể kết nối máy chủ bản quyền"), 500
            if r.get('status') == 'dup':
                return jsonify(ok=False, error=r.get('msg') or "Số điện thoại này đã được đăng ký"), 409
            if r.get('status') != 'ok':
                return jsonify(ok=False, error=r.get('msg') or "Máy chủ bản quyền từ chối đăng ký"), 403
            lic = str(r.get('license', '0'))
            salt = secrets.token_hex(16)
            a = {
                "user": user_input, "phone": phone_input, "salt": salt,
                "hash": hash_password(pw_input, salt), "secret": secrets.token_hex(32),
                "license": lic, "lic_checked": int(time.time()), "pw_synced": True,
            }
            save_auth(a)
            app.secret_key = a['secret']
            st = lic_eval(a)
            if st['ok']:
                session.clear()
                session.permanent = True
                session['ok'] = True
                session['seen'] = time.time()
                session['ua'] = ua_hash()
                session['sv'] = int(a.get('sv', 0) or 0)
                session['csrf'] = secrets.token_hex(24)
                return jsonify(ok=True, msg="Kích hoạt thành công!")
            return jsonify(ok=False, error="Đã gửi đăng ký. " + st['msg'], lic=st['state']), 403

        if not a.get('hash'):
            return jsonify(ok=False, error="Router chưa được đăng ký"), 403

        st = lic_status(refresh=True)
        if not st['ok']:
            session.clear()
            return jsonify(ok=False, error=st['msg'], lic=st['state']), 403

        with FAILS_LOCK:
            if len(FAILS) > 500:
                FAILS.clear()
            n, t = FAILS.get(ip, (0, 0))
        if n >= 5 and time.time() - t < 300:
            attack_event('login_lock', 'Tiếp tục dò mật khẩu khi đang bị khóa', 1, gap=20)
            return jsonify(ok=False, error="Sai quá nhiều lần, thử lại sau 5 phút"), 429

        ok_u = hmac.compare_digest(user_input.encode(), str(a.get('user', '')).encode())
        ok_p = hmac.compare_digest(hash_password(pw_input, a['salt']), a['hash'])
        if ok_u and ok_p:
            with FAILS_LOCK:
                FAILS.pop(ip, None)
            if not a.get('pw_synced'):
                rr = gsheet_call('change_password', a['user'], a.get('phone', ''), password=pw_input)
                if rr and rr.get('status') == 'ok' and not rr.get('offline'):
                    a['pw_synced'] = True
                    save_auth(a)
            session.clear()
            session.permanent = True
            session['ok'] = True
            session['seen'] = time.time()
            session['ua'] = ua_hash()
            session['sv'] = int(a.get('sv', 0) or 0)
            session['csrf'] = secrets.token_hex(24)
            return jsonify(ok=True)

        with FAILS_LOCK:
            FAILS[ip] = (n + 1, time.time())
        attack_event('login_fail', "Đăng nhập sai, user='%s'" % re.sub(r'[^\w@.-]', '?', user_input)[:30], 0)
        left = 5 - (n + 1)
        msg = "Sai tên đăng nhập hoặc mật khẩu" + (f" (còn {left} lần thử)" if left > 0 else ". Đã bị khóa 5 phút")
        return jsonify(ok=False, error=msg), 401

    @app.route('/api/forgot', methods=['POST'])
    def forgot():
        ip = request.remote_addr
        try:
            d = sec_get_json()
        except ValueError as e:
            return jsonify(ok=False, error=str(e)), 400
        a = load_auth()
        if not a.get('hash'):
            return jsonify(ok=False, error="Router chưa được đăng ký"), 403
        n, t = RESET_FAILS.get(ip, (0, 0))
        if n >= 5 and time.time() - t < 600:
            return jsonify(ok=False, error="Thử quá nhiều lần, hãy đợi 10 phút"), 429
        phone = re.sub(r'\D', '', str(d.get('phone', ''))).lstrip('0')
        if not phone or phone != re.sub(r'\D', '', str(a.get('phone', ''))).lstrip('0'):
            RESET_FAILS[ip] = (n + 1, time.time())
            attack_event('forgot_fail', 'Quên mật khẩu: sai SĐT / mã đặt lại', 0)
            return jsonify(ok=False, error="Số điện thoại không khớp với tài khoản đã đăng ký"), 403
        if not license_url():
            return jsonify(ok=False, error="Chưa cấu hình máy chủ bản quyền. Hãy xóa file /root/router_ui/auth.json qua SSH rồi đăng ký lại"), 400
        step = d.get('step')
        if step == 'request':
            r = gsheet_call('reset_request', a['user'], a.get('phone', ''))
            if r is None:
                return jsonify(ok=False, error="Lỗi mạng: Không thể kết nối máy chủ bản quyền"), 500
            if r.get('status') != 'ok':
                return jsonify(ok=False, error=r.get('msg') or "Không gửi được yêu cầu"), 403
            return jsonify(ok=True, msg="Đã gửi yêu cầu. Hãy liên hệ Admin (Zalo) để nhận mã đặt lại mật khẩu")
        if step == 'verify':
            code, pw = str(d.get('code', '')).strip(), str(d.get('password', ''))
            if len(pw) < 6:
                return jsonify(ok=False, error="Mật khẩu mới tối thiểu 6 ký tự"), 400
            if not code:
                return jsonify(ok=False, error="Nhập mã đặt lại do Admin cấp"), 400
            r = gsheet_call('reset_verify', a['user'], a.get('phone', ''), code=code, password=pw)
            if r is None:
                return jsonify(ok=False, error="Lỗi mạng: Không thể kết nối máy chủ bản quyền"), 500
            if r.get('status') != 'ok':
                RESET_FAILS[ip] = (n + 1, time.time())
                attack_event('forgot_fail', 'Quên mật khẩu: sai SĐT / mã đặt lại', 0)
                return jsonify(ok=False, error=r.get('msg') or "Mã đặt lại không đúng hoặc đã dùng rồi"), 403
            salt = secrets.token_hex(16)
            a.update(salt=salt, hash=hash_password(pw, salt), pw_synced=True)
            save_auth(a)
            RESET_FAILS.pop(ip, None)
            FAILS.clear()
            return jsonify(ok=True, msg="Đã đổi mật khẩu, hãy đăng nhập lại")
        return jsonify(ok=False, error="Yêu cầu không hợp lệ"), 400

    @app.route('/api/logout', methods=['POST'])
    def logout():
        session.clear()
        return jsonify(ok=True)

    @app.route('/api/me')
    def me():
        a = load_auth()
        st = lic_status(refresh=True)
        if not st['ok'] and session.get('ok'):
            session.clear()
        return jsonify(
            ok=bool(session.get('ok')) and st['ok'],
            registered=bool(a.get('hash')),
            license=a.get('license', '0'),
            lic_text=lic_text(a),
            lic=st,
            csrf=ensure_csrf(),
        )

    @app.route('/api/realtime')
    @need_auth
    def realtime():
        idle, total = get_cpu_data()
        cpu = (
            100 * ((total - _prev_cpu['total']) - (idle - _prev_cpu['idle'])) / (total - _prev_cpu['total'])
            if total > _prev_cpu['total']
            else 0
        )
        _prev_cpu.update(idle=idle, total=total)
        try:
            with open('/proc/meminfo') as f:
                mi = {l.split(':')[0]: int(l.split()[1]) for l in f if ':' in l}
            used = mi['MemTotal'] - mi['MemFree'] - mi.get('Buffers', 0) - mi.get('Cached', 0)
            ram, ram_t = used / mi['MemTotal'] * 100, f"{used // 1024} / {mi['MemTotal'] // 1024} MB"
        except Exception:
            ram, ram_t = 0, "N/A"
        try:
            temp = round(int(open('/sys/class/thermal/thermal_zone0/temp').read()) / 1000, 1)
        except Exception:
            temp = None
        try:
            up = int(float(open('/proc/uptime').read().split()[0]))
            load = open('/proc/loadavg').read().split()[:3]
        except Exception:
            up, load = 0, []
        rx, tx = read_netdev(wan_dev() or 'eth0')
        now = time.time()
        dt = now - _prev_net['t']
        rxs = max(0, (rx - _prev_net['rx']) / dt) if _prev_net['t'] and dt > 0 else 0
        txs = max(0, (tx - _prev_net['tx']) / dt) if _prev_net['t'] and dt > 0 else 0
        _prev_net.update(t=now, rx=rx, tx=tx)
        try:
            ct = int(open('/proc/sys/net/netfilter/nf_conntrack_count').read())
        except Exception:
            ct = 0
        return jsonify(
            cpu=round(cpu, 1), ram=round(ram, 1), ram_t=ram_t, temp=temp, uptime=up, load=load,
            rx=rxs, tx=txs, rx_total=rx, tx_total=tx, conns=ct, clients=len(all_seen_devices()),
            xray=any_xray_running(), ping=PING['ms'], lte_dash=get_lte_dash_cache(),
        )

    @app.route('/api/traffic')
    @need_auth
    def traffic():
        cc = conn_counts()
        v = {ip: {"rx": x[0], "tx": x[1], "rxs": x[2], "txs": x[3], "c": cc.get(ip, 0)} for ip, x in list(ACCT['d'].items())}
        for ip, c in cc.items():
            v.setdefault(ip, {"rx": 0, "tx": 0, "rxs": 0, "txs": 0, "c": c})
        return jsonify(traffic=v, sched=sorted(SCHED_ACTIVE), quota=sorted(QUOTA_ACTIVE), ping=PING['ms'])

    @app.route('/api/state')
    @need_auth
    def state():
        aw = active_wan(True)
        st = aw['st']
        rel = dict(re.findall(r"(\w+)='([^']*)'", run_cmd("cat /etc/openwrt_release")))
        return jsonify(
            clients=all_seen_devices(),
            data=load_proxy_data(),
            v_wifis=get_virtual_wifis(),
            main_wifi=main_wifi_list(),
            wifi_wan=get_wifi_wan(),
            sched=sorted(SCHED_ACTIVE),
            quota=sorted(QUOTA_ACTIVE),
            radios=radio_info(),
            leases=get_leases(),
            rot=rot_info(),
            events=list(EVENTS[-25:]),
            xray=any_xray_running(),
            running_proxies=sorted(get_running_proxy_ids()),
            xray_errors=get_last_errors(),
            lte_dash=get_lte_dash_cache(),
            svc=os.path.exists('/etc/rc.d/S99khanh-router'),
            cron=cron_hour(),
            caps={"tproxy": has_tproxy(), "ipset": has_ipset(), "bridge_iso": has_bridge_iso()},
            setup_done=setup_done(),
            snap=os.path.exists(FACTORY_SNAP),
            ver=VERSION,
            upd_av=bool(UPD.get('available')),
            upd_latest=UPD.get('latest', ''),
            sys={
                "model": run_cmd("cat /tmp/sysinfo/model") or "Khanh Router R3P",
                "release": f"Khanh Router OS {VERSION}",
                "wan_ip": aw['ip'],
                "wan_up": aw['up'],
                "wan_name": aw['name'],
                "wan_dev": aw['dev'],
                "gateway": aw['gw'],
                "dns": st.get('dns-server', []),
                "lan_ip": uci('get', 'network.lan.ipaddr') or '192.168.5.1',
                "wan_proto": uci('get', 'network.wan.proto') or 'dhcp',
                "wan_user": uci('get', 'network.wan.username'),
                "wan_ip_s": uci('get', 'network.wan.ipaddr'),
                "wan_mask": uci('get', 'network.wan.netmask'),
                "wan_gw": uci('get', 'network.wan.gateway'),
                "custom_dns": uci('get', 'network.wan.dns'),
                "time": run_cmd("date '+%H:%M:%S %d/%m/%Y'"),
                "license": load_auth().get('license', '0'),
                "lic_text": lic_text(),
                "lic_route": LIC_ROUTE.get('name', 'Trực tiếp'),
                "device_id": device_id(),
            },
        )

    @app.route('/api/check_proxy/<pid>')
    @need_auth
    def check_proxy(pid):
        from proxy.smart_egress import check_proxy_multi_endpoint

        data = load_proxy_data()
        p = next((x for x in data['proxies'] if x['id'] == pid), None)
        if not p:
            return jsonify(status='error')

        chk = check_proxy_multi_endpoint(p)

        data = load_proxy_data()
        p = next((x for x in data['proxies'] if x['id'] == pid), None)
        if not p:
            return jsonify(status='error')
        if chk.get('ok'):
            via_r = chk.get('via_relay', '')
            upd = dict(
                status='Live',
                country=chk['country'],
                ping=chk['ping'],
                ip_out=chk['ip_out'],
                dns_ip=chk['dns_ip'],
                dns_geo=chk['dns_geo'],
                dns_match=chk['dns_match'],
                via_relay=via_r,
            )
            if p.get('tcp', -1) < 0:
                try:
                    upd['tcp'] = int(str(chk['ping']).replace('ms', '').strip())
                    upd['tcp_via'] = via_r
                except Exception:
                    pass
            p.update(**upd)
            save_proxy_data(data)
            return jsonify(
                status='Live',
                country=chk['country'],
                ping=chk['ping'],
                ip_out=chk['ip_out'],
                dns_ip=chk['dns_ip'],
                dns_geo=chk['dns_geo'],
                dns_match=chk['dns_match'],
                via_relay=via_r,
                tcp=p.get('tcp'),
                tcp_via=p.get('tcp_via', ''),
            )
        p.update(status='Die', country='N/A', ping='Timeout', dns_ip='', dns_geo='', dns_match=False, via_relay='')
        save_proxy_data(data)
        return jsonify(status='Die', wan_down=bool(chk.get('wan_down')))

    @app.route('/api/do', methods=['POST'])
    @need_auth
    def do():
        try:
            d = sec_get_json()
        except ValueError as e:
            return jsonify(bad(str(e))), 400
        fn = ACTIONS.get(d.get('a'))
        try:
            res = fn(d) if fn else bad("Hành động không tồn tại")
            return sec_resp(res)
        except Exception as e:
            log(f"LỖI /api/do [{d.get('a')}]: {e!r}")
            return sec_resp(bad("Lỗi xử lý yêu cầu"))

    @app.route('/api/backup/<kind>')
    @need_auth
    def backup(kind):
        if kind == 'system':
            run_cmd("sysupgrade -b /tmp/backup.tar.gz")
            return send_file('/tmp/backup.tar.gz', as_attachment=True, download_name='router-backup.tar.gz')
        return send_file(
            io.BytesIO(json.dumps(load_proxy_data(), indent=1).encode()),
            as_attachment=True,
            download_name='proxy_data.json',
        )

    @app.route('/api/restore', methods=['POST'])
    @need_auth
    def restore():
        try:
            d = sanitize_restore(json.loads(request.files['file'].read(8 * 1024 * 1024).decode()))
            save_proxy_data(d)
            apply_all(force=True)
            return jsonify(good("Đã khôi phục dữ liệu proxy"))
        except Exception:
            return jsonify(bad("File backup không hợp lệ"))

    @app.route('/api/setup/wifi_scan', methods=['POST'])
    @setup_only
    def setup_wifi_scan():
        d = request.get_json(silent=True) or {}
        band = '5g' if d.get('band') == '5g' else '2g'
        if not setup_radio_on('radio1' if band == '5g' else 'radio0'):
            return jsonify(ok=False, error="Router không có băng tần này")
        r = act_wifi_scan({'band': band})
        if r.get('ok') and not r.get('aps'):
            time.sleep(3)
            r = act_wifi_scan({'band': band})
        if not r.get('ok'):
            return jsonify(r)
        return jsonify(ok=True, aps=r['aps'])

    @app.route('/api/setup/wifi_connect', methods=['POST'])
    @setup_only
    def setup_wifi_connect():
        d = request.get_json(silent=True) or {}
        ssid, pwd = str(d.get('ssid', '')).strip(), str(d.get('pwd', ''))
        band = '5g' if d.get('band') == '5g' else '2g'
        if not ssid or len(ssid) > 32 or re.search(r'[\x00-\x1f]', ssid):
            return jsonify(bad("Tên Wi-Fi không hợp lệ"))
        if pwd and not 8 <= len(pwd) <= 63:
            return jsonify(bad("Mật khẩu Wi-Fi phải từ 8 đến 63 ký tự"))
        if not setup_radio_on('radio1' if band == '5g' else 'radio0'):
            return jsonify(bad("Router không có băng tần này"))
        wifi_wan_purge()
        return jsonify(act_wifi_wan({'ssid': ssid, 'pwd': pwd, 'band': band}))

    @app.route('/api/setup/wifi_del', methods=['POST'])
    @setup_only
    def setup_wifi_del():
        if not wifi_wan_purge():
            return jsonify(bad("Chưa có kết nối Wi-Fi thu sóng"))
        later("wifi reload", 1)
        return jsonify(good("Đã xóa kết nối Wi-Fi thu sóng"))

    @app.route('/api/setup/wifi_status')
    @setup_only
    def setup_wifi_status():
        aw = active_wan(True)
        return jsonify(
            ok=True, wan_up=aw['up'], wan_ip=aw['ip'], wan_name=aw['name'],
            wifi=get_wifi_wan(), wifi_up=bool(wan_info('wwan').get('up')), ping=PING['ms'],
        )

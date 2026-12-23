import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import subprocess
import threading
import time
import urllib.parse
from functools import wraps

from flask import jsonify, request, session

from core.config import ATTACK_NO_RESET_FLAG, DATA_DIR, FACTORY_SNAP, KEEP_FILES
from core.license import gsheet_call, lic_eval
from core.shell import bad, good, log, run_cmd
from core.store import hash_password, load_auth, save_auth

SEC_DH_P = int(
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD1"
    "29024E088A67CC74020BBEA63B139B22514A08798E3404DD"
    "EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245"
    "E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
    "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE65381"
    "FFFFFFFFFFFFFFFF", 16
)
SEC_DH_G = 2
SEC_SESSIONS = {}
SEC_NONCES = {}
SEC_LOCK = threading.Lock()
RATE_WIN = {}
TEMP_BAN = {}
RATE_LOCK = threading.Lock()
SEC_TTL = 1800
NONCE_TTL = 180

FAILS = {}
FAILS_LOCK = threading.Lock()
RESET_FAILS = {}
RESET_PW_FAILS = {}
SESSION_IDLE = 86400
HOST_SUFFIX = ('.lan', '.local', '.ts.net', '.home.arpa', '.localdomain')

# TẮT tự động firstboot/xóa sạch router để tránh lỗi tự mất cấu hình & mất giao diện web do báo động giả
# Khi đạt ngưỡng tấn công chỉ tạm khóa IP vi phạm và gửi cảnh báo (Google Sheet + Telegram)
ATTACK_AUTO_RESET = False
ATTACK_WINDOW = 900
ATTACK_LIMIT = 30
ATT = {"ev": [], "alerted": {}, "gap": {}, "busy": False}
ATT_LOCK = threading.Lock()

SCAN_RE = re.compile(
    r'(\.\./|\.\.\\|%2e%2e|/etc/(passwd|shadow)|/\.(env|git|ssh)\b|wp-(login|admin)|phpmyadmin|boot\.ini|'
    r'\.(php|asp|aspx|jsp)\b|/webshell|jndi:|<script|union[\s+]+select|/bin/(ba)?sh\b|`|\$\()',
    re.I,
)


def _sec_xor_stream(key_bytes, iv_bytes, data_bytes):
    out = bytearray(len(data_bytes))
    ctr = 0
    pos = 0
    n = len(data_bytes)
    while pos < n:
        blk = hashlib.sha256(key_bytes + iv_bytes + ctr.to_bytes(4, 'big')).digest()
        take = min(32, n - pos)
        for i in range(take):
            out[pos + i] = data_bytes[pos + i] ^ blk[i]
        pos += take
        ctr += 1
    return bytes(out)


def sec_encrypt(sess, obj, path=''):
    raw = json.dumps(obj, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    iv = secrets.token_bytes(16)
    ts = int(time.time())
    nonce = secrets.token_hex(12)
    ct = _sec_xor_stream(sess['k_enc'], iv, raw)
    iv_b64 = base64.b64encode(iv).decode('ascii')
    ct_b64 = base64.b64encode(ct).decode('ascii')
    mac_in = f"{iv_b64}|{ts}|{nonce}|{path}|{ct_b64}".encode('utf-8')
    mac = hmac.new(sess['k_mac'], mac_in, hashlib.sha256).hexdigest()
    return {"_enc": 1, "iv": iv_b64, "ts": ts, "nonce": nonce, "ct": ct_b64, "mac": mac}


def sec_decrypt(payload, path=''):
    sid = str(payload.get('sid', ''))
    iv_b64 = str(payload.get('iv', ''))
    ct_b64 = str(payload.get('ct', ''))
    mac = str(payload.get('mac', ''))
    nonce = str(payload.get('nonce', ''))
    try:
        ts = int(payload.get('ts', 0))
    except Exception:
        return None, "Gói tin mã hóa không hợp lệ"
    now = time.time()
    if abs(now - ts) > 300:
        return None, "Gói tin đã hết hạn hoặc lệch giờ"
    if not (sid and iv_b64 and ct_b64 and mac and len(nonce) >= 12):
        return None, "Thiếu thông tin xác thực gói tin"
    with SEC_LOCK:
        sess = SEC_SESSIONS.get(sid)
        if not sess or not sess.get('ready') or now - sess['t'] > SEC_TTL:
            return None, "Phiên mã hóa đã hết hạn, vui lòng tải lại trang"
        if len(SEC_NONCES) > 4000:
            cut = now - NONCE_TTL
            for k in [k for k, v in SEC_NONCES.items() if v < cut]:
                SEC_NONCES.pop(k, None)
        nk = f"{sid}:{nonce}"
        if nk in SEC_NONCES:
            attack_event('replay', f'Phát hiện Replay Attack trên {path}', 5)
            return None, "Phát hiện gói tin lặp lại (Replay Attack)"
        SEC_NONCES[nk] = now
        sess['t'] = now
        k_enc, k_mac = sess['k_enc'], sess['k_mac']
    mac_in = f"{iv_b64}|{ts}|{nonce}|{path}|{ct_b64}".encode('utf-8')
    exp = hmac.new(k_mac, mac_in, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(mac, exp):
        attack_event('tamper', f'Gói tin bị sửa đổi (HMAC sai) trên {path}', 6)
        return None, "Gói tin bị thay đổi trên đường truyền"
    try:
        iv = base64.b64decode(iv_b64)
        ct = base64.b64decode(ct_b64)
        raw = _sec_xor_stream(k_enc, iv, ct)
        return json.loads(raw.decode('utf-8')), None
    except Exception:
        return None, "Không giải mã được dữ liệu"


def sec_get_json():
    d = request.get_json(silent=True)
    if not isinstance(d, dict):
        return {}
    if d.get('_enc') == 1:
        dec, err = sec_decrypt(d, request.path)
        if err:
            raise ValueError(err)
        return dec if isinstance(dec, dict) else {}
    return d


def sec_resp(obj, status=200):
    if request.headers.get('X-Enc') == '1':
        sid = request.headers.get('X-Sec-Sid', '')
        with SEC_LOCK:
            sess = SEC_SESSIONS.get(sid)
            if sess and sess.get('ready') and time.time() - sess['t'] <= SEC_TTL:
                return jsonify(sec_encrypt(sess, obj, request.path)), status
    return jsonify(obj), status


def ua_hash():
    return hashlib.sha256((request.headers.get('User-Agent') or '').encode('utf-8')).hexdigest()[:24]


def ensure_csrf():
    tok = session.get('csrf')
    if not tok:
        tok = secrets.token_hex(24)
        session['csrf'] = tok
    return tok


def rate_check(ip, bucket, limit, window=60):
    now = time.time()
    with RATE_LOCK:
        ban_until = TEMP_BAN.get(ip, 0)
        if ban_until > now:
            return False, int(ban_until - now)
        if len(RATE_WIN) > 2000:
            RATE_WIN.clear()
        k = (ip, bucket)
        arr = [t for t in RATE_WIN.get(k, []) if now - t < window]
        arr.append(now)
        RATE_WIN[k] = arr
        if len(arr) > limit:
            if len(arr) > limit * 2:
                TEMP_BAN[ip] = now + 900
            return False, window
    return True, 0


def host_ok():
    """Chống DNS-rebinding."""
    h = (request.host or '').strip().lower()
    if h.startswith('['):
        h = h[1:h.find(']')] if ']' in h else h
    elif h.count(':') == 1:
        h = h.rsplit(':', 1)[0]
    if not h:
        return True
    try:
        ipaddress.ip_address(h)
        return True
    except ValueError:
        pass
    if h == 'localhost' or '.' not in h or h.endswith(HOST_SUFFIX):
        return True
    try:
        with open(os.path.join(DATA_DIR, 'allowed_hosts.txt')) as f:
            return h in {x.strip().lower() for x in f.read().split() if x.strip()}
    except Exception:
        return False


def security_gate():
    ip = request.remote_addr or ''
    if request.path.startswith('/api/'):
        is_auth_ep = request.path in ('/api/login', '/api/forgot')
        ok_rate, wait_s = rate_check(ip, 'auth' if is_auth_ep else 'api', 15 if is_auth_ep else 240, 60)
        if not ok_rate:
            return jsonify(ok=False, error=f'Gửi quá nhiều yêu cầu, vui lòng thử lại sau {wait_s} giây'), 429
    try:
        full = urllib.parse.unquote(urllib.parse.unquote(request.full_path or ''))
        if SCAN_RE.search(full):
            with RATE_LOCK:
                TEMP_BAN[ip] = time.time() + 900
            attack_event('scan', f'Dò quét/tiêm mã: {full[:120]}', 8)
            return jsonify(ok=False, error='Not found'), 404
    except Exception:
        pass
    if not host_ok():
        attack_event('host', f'Host lạ: {(request.host or "")[:60]}', 0, gap=600)
        return jsonify(
            ok=False,
            error="Tên miền truy cập không được phép (thêm vào /root/router_ui/allowed_hosts.txt nếu là của bạn)",
        ), 400
    if request.method == 'POST' and request.path.startswith('/api/'):
        if request.headers.get('X-Requested-With') != 'XMLHttpRequest':
            return jsonify(ok=False, error='csrf'), 403
        if request.path != '/api/sec/handshake':
            sess_csrf = session.get('csrf')
            hdr_csrf = request.headers.get('X-CSRF-Token', '')
            if sess_csrf and hdr_csrf and not hmac.compare_digest(sess_csrf, hdr_csrf):
                # Chỉ cảnh báo (weight=0) vì tab trình duyệt cũ sau khi router khởi động lại dễ gửi CSRF cũ
                attack_event('csrf', f'Sai CSRF token trên {request.path}', 0, gap=120)
                return jsonify(ok=False, error='csrf'), 403
    return None


def need_auth(f):
    @wraps(f)
    def w(*a, **k):
        if not session.get('ok'):
            return jsonify(error='auth'), 401
        if time.time() - float(session.get('seen', 0) or 0) > SESSION_IDLE:
            session.clear()
            return jsonify(error='auth'), 401
        if session.get('ua') and session.get('ua') != ua_hash():
            session.clear()
            attack_event('hijack', 'Phát hiện thay đổi User-Agent trong phiên đăng nhập', 0, gap=120)
            return jsonify(error='auth'), 401
        auth_data = load_auth()
        if int(session.get('sv', 0) or 0) != int(auth_data.get('sv', 0) or 0):
            session.clear()
            return jsonify(error='auth'), 401
        session['seen'] = time.time()
        if not lic_eval(auth_data)['ok']:
            session.clear()
            return jsonify(error='license'), 403
        if request.method == 'POST' and request.headers.get('X-Requested-With') != 'XMLHttpRequest':
            return jsonify(error='csrf'), 403
        return f(*a, **k)
    return w


def send_alert(kind, detail, level='alert'):
    ok = False
    try:
        a = load_auth()
        if a.get('hash'):
            r = gsheet_call(
                'alert', a.get('user', ''), a.get('phone', ''),
                kind=str(kind)[:40], detail=str(detail)[:300], level=level,
            )
            ok = bool(r and r.get('status') == 'ok')
    except Exception as e:
        log(f"Lỗi gửi cảnh báo: {e!r}")
    try:
        from network.usage import tg_send
        tg_send(f"CẢNH BÁO [{kind}] {detail}"[:400])
    except Exception:
        pass
    return ok


def attack_event(kind, detail='', weight=1, gap=0):
    try:
        ip = request.remote_addr or ''
    except Exception:
        ip = ''
    now = time.time()
    with ATT_LOCK:
        if gap:
            if now - ATT['gap'].get((kind, ip), 0) < gap:
                return
            if len(ATT['gap']) > 500:
                ATT['gap'].clear()
            ATT['gap'][(kind, ip)] = now
        if weight:
            ATT['ev'].append((now, weight))
        ATT['ev'] = [e for e in ATT['ev'] if now - e[0] <= ATTACK_WINDOW]
        score = sum(w for _, w in ATT['ev'])
        tag = kind if (weight >= 5 or weight == 0) else ('warn' if score >= ATTACK_LIMIT // 2 else '')
        send = bool(tag) and now - ATT['alerted'].get(tag, 0) > (600 if weight == 0 else 120)
        if send:
            ATT['alerted'][tag] = now
        trip = score >= ATTACK_LIMIT and not ATT['busy']
        if trip:
            ATT['busy'] = True
    text = f"IP {ip} | điểm {score}/{ATTACK_LIMIT} | {detail}"
    log(f"ATTACK [{kind}] {text}")
    if trip:
        threading.Thread(target=attack_reset, args=(kind, text), daemon=True).start()
    elif send:
        threading.Thread(target=send_alert, args=(kind, text), daemon=True).start()


def attack_reset(kind, text):
    # Luôn khóa tạm IP nghi vấn & gửi cảnh báo, KHÔNG bao giờ tự chạy firstboot xóa sạch cấu hình router
    if not ATTACK_AUTO_RESET or os.path.exists(ATTACK_NO_RESET_FLAG):
        send_alert('ATTACK_LIMIT', text + ' | Đạt ngưỡng tấn công (đã tạm chặn IP & cảnh báo, giữ nguyên cấu hình router)')
        with ATT_LOCK:
            ATT['busy'] = False
            ATT['ev'] = []
        return
    log("ATTACK: đạt ngưỡng -> gửi cảnh báo rồi tự reset về OpenWrt mặc định")
    t = threading.Thread(
        target=send_alert, args=('AUTO_RESET', text + ' | Router TỰ RESET về OpenWrt mặc định'), daemon=True
    )
    t.start()
    t.join(30)
    spawn_reset('openwrt', 1)


def spawn_reset(mode, delay=3):
    lines = [
        '#!/bin/sh',
        f'sleep {int(delay)}',
        'TS=$(command -v tailscale); [ -n "$TS" ] && timeout 15 "$TS" logout >/dev/null 2>&1',
        '/etc/init.d/khanh-router stop >/dev/null 2>&1',
        'killall xray >/dev/null 2>&1',
    ]
    if mode == 'openwrt':
        lines += [
            'sync',
            'if command -v firstboot >/dev/null 2>&1; then firstboot -y >/dev/null 2>&1',
            'elif command -v jffs2reset >/dev/null 2>&1; then jffs2reset -y >/dev/null 2>&1',
            'else rm -rf /overlay/upper/* /overlay/work/* >/dev/null 2>&1; fi',
        ]
    else:
        keep = '|'.join(KEEP_FILES)
        lines += [
            f'D="{DATA_DIR}"',
            'for f in "$D"/* "$D"/.[!.]*; do',
            '  [ -e "$f" ] || continue',
            f'  case "$(basename "$f")" in {keep}) ;; *) rm -rf "$f";; esac',
            'done',
            f'if [ -s "{FACTORY_SNAP}" ]; then',
            '  T=/tmp/khanh_snap; rm -rf $T; mkdir -p $T',
            f'  tar -xzf "{FACTORY_SNAP}" -C $T >/dev/null 2>&1',
            '  [ -d $T/etc/config ] && cp -f $T/etc/config/* /etc/config/',
            '  rm -rf $T',
            'fi',
            "sed -i '/# khanh-reboot/d' /etc/crontabs/root 2>/dev/null",
            'rm -f /tmp/khanh_router.log /tmp/setup_install.log /tmp/xray.log /tmp/xray_px_*.json',
        ]
    lines += ['sync', 'reboot']
    p = '/tmp/.khanh_reset.sh'
    with open(p, 'w') as f:
        f.write('\n'.join(lines) + '\n')
    os.chmod(p, 0o700)
    subprocess.Popen(
        ['sh', p], start_new_session=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def _reset_job(mode, ip):
    t = threading.Thread(
        target=send_alert, args=('USER_RESET', f'Người dùng reset hệ thống ({mode}) từ IP {ip}', 'info'), daemon=True
    )
    t.start()
    t.join(25)
    spawn_reset(mode, 2)


def act_sys_reset(d):
    mode = str(d.get('mode', ''))
    if mode not in ('openwrt', 'fresh'):
        return bad("Chế độ reset không hợp lệ")
    ip = request.remote_addr or ''
    n, t = RESET_PW_FAILS.get(ip, (0, 0))
    if n >= 5 and time.time() - t < 300:
        return bad("Nhập sai quá nhiều lần, thử lại sau 5 phút")
    a = load_auth()
    pw = str(d.get('password', ''))
    if not a.get('hash') or not hmac.compare_digest(hash_password(pw, a['salt']), a['hash']):
        if len(RESET_PW_FAILS) > 200:
            RESET_PW_FAILS.clear()
        RESET_PW_FAILS[ip] = (n + 1, time.time())
        attack_event('reset_pw', f'Nhập sai mật khẩu xác nhận reset ({mode})', 0)
        return bad("Sai mật khẩu xác nhận")
    RESET_PW_FAILS.pop(ip, None)
    log(f"RESET HỆ THỐNG [{ip}] chế độ: {mode}")
    threading.Thread(target=_reset_job, args=(mode, ip), daemon=True).start()
    if mode == 'openwrt':
        return good("Đang xóa toàn bộ về OpenWrt mặc định rồi khởi động lại. Sau đó cần chạy lại install.sh để cài Khanh Router.")
    note = "" if os.path.exists(FACTORY_SNAP) else " (Chưa có bản chụp cấu hình gốc nên chỉ xóa dữ liệu Khanh Router, cấu hình mạng giữ nguyên.)"
    return good("Đang đưa Khanh Router về trạng thái mới cài rồi khởi động lại." + note)


def factory_snapshot():
    try:
        if os.path.exists(FACTORY_SNAP) or load_auth().get('hash'):
            return
        run_cmd(f"sysupgrade -b {FACTORY_SNAP}")
        if os.path.exists(FACTORY_SNAP):
            os.chmod(FACTORY_SNAP, 0o600)
    except Exception as e:
        log(f"Không chụp được cấu hình gốc: {e!r}")


def legacy_cleanup():
    try:
        a = load_auth()
        if 'term_hash' in a or 'term_salt' in a:
            a.pop('term_hash', None)
            a.pop('term_salt', None)
            save_auth(a)
    except Exception:
        pass
    for fn in ('term_allow.txt',):
        try:
            os.remove(os.path.join(DATA_DIR, fn))
        except Exception:
            pass

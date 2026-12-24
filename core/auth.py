"""Xác thực cục bộ siêu nhẹ (mặc định admin/admin, không phụ thuộc máy chủ ngoài)."""

import hmac
import secrets
import threading
import time
from functools import wraps

from flask import jsonify, request, session

from core.shell import bad, good
from core.store import hash_password, load_auth, save_auth

FAILS = {}
FAILS_LOCK = threading.Lock()


def ensure_csrf():
    tok = session.get('csrf')
    if not tok:
        tok = secrets.token_hex(20)
        session['csrf'] = tok
    return tok


def need_auth(f):
    @wraps(f)
    def w(*a, **k):
        if not session.get('ok'):
            return jsonify(ok=False, error='auth'), 401
        if request.method == 'POST':
            if request.headers.get('X-Requested-With') != 'XMLHttpRequest':
                return jsonify(ok=False, error='csrf'), 403
            tok = session.get('csrf')
            hdr = request.headers.get('X-CSRF-Token', '')
            if tok and not hmac.compare_digest(tok, hdr):
                return jsonify(ok=False, error='csrf'), 403
        return f(*a, **k)
    return w


def verify_login(user_in, pw_in, ip=''):
    with FAILS_LOCK:
        if len(FAILS) > 200:
            FAILS.clear()
        n, t = FAILS.get(ip, (0, 0))
    if n >= 8 and time.time() - t < 180:
        return False, "Sai mật khẩu quá nhiều lần, thử lại sau 3 phút"

    a = load_auth()
    ok_u = hmac.compare_digest(str(user_in or '').strip().encode(), str(a.get('user', 'admin')).encode())
    ok_p = hmac.compare_digest(hash_password(str(pw_in or ''), a['salt']), a['hash'])
    if ok_u and ok_p:
        with FAILS_LOCK:
            FAILS.pop(ip, None)
        return True, ""

    with FAILS_LOCK:
        FAILS[ip] = (n + 1, time.time())
    return False, "Sai tên đăng nhập hoặc mật khẩu"


def act_password(d):
    old_pw = str(d.get('old', ''))
    new_pw = str(d.get('new', ''))
    new_user = str(d.get('user', '')).strip()
    if len(new_pw) < 4:
        return bad("Mật khẩu mới tối thiểu 4 ký tự")
    a = load_auth()
    if not hmac.compare_digest(hash_password(old_pw, a['salt']), a['hash']):
        return bad("Mật khẩu hiện tại không đúng")
    salt = secrets.token_hex(16)
    if new_user and len(new_user) <= 32:
        a['user'] = new_user
    a['salt'] = salt
    a['hash'] = hash_password(new_pw, salt)
    a['is_default_pw'] = False
    save_auth(a)
    return good("Đã cập nhật mật khẩu quản trị")


def act_first_run_done(d):
    a = load_auth()
    a['first_run_done'] = True
    save_auth(a)
    return good("Đã lưu trạng thái hướng dẫn")

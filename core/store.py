"""Lưu trữ JSON an toàn chống hỏng file khi rút điện đột ngột (atomic replace + fsync + .bak)."""

import hashlib
import json
import os
import secrets

from core.config import (
    AUTH_DB,
    DATA_DIR,
    DEFAULT_PASS,
    DEFAULT_USER,
    HOST_RE,
    LOCK,
    PROXY_DB,
    PTYPES,
    SETTINGS_DEF,
)

MAX_SLOTS = 2000


def valid_proxy(p):
    try:
        pt = int(p.get('port', 0))
    except Exception:
        return False
    return (
        str(p.get('type', '')).lower() in PTYPES
        and HOST_RE.match(str(p.get('ip', '')))
        and 1 <= pt <= 65535
    )


def write_private(path, text):
    parent = os.path.dirname(path) or '.'
    os.makedirs(parent, exist_ok=True)
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as f_cur:
                cur = f_cur.read()
            if cur.strip():
                bak = path + '.bak'
                bak_tmp = bak + '.tmp'
                fd_b = os.open(bak_tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd_b, 'w', encoding='utf-8') as fb:
                    fb.write(cur)
                    fb.flush()
                    os.fsync(fb.fileno())
                os.replace(bak_tmp, bak)
        except Exception:
            pass

    tmp = path + '.tmp'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    try:
        dir_fd = os.open(parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except Exception:
        pass


def _load_json_resilient(path):
    for idx, candidate in enumerate((path, path + '.bak')):
        try:
            with open(candidate, encoding='utf-8') as f:
                raw = f.read()
            if not raw.strip():
                continue
            obj = json.loads(raw)
            if isinstance(obj, dict):
                if idx == 1:
                    try:
                        write_private(path, json.dumps(obj))
                    except Exception:
                        pass
                return obj
        except Exception:
            continue
    return {}


def hash_password(pw, salt):
    return hashlib.pbkdf2_hmac('sha256', pw.encode(), bytes.fromhex(salt), 100000).hex()


def load_auth():
    """Đọc tài khoản quản trị cục bộ. Nếu mới cài lần đầu, tự khởi tạo mặc định admin / admin."""
    with LOCK:
        a = _load_json_resilient(AUTH_DB)
        if not a.get('hash') or not a.get('salt'):
            salt = secrets.token_hex(16)
            a = {
                "user": DEFAULT_USER,
                "salt": salt,
                "hash": hash_password(DEFAULT_PASS, salt),
                "secret": secrets.token_hex(32),
                "is_default_pw": True,
                "first_run_done": False,
            }
            try:
                save_auth(a)
            except Exception:
                pass
        a.setdefault('user', DEFAULT_USER)
        a.setdefault('is_default_pw', False)
        a.setdefault('first_run_done', False)
        return a


def save_auth(a):
    with LOCK:
        write_private(AUTH_DB, json.dumps(a))


def boot_secret():
    a = load_auth()
    if a.get('secret'):
        return a['secret']
    p = os.path.join(DATA_DIR, 'secret.key')
    try:
        with open(p, encoding='utf-8') as f:
            k = f.read().strip()
        if len(k) >= 32:
            return k
    except Exception:
        pass
    k = secrets.token_hex(32)
    try:
        write_private(p, k)
    except Exception:
        pass
    return k


def _ensure_port_slots(data):
    slots = data.get('port_slots')
    if not isinstance(slots, dict):
        slots = {}
        data['port_slots'] = slots
    valid_ids = {p['id'] for p in data['proxies']}
    changed = False
    for pid in list(slots.keys()):
        val = slots[pid]
        if pid not in valid_ids or not isinstance(val, int) or not (0 <= val < MAX_SLOTS):
            slots.pop(pid, None)
            changed = True
    used = set()
    for pid in list(slots.keys()):
        s = slots[pid]
        if s in used:
            slots.pop(pid, None)
            changed = True
        else:
            used.add(s)
    for p in data['proxies']:
        pid = p['id']
        if pid not in slots:
            slot = 0
            while slot in used:
                slot += 1
            slots[pid] = slot
            used.add(slot)
            changed = True
    return changed


def load_proxy_data():
    with LOCK:
        d = _load_json_resilient(PROXY_DB)
        existed = os.path.exists(PROXY_DB) and bool(d)
        for k, v in (
            ("proxies", []),
            ("subs", []),
            ("rules", {}),
            ("wifi_proxies", {}),
            ("blocked", []),
            ("settings", {}),
            ("devices", {}),
            ("port_slots", {}),
        ):
            d.setdefault(k, v)
        for k, v in SETTINGS_DEF.items():
            d['settings'].setdefault(k, v if not isinstance(v, list) else list(v))
        # Nâng cấp một lần từ bản cũ (v15.2.0 mặc định udp_mode='direct') sang 'tproxy' để hỗ trợ DMSS & UltraViewer
        migrated = False
        if not d['settings'].get('udp_tproxy_migrated'):
            if d['settings'].get('udp_mode') == 'direct':
                d['settings']['udp_mode'] = 'tproxy'
            d['settings']['udp_tproxy_migrated'] = True
            migrated = True
        if (_ensure_port_slots(d) or migrated) and existed:
            try:
                write_private(PROXY_DB, json.dumps(d))
            except Exception:
                pass
        return d


def save_proxy_data(d):
    with LOCK:
        _ensure_port_slots(d)
        write_private(PROXY_DB, json.dumps(d))


def get_proxy_ports(data=None):
    if data is None:
        data = load_proxy_data()
    slots = data.get('port_slots') or {}
    pm = {}
    for idx, p in enumerate(data.get('proxies', [])):
        slot = slots.get(p['id'], idx)
        pm[p['id']] = {
            "web": 10000 + slot * 2,
            "dns": 10001 + slot * 2,
            "udp": 20000 + slot,
            "http": 30000 + slot,
            "slot": slot,
        }
    return pm

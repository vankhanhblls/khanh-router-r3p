import hashlib
import json
import os
import re
import secrets

from core.config import (
    AUTH_DB,
    CIDR_RE,
    DATA_DIR,
    DOM_RE,
    HOST_RE,
    IP_RE,
    LOCK,
    MAC_RE,
    PROXY_DB,
    PTYPES,
    SETTINGS_DEF,
    TIME_RE,
)

MAX_SLOTS = 2000


def write_private(path, text):
    """Ghi file an toàn chống mất cấu hình khi rút điện đột ngột trên OpenWrt (jffs2/overlayfs):
    1) Sao lưu bản hợp lệ hiện tại sang `.bak` trước khi ghi đè.
    2) Ghi ra `.tmp`, gọi `flush()` + `os.fsync()` xuống flash trước khi `os.replace()` nguyên tử.
    """
    parent = os.path.dirname(path) or '.'
    os.makedirs(parent, exist_ok=True)
    # Giữ 1 bản dự phòng `.bak` của bản cấu hình hợp lệ gần nhất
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
    """Đọc file JSON có tự động khôi phục từ `.bak` nếu file chính bị rỗng/hỏng do mất điện đột ngột."""
    for idx, candidate in enumerate((path, path + '.bak')):
        try:
            with open(candidate, encoding='utf-8') as f:
                raw = f.read()
            if not raw.strip():
                continue
            obj = json.loads(raw)
            if isinstance(obj, dict):
                # Nếu phải khôi phục từ .bak -> ghi trả lại file chính ngay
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
    return hashlib.pbkdf2_hmac('sha256', pw.encode(), bytes.fromhex(salt), 120000).hex()


def load_auth():
    return _load_json_resilient(AUTH_DB)


def save_auth(a):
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
    """Đảm bảo mỗi proxy có 1 slot cổng CỐ ĐỊNH để xóa/thêm proxy khác không làm dịch cổng
    và không làm gián đoạn các thiết bị đang chạy trên proxy khác."""
    slots = data.get('port_slots')
    if not isinstance(slots, dict):
        slots = {}
        data['port_slots'] = slots

    valid_ids = {p['id'] for p in data['proxies']}
    changed = False

    # Dọn các slot của proxy đã bị xóa
    for pid in list(slots.keys()):
        val = slots[pid]
        if pid not in valid_ids or not isinstance(val, int) or not (0 <= val < MAX_SLOTS):
            slots.pop(pid, None)
            changed = True

    # Tránh trùng slot nếu file cũ bị lỗi
    used_slots = set()
    for pid in list(slots.keys()):
        s = slots[pid]
        if s in used_slots:
            slots.pop(pid, None)
            changed = True
        else:
            used_slots.add(s)

    # Cấp slot thấp nhất còn trống cho proxy mới
    for p in data['proxies']:
        pid = p['id']
        if pid not in slots:
            slot = 0
            while slot in used_slots:
                slot += 1
            slots[pid] = slot
            used_slots.add(slot)
            changed = True

    return changed


def load_proxy_data():
    with LOCK:
        d = _load_json_resilient(PROXY_DB)
        existed = os.path.exists(PROXY_DB) and bool(d)
        for k, v in (
            ("proxies", []),
            ("rules", {}),
            ("wifi_proxies", {}),
            ("blocked", []),
            ("forwards", []),
            ("subs", []),
            ("settings", {}),
            ("devices", {}),
            ("known", {}),
            ("known_seeded", False),
            ("vsched", {}),
            ("port_slots", {}),
            ("pppoe_multi", {}),
            ("proxy_server", {}),
        ):
            d.setdefault(k, v)
        d['settings'] = {**json.loads(json.dumps(SETTINGS_DEF)), **d['settings']}
        seen, fixed = set(), False
        for p in d['proxies']:
            base, n = str(p['id']), 0
            while p['id'] in seen:
                n += 1
                p['id'] = f"{base}_{n}"
                fixed = True
            seen.add(p['id'])
        if _ensure_port_slots(d):
            fixed = True
        if fixed and existed:
            write_private(PROXY_DB, json.dumps(d))
        return d


def save_proxy_data(data):
    with LOCK:
        _ensure_port_slots(data)
        write_private(PROXY_DB, json.dumps(data))


def get_proxy_ports(data=None):
    """Ánh xạ proxy_id -> cổng cố định (web, dns, udp) dựa trên slot bền vững."""
    d = data if data is not None else load_proxy_data()
    slots = d.get('port_slots') or {}
    out = {}
    for i, p in enumerate(d['proxies']):
        pid = p['id']
        slot = slots.get(pid, i)
        out[pid] = {
            'slot': slot,
            'web': 10000 + slot * 2,
            'dns': 10000 + slot * 2 + 1,
            'udp': 20000 + slot,
        }
    return out


def valid_proxy(x):
    return (
        x.get('type', '').lower() in PTYPES
        and bool(HOST_RE.match(str(x.get('ip', ''))))
        and str(x.get('port', '')).isdigit()
        and 0 < int(x['port']) < 65536
    )


def _clean_str(v, n=200):
    return re.sub(r'[\x00-\x1f<>]', '', str(v if v is not None else ''))[:n]


def sanitize_restore(d):
    """Chỉ nhận đúng cấu trúc & kiểu dữ liệu hợp lệ từ file sao lưu, loại bỏ mọi thứ lạ."""
    if not isinstance(d, dict) or not isinstance(d.get('proxies'), list):
        raise ValueError('bad')
    out = {}
    ps = []
    for p in d['proxies'][:2000]:
        if not isinstance(p, dict):
            continue
        try:
            p = {
                str(k)[:30]: (v if isinstance(v, (str, int, float, bool)) or v is None else _clean_str(v))
                for k, v in p.items()
            }
            p['type'] = str(p.get('type', '')).lower()
            p['ip'] = str(p.get('ip', ''))
            p['port'] = str(p.get('port', ''))
            if not valid_proxy(p) or not re.match(r'^[\w.-]{1,40}$', str(p.get('id', ''))):
                continue
            p['name'] = _clean_str(p.get('name', ''), 100)
            ps.append(p)
        except Exception:
            continue
    out['proxies'] = ps
    ids = {p['id'] for p in ps}
    rules = {}
    for mac, r in (d.get('rules') or {}).items() if isinstance(d.get('rules'), dict) else []:
        if MAC_RE.match(str(mac)) and isinstance(r, dict) and IP_RE.match(str(r.get('ip', ''))):
            pid = str(r.get('proxy_id', ''))
            rr = {
                "ip": r['ip'],
                "use_proxy": bool(r.get('use_proxy')) and pid in ids,
                "proxy_id": pid if pid in ids else '',
                "block_webrtc": bool(r.get('block_webrtc')),
            }
            for k in ('auto', 'rot_time', 'rot_dead'):
                if k in r:
                    rr[k] = bool(r[k])
            if 'rot_min' in r:
                try:
                    rr['rot_min'] = max(1, min(1440, int(r['rot_min'])))
                except Exception:
                    pass
            rules[str(mac).upper()] = rr
    out['rules'] = rules
    wp = {}
    for sn, v in (d.get('wifi_proxies') or {}).items() if isinstance(d.get('wifi_proxies'), dict) else []:
        if not (isinstance(sn, str) and CIDR_RE.match(sn)):
            continue
        if isinstance(v, str):
            wp[sn] = {"proxy_id": v if v in ids else '', "block_webrtc": False}
        elif isinstance(v, dict):
            wp[sn] = {
                "proxy_id": v.get('proxy_id') if v.get('proxy_id') in ids else '',
                "block_webrtc": bool(v.get('block_webrtc')),
            }
    out['wifi_proxies'] = wp
    out['blocked'] = (
        sorted({str(m).upper() for m in (d.get('blocked') or []) if MAC_RE.match(str(m))})
        if isinstance(d.get('blocked'), list)
        else []
    )
    fw = []
    for f in (d.get('forwards') or [])[:200] if isinstance(d.get('forwards'), list) else []:
        if (
            isinstance(f, dict)
            and IP_RE.match(str(f.get('ip', '')))
            and str(f.get('ext', '')).isdigit()
            and str(f.get('port', '')).isdigit()
            and f.get('proto') in ('tcp', 'udp', 'both')
        ):
            fw.append({
                "name": re.sub(r'[^\w .-]', '', str(f.get('name', '')))[:30] or 'rule',
                "proto": f['proto'],
                "ext": str(f['ext']),
                "ip": f['ip'],
                "port": str(f['port']),
            })
    out['forwards'] = fw
    subs = []
    for x in (d.get('subs') or [])[:100] if isinstance(d.get('subs'), list) else []:
        if isinstance(x, dict) and str(x.get('url', '')).startswith(('http://', 'https://')) and len(str(x['url'])) < 2000:
            try:
                lu = int(x.get('last_up') or 0)
            except Exception:
                lu = 0
            subs.append({"url": str(x['url']), "auto": bool(x.get('auto')), "last_up": lu})
    out['subs'] = subs
    st = json.loads(json.dumps(SETTINGS_DEF))
    src = d.get('settings') if isinstance(d.get('settings'), dict) else {}
    for k, dv in SETTINGS_DEF.items():
        if k in src and type(src[k]) is type(dv):
            st[k] = src[k] if not isinstance(dv, list) else [_clean_str(x) for x in src[k][:500]]
    st['block_domains'] = [x for x in st['block_domains'] if DOM_RE.match(x)]
    st['direct_domains'] = [x for x in st['direct_domains'] if DOM_RE.match(x)]
    st['direct_ips'] = [x for x in st['direct_ips'] if CIDR_RE.match(x)]
    st['direct_ports'] = re.sub(r'[^0-9,:]', '', str(st['direct_ports']))
    st['failover'] = [i for i in st['failover'] if i in ids]
    if st['global_proxy'] not in ids:
        st['global_proxy'], st['global_on'] = '', False
    if st['dns_mode'] not in ('exit', 'custom') or not IP_RE.match(str(st['dns_custom'])):
        st['dns_mode'], st['dns_custom'] = 'exit', '1.1.1.1'
    if st['udp_mode'] not in ('direct', 'tproxy', 'block'):
        st['udp_mode'] = 'direct'
    if st['new_dev_mode'] not in ('allow', 'block', 'proxy'):
        st['new_dev_mode'] = 'allow'
    if st['new_dev_fallback'] not in ('block', 'allow'):
        st['new_dev_fallback'] = 'block'
    if st['rotate_pool'] not in ('failover', 'all'):
        st['rotate_pool'] = 'failover'
    if st['rotate_scope'] not in ('all', 'global'):
        st['rotate_scope'] = 'all'
    st['new_dev_exempt'] = re.sub(r'[^\w,. -]', '', str(st['new_dev_exempt']))[:300]
    st['upd_url'] = ''
    out['settings'] = st
    dv = {}
    for mac, m in (d.get('devices') or {}).items() if isinstance(d.get('devices'), dict) else []:
        if not (MAC_RE.match(str(mac)) and isinstance(m, dict)):
            continue
        x = {}
        if m.get('alias'):
            x['alias'] = _clean_str(m['alias'], 40)
        if m.get('isolate'):
            x['isolate'] = True
        try:
            q = max(0, min(10000000, int(m.get('quota') or 0)))
        except Exception:
            q = 0
        if q:
            x['quota'] = q
        sc = m.get('sched')
        if isinstance(sc, dict) and TIME_RE.match(str(sc.get('start', ''))) and TIME_RE.match(str(sc.get('end', ''))):
            x['sched'] = {
                "on": bool(sc.get('on')),
                "days": sorted({int(i) for i in sc.get('days', []) if str(i).isdigit() and 0 <= int(i) <= 6}),
                "start": sc['start'],
                "end": sc['end'],
            }
        if x:
            dv[str(mac).upper()] = x
    out['devices'] = dv
    vs = {}
    for nid, sc in (d.get('vsched') or {}).items() if isinstance(d.get('vsched'), dict) else []:
        if str(nid).isdigit() and isinstance(sc, dict) and TIME_RE.match(str(sc.get('start', ''))) and TIME_RE.match(str(sc.get('end', ''))):
            vs[str(nid)] = {
                "on": bool(sc.get('on')),
                "days": sorted({int(i) for i in sc.get('days', []) if str(i).isdigit() and 0 <= int(i) <= 6}),
                "start": sc['start'],
                "end": sc['end'],
            }
    out['vsched'] = vs
    try:
        from network.pppoe_multi import normalize_pppoe_cfg
        from proxy.server_mgr import normalize_server_cfg
        out['pppoe_multi'] = normalize_pppoe_cfg(d.get('pppoe_multi')) if isinstance(d.get('pppoe_multi'), dict) else {}
        out['proxy_server'] = normalize_server_cfg(d.get('proxy_server')) if isinstance(d.get('proxy_server'), dict) else {}
    except Exception:
        out['pppoe_multi'] = {}
        out['proxy_server'] = {}
    out['known'] = {}
    out['known_seeded'] = False
    out['port_slots'] = {}
    _ensure_port_slots(out)
    return out

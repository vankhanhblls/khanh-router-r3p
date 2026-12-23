"""Chính sách thiết bị mới, sự kiện hệ thống và xoay Proxy tự động/thủ công.

Đã sửa lỗi logic:
- `rotate_apply` nay tôn trọng `rotate_scope` ('all' vs 'global'): khi xoay toàn cục với scope='all',
  xoay đúng cả thiết bị trong `rules`, `wifi_proxies` và `global_proxy` (trước đây `macs or ()` bị rỗng!).
- Khi xoay cho riêng 1 thiết bị (`glob=False`), gọi `apply_all(changed_macs=..., changed_ips=...)`
  để KHÔNG ảnh hưởng đến các thiết bị khác và KHÔNG xóa cache DNS của các proxy khác!
"""

import re
import threading
import time

from core.config import IP_RE, MAC_RE
from core.shell import bad, good, log
from core.store import load_proxy_data, save_proxy_data
from proxy.engine import apply_all, used_ids
from proxy.firewall import sync_extra
from proxy.parser import tcp_all

EVENTS = []
ROT = {"last": time.time(), "fails": {}, "lastmsg": "", "dchk": 0, "dev": {}}
ROT_LOCK = threading.Lock()


def ev(msg):
    EVENTS.append({"t": int(time.time()), "m": msg})
    del EVENTS[:-60]
    log("SỰ KIỆN:", msg)
    try:
        from network.usage import tg_send
        threading.Thread(target=tg_send, args=(msg,), daemon=True).start()
    except Exception:
        pass


def known_seed(d):
    """Lần đầu bật tính năng: mọi thiết bị đang có coi như 'đã biết'."""
    from network.system_info import all_seen_devices, get_leases

    k, now = d['known'], int(time.time())
    for mac in list(d['rules']) + list(d['devices']) + list(d['blocked']):
        if MAC_RE.match(mac):
            k.setdefault(mac.upper(), {"ts": now})
    for l in get_leases():
        m = (l.get('mac') or '').upper()
        if MAC_RE.match(m):
            k.setdefault(m, {"ts": now})
    for c in all_seen_devices():
        k.setdefault(c['mac'], {"ip": c['ip'], "name": c['name'], "ts": now})


def wifi_locked(d, ip):
    for sn, v in d.get('wifi_proxies', {}).items():
        pre = sn.split('.0/24')[0] + '.'
        if ip.startswith(pre) and (v if isinstance(v, str) else (v.get('proxy_id') or v.get('block_webrtc'))):
            return True
    return False


def proxy_busy(d):
    b, s = set(), d['settings']
    for r in d['rules'].values():
        if r.get('use_proxy') and r.get('proxy_id'):
            b.add(r['proxy_id'])
    for v in d['wifi_proxies'].values():
        pid = v if isinstance(v, str) else v.get('proxy_id')
        if pid:
            b.add(pid)
    if s.get('global_on') and s.get('global_proxy'):
        b.add(s['global_proxy'])
    return b


def pick_free_proxy(d):
    busy = proxy_busy(d)
    c = [p for p in d['proxies'] if p['id'] not in busy and p.get('status') != 'Die' and p.get('tcp', 0) != -1]
    if not c:
        return None
    c.sort(key=lambda p: p['tcp'] if isinstance(p.get('tcp'), int) and p['tcp'] >= 0 else 9999)
    return c[0]['id']


def _auto_block(d, mac):
    d['blocked'] = sorted(set(d['blocked']) | {mac})


def new_dev_scan():
    from network.system_info import all_seen_devices

    d = load_proxy_data()
    s = d['settings']
    if not d.get('known_seeded'):
        known_seed(d)
        d['known_seeded'] = True
        save_proxy_data(d)
        return
    seen = all_seen_devices()
    new = [c for c in seen if c['mac'] not in d['known']]
    if not new:
        # Giảm mài mòn flash: chỉ ghi cập nhật `seen` tối đa 1 lần / 3600 giây thay vì mỗi 60 giây!
        if time.time() - ROT.get('seen_t', 0) >= 3600:
            ROT['seen_t'] = time.time()
            now = int(time.time())
            changed_seen = False
            for c in seen:
                k = d['known'].get(c['mac'])
                if k is not None:
                    k['seen'] = now
                    if IP_RE.match(c['ip'] or ''):
                        k['ip'] = c['ip']
                    if c['name'] and c['name'] != 'Unknown':
                        k['name'] = c['name']
                    changed_seen = True
            if changed_seen:
                save_proxy_data(d)
        return
    mode, fb = s.get('new_dev_mode', 'allow'), s.get('new_dev_fallback', 'block')
    extra = False
    new_proxied_macs = set()
    new_proxied_ips = set()
    px = {p['id']: p for p in d['proxies']}
    for c in new:
        mac, ip = c['mac'], c['ip']
        d['known'][mac] = {"ip": ip, "name": c['name'], "ts": int(time.time())}
        who = f"{c['name']} ({ip} · {mac})"
        nm_l = (c['name'] or '').lower().replace(' ', '')
        kws = [x for x in re.split(r'[,\n]', str(s.get('new_dev_exempt', '')).lower().replace(' ', '')) if x]
        if mode != 'allow' and any(x in nm_l for x in kws):
            ev(f"Thiết bị mới {who}: tên giống camera / thiết bị loại trừ, giữ nguyên Mạng gốc")
            continue
        if mode == 'block':
            _auto_block(d, mac)
            extra = True
            ev(f"Thiết bị mới {who}: đã CHẶN mạng — vào trang Thiết bị để duyệt")
        elif mode == 'proxy':
            if wifi_locked(d, ip):
                ev(f"Thiết bị mới {who}: thuộc Wi-Fi ảo đã gán proxy, giữ nguyên theo Wi-Fi")
                continue
            pid = pick_free_proxy(d) if IP_RE.match(ip or '') else None
            if pid:
                d['rules'][mac] = {"ip": ip, "use_proxy": True, "proxy_id": pid, "block_webrtc": False, "auto": True}
                new_proxied_macs.add(mac)
                if IP_RE.match(ip or ''):
                    new_proxied_ips.add(ip)
                ev(f"Thiết bị mới {who}: tự gán proxy {px[pid]['name']}")
            elif fb == 'block':
                _auto_block(d, mac)
                extra = True
                ev(f"Thiết bị mới {who}: hết proxy trống nên đã CHẶN mạng")
            else:
                ev(f"Thiết bị mới {who}: hết proxy trống, cho đi Mạng gốc")
        else:
            ev(f"Thiết bị mới kết nối: {who}")
    save_proxy_data(d)
    if new_proxied_macs:
        apply_all(changed_macs=new_proxied_macs, changed_ips=new_proxied_ips, include_extra=extra)
    elif extra:
        sync_extra()


def rot_pool(d, alive_only=True):
    s = d['settings']
    px = {p['id']: p for p in d['proxies']}
    fo = [i for i in s.get('failover', []) if i in px]
    ids = fo if (s.get('rotate_pool', 'failover') == 'failover' and fo) else [p['id'] for p in d['proxies']]
    if not alive_only:
        return ids
    return [i for i in ids if px[i].get('status') != 'Die' and px[i].get('tcp', 0) != -1]


def rotate_apply(d, dead=None, macs=None, glob=True):
    """Đổi proxy đang gán sang server kế tiếp trong danh sách xoay.
    Trả về: (count, msg, changed_macs, changed_ips, changed_subnets, global_changed)
    """
    s = d['settings']
    px = {p['id']: p for p in d['proxies']}
    pool = rot_pool(d)
    if not pool:
        return 0, "không còn server nào sống trong danh sách xoay", set(), set(), set(), False

    taken, done, busy = set(), [], proxy_busy(d)
    changed_macs, changed_ips, changed_subs = set(), set(), set()
    global_changed = False

    def pick(cur):
        order = (pool[pool.index(cur) + 1:] + pool[:pool.index(cur)]) if cur in pool else list(pool)
        for i in order:
            if i != cur and i not in taken and i not in busy:
                return i
        for i in order:
            if i != cur and i not in taken:
                return i
        for i in order:
            if i != cur:
                return i
        return None

    def want(cur):
        return bool(cur) and (dead is None or cur in dead)

    gp = s.get('global_proxy')
    if glob and s.get('global_on') and want(gp):
        n = pick(gp)
        if n:
            s['global_proxy'] = n
            taken.add(n)
            global_changed = True
            done.append(f"toàn mạng → {px[n]['name']}")

    scope_all = s.get('rotate_scope', 'all') == 'all'
    if macs is not None:
        target_macs = list(macs)
    elif glob and scope_all:
        target_macs = list(d['rules'].keys())
    else:
        target_macs = []

    nd = nw = 0
    for mac in target_macs:
        r = d['rules'].get(mac) or {}
        cur = r.get('proxy_id')
        if r.get('use_proxy') and want(cur):
            n = pick(cur)
            if n:
                r['proxy_id'] = n
                taken.add(n)
                nd += 1
                changed_macs.add(mac.upper())
                if IP_RE.match(r.get('ip') or ''):
                    changed_ips.add(r['ip'])

    if glob and scope_all:
        for sn, cfg in list(d['wifi_proxies'].items()):
            cur = cfg if isinstance(cfg, str) else cfg.get('proxy_id')
            if want(cur):
                n = pick(cur)
                if n:
                    if isinstance(cfg, str):
                        d['wifi_proxies'][sn] = n
                    else:
                        cfg['proxy_id'] = n
                    taken.add(n)
                    nw += 1
                    changed_subs.add(sn)

    if nd:
        done.append(f"{nd} thiết bị")
    if nw:
        done.append(f"{nw} Wi-Fi ảo")
    if not done:
        return 0, "không có gì để đổi", set(), set(), set(), False
    return len(done), '; '.join(done), changed_macs, changed_ips, changed_subs, global_changed


def do_rotate(reason, dead=None, macs=None, glob=True):
    with ROT_LOCK:
        try:
            d = load_proxy_data()
            ids = set(rot_pool(d, False))
            if ids:
                d = tcp_all(ids)
            n, msg, c_macs, c_ips, c_subs, c_glob = rotate_apply(d, dead, macs, glob)
            if n:
                save_proxy_data(d)
                apply_all(
                    changed_macs=c_macs,
                    changed_ips=c_ips,
                    changed_subnets=c_subs,
                    guard_global=c_glob,
                    include_extra=False,
                )
                ev(f"Xoay proxy ({reason}): {msg}")
            return n, msg
        finally:
            if glob:
                ROT['last'] = time.time()


def rot_info():
    d = load_proxy_data()
    s = d['settings']
    nxt = None
    if s.get('rotate_time_on'):
        try:
            gap = max(1, int(s.get('rotate_min', 30))) * 60
        except Exception:
            gap = 1800
        nxt = max(0, int(gap - (time.time() - ROT['last'])))
    dn, now = {}, time.time()
    for mac, r in d['rules'].items():
        if r.get('use_proxy') and r.get('rot_time'):
            try:
                g = max(1, int(r.get('rot_min', 30))) * 60
            except Exception:
                g = 1800
            dn[mac] = max(0, int(g - (now - ROT['dev'].get(mac, now))))
    return {"last": int(ROT['last']), "next": nxt, "dev_next": dn}


def act_policy_save(d):
    pd = load_proxy_data()
    s = pd['settings']
    bl = lambda k: bool(d[k]) if k in d else bool(s.get(k))
    nm = d.get('new_dev_mode', s.get('new_dev_mode', 'allow'))
    nf = d.get('new_dev_fallback', s.get('new_dev_fallback', 'block'))
    rp = d.get('rotate_pool', s.get('rotate_pool', 'failover'))
    rs = d.get('rotate_scope', s.get('rotate_scope', 'all'))
    if nm not in ('allow', 'block', 'proxy') or nf not in ('block', 'allow'):
        return bad("Chế độ thiết bị mới không hợp lệ")
    if rp not in ('failover', 'all') or rs not in ('all', 'global'):
        return bad("Tùy chọn xoay proxy không hợp lệ")
    if nm == 'proxy' and not pd['proxies']:
        return bad("Chưa có proxy nào để tự gán cho thiết bị mới")
    try:
        rm = max(1, min(1440, int(d.get('rotate_min') or s.get('rotate_min') or 30)))
    except Exception:
        rm = 30
    ex = re.sub(r'[^\w,. -]', '', str(d.get('new_dev_exempt', s.get('new_dev_exempt', ''))))[:300]
    webrtc_changed = bl('webrtc_all') != bool(s.get('webrtc_all'))
    s.update(
        new_dev_exempt=ex, new_dev_mode=nm, new_dev_fallback=nf,
        rotate_time_on=bl('rotate_time_on'), rotate_min=rm,
        rotate_dead_on=bl('rotate_dead_on'), rotate_pool=rp, rotate_scope=rs,
        webrtc_all=bl('webrtc_all'),
    )
    save_proxy_data(pd)
    ROT['last'] = time.time()
    ROT['fails'].clear()
    ROT['lastmsg'] = ''
    if webrtc_changed:
        threading.Thread(target=lambda: apply_all(include_extra=False), daemon=True).start()
    return good("Đã lưu chính sách thiết bị mới & xoay proxy")


def act_rotate_now(d):
    n, msg = do_rotate("thủ công")
    return good(f"Đã xoay: {msg}") if n else bad(f"Không xoay được: {msg}")


def act_dev_rot(d):
    mac = str(d.get('mac', '')).upper()
    pd = load_proxy_data()
    r = pd['rules'].get(mac)
    if not r or not r.get('use_proxy'):
        return bad("Thiết bị chưa gán proxy: hãy chọn 'Qua proxy' và bấm Áp dụng trước")
    try:
        rm = max(1, min(1440, int(d.get('rot_min') or 30)))
    except Exception:
        rm = 30
    r.update(rot_time=bool(d.get('rot_time')), rot_min=rm, rot_dead=bool(d.get('rot_dead')))
    save_proxy_data(pd)
    ROT['dev'][mac] = time.time()
    return good("Đã lưu cài đặt xoay proxy riêng cho thiết bị")


def act_dev_rot_now(d):
    mac = str(d.get('mac', '')).upper()
    n, msg = do_rotate("thủ công (thiết bị)", macs={mac}, glob=False)
    if n:
        ROT['dev'][mac] = time.time()
    return good(f"Đã xoay: {msg}") if n else bad(f"Không xoay được: {msg}")

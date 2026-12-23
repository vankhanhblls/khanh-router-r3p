import json
import os
import threading
import time
import urllib.parse
import urllib.request

from core.config import TG_CHAT, TG_TOK, USAGE_DB
from core.license import device_id
from core.shell import bad, good, run
from core.store import load_proxy_data, save_proxy_data
from network.system_info import all_seen_devices
from proxy.firewall import ACCT, QUOTA_ACTIVE
from proxy.parser import proxy_session
from proxy.rotation import ev

USG = {"prev": {}, "pend": {}, "flush": 0}
USG_LOCK = threading.Lock()
QUOTA_SEEN = set()


def usage_load():
    try:
        with open(USAGE_DB) as f:
            return json.load(f)
    except Exception:
        return {}


def usage_tick():
    """Cộng dồn dung lượng từng thiết bị (theo MAC) vào file theo ngày, giữ 35 ngày."""
    ip2mac = {c['ip']: c['mac'] for c in all_seen_devices()}
    with USG_LOCK:
        for ip, x in list(ACCT['d'].items()):
            rx, tx = x[0], x[1]
            pr = USG['prev'].get(ip)
            USG['prev'][ip] = (rx, tx)
            if pr is None:
                continue
            drx = rx - pr[0] if rx >= pr[0] else rx
            dtx = tx - pr[1] if tx >= pr[1] else tx
            mac = ip2mac.get(ip)
            if mac and (drx or dtx):
                a = USG['pend'].setdefault(mac, [0, 0])
                a[0] += drx
                a[1] += dtx
        if time.time() - USG['flush'] < 600 or not USG['pend']:
            return
        data = usage_load()
        dd = data.setdefault(time.strftime('%Y-%m-%d'), {})
        for mac, (a, b) in USG['pend'].items():
            o = dd.setdefault(mac, [0, 0])
            o[0] += a
            o[1] += b
        USG['pend'].clear()
        USG['flush'] = time.time()
        for k in sorted(data)[:-35]:
            data.pop(k, None)
        tmp = USAGE_DB + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, USAGE_DB)


def quota_compute(d):
    lim = {m: int(v.get('quota') or 0) for m, v in d.get('devices', {}).items() if int(v.get('quota') or 0) > 0}
    if not lim:
        return set()
    today = time.strftime('%Y-%m-%d')
    day = dict(usage_load().get(today, {}))
    with USG_LOCK:
        for m, v in USG['pend'].items():
            o = day.get(m, [0, 0])
            day[m] = [o[0] + v[0], o[1] + v[1]]
    act = {m for m, q in lim.items() if sum(day.get(m, [0, 0])) >= q * 1048576}
    for m in act - QUOTA_ACTIVE:
        if m not in QUOTA_SEEN:
            QUOTA_SEEN.add(m)
            ev(f"Thiết bị {m} đã dùng hết hạn mức {lim[m]} MB hôm nay, tạm chặn mạng tới 0h")
    if not act:
        QUOTA_SEEN.clear()
    return act


def act_usage(d):
    data = usage_load()
    try:
        n = max(1, min(35, int(d.get('days') or 7)))
    except Exception:
        n = 7
    days, today = sorted(data)[-n:], time.strftime('%Y-%m-%d')
    with USG_LOCK:
        pend = {m: list(v) for m, v in USG['pend'].items()}
    if today not in days:
        days.append(today)
    daily, dev = {}, {}
    for day in days:
        dd = dict(data.get(day, {}))
        if day == today:
            for m, v in pend.items():
                o = dd.get(m, [0, 0])
                dd[m] = [o[0] + v[0], o[1] + v[1]]
        tot = [0, 0]
        for mac, (a, b) in dd.items():
            tot[0] += a
            tot[1] += b
            x = dev.setdefault(mac, {"rx": 0, "tx": 0, "trx": 0, "ttx": 0})
            x["rx"] += a
            x["tx"] += b
            if day == today:
                x["trx"], x["ttx"] = a, b
        daily[day] = tot
    return {"ok": True, "days": days, "daily": daily, "dev": dev, "today": today}


def act_speedtest(d):
    from proxy.smart_egress import probe_best_egress_proxy, wan_direct_healthy

    pid = str(d.get('proxy_id') or '')
    args, done = [], (lambda: None)
    via = 'Trực tiếp'
    if pid:
        p = next((x for x in load_proxy_data()['proxies'] if x['id'] == pid), None)
        if not p:
            return bad("Không tìm thấy proxy")
        args, done = proxy_session(p)
        via = f"Proxy/VPN: {p.get('name', p['id'])}"
    elif not wan_direct_healthy():
        winner, _, _ = probe_best_egress_proxy(max_test=6)
        if winner:
            args, done = proxy_session(winner)
            via = f"Tự động qua Proxy/VPN: {winner.get('name', winner['id'])}"
    try:
        out = run(
            ['curl', '-s', '-o', '/dev/null', '-m', '25', '-w', '%{speed_download} %{time_total} %{size_download}', *args,
             'https://speed.cloudflare.com/__down?bytes=25000000'],
            32,
        )
    finally:
        done()
    try:
        sp, tm, sz = [float(x) for x in out.split()[-3:]]
    except Exception:
        return bad("Không đo được (kiểm tra Internet / proxy)")
    if sz < 200000:
        return bad("Tải thử quá ít dữ liệu, kết nối đang lỗi hoặc quá chậm")
    return {
        "ok": True,
        "out": f"Đường đo: {via}\nTốc độ tải xuống: {sp * 8 / 1e6:.1f} Mbps\nĐã tải: {sz / 1e6:.1f} MB trong {tm:.1f} giây",
        "msg": f"Đo xong ({via})",
    }


def tg_send(text, token='', chat='', force=False):
    """Gửi tin Telegram qua Smart Egress Router (mất mạng chính -> tự dò toàn bộ Proxy/VPN sống)."""
    try:
        from proxy.smart_egress import smart_post_form

        d = load_proxy_data()
        s = d['settings']
        token, chat = token or s.get('tg_token', ''), str(chat or s.get('tg_chat', ''))
        if not (force or s.get('tg_on')):
            return False
        if not (TG_TOK.match(token) and TG_CHAT.match(chat)):
            return False
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        data, _ = smart_post_form(url, {"chat_id": chat, "text": f"[{device_id()}] {text}"})
        return b'"ok":true' in data or b'"ok": true' in data
    except Exception:
        return False


def act_tg_save(d):
    tok, chat, on = str(d.get('token', '')).strip(), str(d.get('chat', '')).strip(), bool(d.get('on'))
    if (tok and not TG_TOK.match(tok)) or (chat and not TG_CHAT.match(chat)):
        return bad("Token hoặc Chat ID không hợp lệ")
    if on and not (tok and chat):
        return bad("Hãy nhập đủ Token và Chat ID")
    pd = load_proxy_data()
    pd['settings'].update(tg_on=on, tg_token=tok, tg_chat=chat)
    save_proxy_data(pd)
    return good("Đã lưu cấu hình Telegram")


def act_tg_test(d):
    ok = tg_send("Tin nhắn thử từ Khanh Router", str(d.get('token', '')).strip(), str(d.get('chat', '')).strip(), force=True)
    return good("Đã gửi tin thử, hãy kiểm tra Telegram") if ok else bad("Không gửi được: kiểm tra Token / Chat ID / kết nối mạng")

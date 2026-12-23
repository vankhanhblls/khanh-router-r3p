import json
import random
import re
import time

from core.config import HT_RE, MAC_RE, RADIOS, TIME_RE, TXP_PRESETS
from core.shell import bad, good, later, run, run_cmd, uci, uci_dump
from core.store import load_proxy_data, save_proxy_data
from network.system_info import generate_mac, get_connected_devices, lan_net
from proxy.engine import apply_all, reapply_later
from proxy.firewall import _hm, router_now
from proxy.rotation import ev

VS_STATE = {}


def fw_add_wwan():
    out = uci('show', 'firewall')
    m = re.search(r"^firewall\.(\S+?)\.name='wan'", out, re.M)
    if not m:
        return False
    sec = m.group(1)
    existing = set(uci('get', f'firewall.{sec}.network').split())
    changed = False
    for iface in ('wwan', 'wwan_4'):
        if iface not in existing:
            uci('add_list', f'firewall.{sec}.network={iface}')
            changed = True
    if changed:
        uci('commit', 'firewall')
    return changed


def get_virtual_wifis():
    v_wifis = []
    try:
        wl, nw = uci_dump('wireless'), uci_dump('network')
        for name, o in wl.items():
            if o.get('.type') != 'wifi-iface' or not name.startswith('vwifi'):
                continue
            nid = name[5:]
            if not nid.isdigit():
                continue
            n = nw.get(f"vlan{nid}", {})
            r2g = _radio_for_band('2g')
            v_wifis.append({
                "id": nid,
                "ssid": o.get('ssid', ''),
                "key": o.get('key', ''),
                "enc": o.get('encryption', 'psk2'),
                "ip": n.get('ipaddr', ''),
                "band": '2g' if o.get('device') == r2g else '5g',
                "hidden": o.get('hidden') == '1',
                "disabled": o.get('disabled') == '1',
                "isolate": o.get('isolate') == '1',
                "maxassoc": o.get('maxassoc', ''),
                "pmf": o.get('ieee80211w', ''),
                "dtim": o.get('dtim_period', ''),
                "wmm": o.get('wmm') != '0',
                "macfilter": o.get('macfilter', ''),
                "maclist": [x for x in str(o.get('maclist', '')).split("' '") if x],
            })
    except Exception:
        pass
    return v_wifis


def radio_info():
    out, wl = [], uci_dump('wireless')
    for r in RADIOS:
        o = wl.get(r)
        if not o or o.get('.type') != 'wifi-device':
            continue
        band = o.get('band') or ('2g' if r == 'radio0' else '5g')
        out.append({
            "id": r, "band": band, "channel": o.get('channel', 'auto'), "htmode": o.get('htmode', ''),
            "txpower": o.get('txpower', ''), "country": o.get('country', ''), "disabled": o.get('disabled') == '1',
            "beacon": o.get('beacon_int', ''), "noscan": o.get('noscan') == '1', "legacy": o.get('legacy_rates') == '1',
        })
    return out


def vwifi_adv(wf, enc, d):
    if 'pmf' in d:
        v = str(d.get('pmf', ''))
        if enc == 'none' or v == '':
            uci('delete', f'wireless.{wf}.ieee80211w')
        elif v in ('0', '1', '2') and not (enc == 'sae' and v == '0'):
            uci('set', f'wireless.{wf}.ieee80211w={v}')
    if 'dtim' in d:
        try:
            dt = int(d.get('dtim') or 0)
        except Exception:
            dt = 0
        uci('set', f'wireless.{wf}.dtim_period={dt}') if 1 <= dt <= 255 else uci('delete', f'wireless.{wf}.dtim_period')
    if 'wmm' in d:
        uci('delete', f'wireless.{wf}.wmm') if d.get('wmm') else uci('set', f'wireless.{wf}.wmm=0')
    if 'macfilter' in d:
        mf = str(d.get('macfilter', ''))
        macs = sorted({x.strip().upper() for x in re.split(r'[\s,;]+', str(d.get('maclist', ''))) if MAC_RE.match(x.strip())})
        uci('delete', f'wireless.{wf}.maclist')
        uci('delete', f'wireless.{wf}.macfilter')
        if mf in ('allow', 'deny') and (macs or mf == 'deny'):
            uci('set', f'wireless.{wf}.macfilter={mf}')
            for m in macs:
                uci('add_list', f'wireless.{wf}.maclist={m}')


def sched_hit(sc, wd, mins):
    try:
        s, e = _hm(sc['start']), _hm(sc['end'])
    except Exception:
        return False
    days = {int(x) for x in sc.get('days', []) if str(x).isdigit()}
    if s < e:
        return wd in days and s <= mins < e
    return (wd in days and mins >= s) or (((wd - 1) % 7) in days and mins < e)


def vwifi_sched_save(nid, d):
    if 'sched' not in d:
        return None
    sc = d['sched'] or {}
    on = bool(sc.get('on'))
    days = sorted({int(x) for x in sc.get('days', []) if str(x).isdigit() and 0 <= int(x) <= 6})
    st, en = str(sc.get('start', '23:00')), str(sc.get('end', '06:00'))
    if not (TIME_RE.match(st) and TIME_RE.match(en)):
        return bad("Giờ không hợp lệ (HH:MM)")
    if on and (not days or st == en):
        return bad("Hãy chọn ít nhất 1 ngày và giờ bắt đầu khác giờ kết thúc")
    pd = load_proxy_data()
    if on:
        pd['vsched'][nid] = {"on": True, "days": days, "start": st, "end": en}
    else:
        pd['vsched'].pop(nid, None)
    save_proxy_data(pd)
    VS_STATE.pop(nid, None)
    return None


def vsched_tick():
    d = load_proxy_data()
    changed, wd, mins, names = False, None, None, []
    for nid, sc in list(d.get('vsched', {}).items()):
        if not sc.get('on') or not str(nid).isdigit():
            VS_STATE.pop(nid, None)
            continue
        wf = f'vwifi{nid}'
        if uci('get', f'wireless.{wf}') != 'wifi-iface':
            continue
        if wd is None:
            wd, mins = router_now()
        hit = sched_hit(sc, wd, mins)
        if VS_STATE.get(nid) == hit:
            continue
        VS_STATE[nid] = hit
        if (uci('get', f'wireless.{wf}.disabled') == '1') != hit:
            uci('set', f'wireless.{wf}.disabled=1') if hit else uci('delete', f'wireless.{wf}.disabled')
            changed = True
            names.append(f"{uci('get', f'wireless.{wf}.ssid')} → {'tắt' if hit else 'bật'}")
    if changed:
        uci('commit', 'wireless')
        later("wifi reload", 1)
        ev("Lịch Wi-Fi ảo: " + '; '.join(names))


def wifi_ifaces():
    out = []
    try:
        st = json.loads(run_cmd("ubus call network.wireless status"))
        for rn, r in st.items():
            for i in r.get('interfaces', []):
                c = i.get('config', {})
                if i.get('ifname') and c.get('mode', 'ap') == 'ap':
                    out.append({"ifname": i['ifname'], "section": i.get('section', ''), "ssid": c.get('ssid', ''), "radio": rn})
    except Exception:
        pass
    return out


def main_wifi_list():
    wl = uci_dump('wireless')
    return [n for n in ('default_radio0', 'default_radio1') if wl.get(n, {}).get('.type') == 'wifi-iface']


def get_wifi_wan():
    try:
        for n, o in uci_dump('wireless').items():
            if o.get('.type') == 'wifi-iface' and o.get('network') == 'wwan':
                return {
                    "id": n,
                    "ssid": o.get('ssid', ''),
                    "disabled": o.get('disabled') == '1',
                    "open": o.get('encryption', 'none') == 'none',
                    "device": o.get('device', ''),
                }
    except Exception:
        pass
    return None


def _radio_for_band(band):
    """Tự xác định đúng UCI radio (radio0/radio1) ứng với băng tần 2g/5g (không đoán mò cứng)."""
    want = '5g' if str(band).lower() == '5g' else '2g'
    wl = uci_dump('wireless')
    found = []
    for r in RADIOS:
        o = wl.get(r)
        if not o or o.get('.type') != 'wifi-device':
            continue
        found.append(r)
        b = str(o.get('band', '')).lower()
        hw = str(o.get('hwmode', '')).lower()
        if want == '5g' and (b == '5g' or hw in ('11a', 'a') or str(o.get('channel', '')).isdigit() and int(o.get('channel')) > 14):
            return r
        if want == '2g' and (b == '2g' or hw in ('11g', '11b', 'g', 'b')):
            return r
    if want == '5g':
        return 'radio1' if 'radio1' in found else (found[0] if found else 'radio1')
    return 'radio0' if 'radio0' in found else (found[0] if found else 'radio0')


def _ifaces_for_radio(radio):
    """Lấy danh sách tên giao diện Linux thực (vd wlan0, wlan1, phy0-ap0) thuộc một radio."""
    out = []
    try:
        st = json.loads(run_cmd("ubus call network.wireless status") or '{}')
        r = st.get(radio) or {}
        for i in r.get('interfaces', []):
            ifn = i.get('ifname')
            if ifn and re.match(r'^[\w.-]{1,15}$', ifn) and ifn not in out:
                out.append(ifn)
    except Exception:
        pass
    # Fallback đọc trực tiếp từ /sys/class/net (kể cả khi ubus chưa có)
    idx = radio[-1] if radio and radio[-1].isdigit() else ''
    try:
        import glob
        import os
        for p in sorted(glob.glob('/sys/class/net/*/phy80211/name')):
            ifn = p.split('/')[-3]
            try:
                phy = open(p).read().strip()
            except Exception:
                phy = ''
            if idx and phy == f'phy{idx}' and ifn not in out:
                out.append(ifn)
        if not out and idx:
            cand = f'wlan{idx}'
            if os.path.exists(f'/sys/class/net/{cand}'):
                out.append(cand)
    except Exception:
        pass
    return out


def _parse_iwinfo_scan(text):
    """Phân tích đầu ra lệnh `iwinfo <dev> scan` thành danh sách AP chuẩn."""
    aps = []
    cur = None
    for raw in (text or '').splitlines():
        line = raw.strip()
        if line.startswith('Cell '):
            if cur and cur.get('ssid'):
                aps.append(cur)
            cur = {"ssid": "", "signal": -100, "channel": None, "enc": False}
            continue
        if cur is None:
            continue
        m = re.search(r'ESSID:\s*"(.*)"', line)
        if m:
            cur['ssid'] = m.group(1)
            continue
        m = re.search(r'Channel:\s*(\d+)', line)
        if m:
            cur['channel'] = int(m.group(1))
        m = re.search(r'Signal:\s*(-?\d+)\s*dBm', line)
        if m:
            cur['signal'] = int(m.group(1))
        if line.startswith('Encryption:'):
            enc_v = line.split(':', 1)[1].strip().lower()
            cur['enc'] = bool(enc_v and enc_v != 'none' and 'unknown' not in enc_v)
    if cur and cur.get('ssid'):
        aps.append(cur)
    return aps


def _parse_iw_scan(text):
    """Phân tích đầu ra lệnh `iw dev <dev> scan` thành danh sách AP chuẩn."""
    aps = []
    cur = None
    for raw in (text or '').splitlines():
        if raw.startswith('BSS '):
            if cur and cur.get('ssid'):
                aps.append(cur)
            cur = {"ssid": "", "signal": -100, "channel": None, "enc": False}
            continue
        if cur is None:
            continue
        s = raw.strip()
        if s.startswith('SSID:'):
            cur['ssid'] = s.split(':', 1)[1].strip()
        elif s.startswith('signal:'):
            m = re.search(r'(-?\d+(?:\.\d+)?)', s)
            if m:
                cur['signal'] = int(float(m.group(1)))
        elif 'DS Parameter set: channel' in s:
            m = re.search(r'channel\s+(\d+)', s)
            if m:
                cur['channel'] = int(m.group(1))
        elif s.startswith('freq:') and not cur['channel']:
            m = re.search(r'freq:\s*(\d+)', s)
            if m:
                f = int(m.group(1))
                if 2412 <= f <= 2484:
                    cur['channel'] = 14 if f == 2484 else (f - 2407) // 5
                elif 5180 <= f <= 5885:
                    cur['channel'] = (f - 5000) // 5
        elif s.startswith(('RSN:', 'WPA:')) or ('Privacy' in s and s.startswith('capability:')):
            cur['enc'] = True
    if cur and cur.get('ssid'):
        aps.append(cur)
    return aps


def _scan_aps_raw(radio):
    """Quét sóng Wi-Fi theo 3 tầng dự phòng:
    1. `ubus call iwinfo scan` (thử ifname thực rồi tới tên radio)
    2. `iwinfo <ifname> scan` (chạy trực tiếp không cần rpcd-mod-iwinfo)
    3. `iw dev <ifname> scan` (tự bật link interface nếu đang down)
    """
    ifaces = _ifaces_for_radio(radio)
    targets = list(ifaces) + ([radio] if radio not in ifaces else [])

    # Tầng 1: ubus iwinfo
    for tgt in targets:
        raw = run_cmd(f"ubus call iwinfo scan '{{\"device\":\"{tgt}\"}}'")
        if not raw:
            continue
        try:
            res = json.loads(raw)
            rows = res.get('results')
            if isinstance(rows, list) and rows:
                out = []
                for ap in rows:
                    enc = ap.get('encryption') or {}
                    out.append({
                        "ssid": str(ap.get('ssid') or ''),
                        "signal": int(ap['signal']) if isinstance(ap.get('signal'), (int, float)) else -100,
                        "channel": ap.get('channel'),
                        "enc": bool(enc.get('enabled')) if isinstance(enc, dict) else bool(enc),
                    })
                return out, ''
        except Exception:
            pass

    # Tầng 2: iwinfo CLI
    for tgt in targets:
        raw = run_cmd(f"iwinfo {tgt} scan 2>/dev/null")
        if raw and 'Cell ' in raw:
            parsed = _parse_iwinfo_scan(raw)
            if parsed:
                return parsed, ''

    # Tầng 3: iw dev <ifname> scan
    scan_ifaces = ifaces or [f"wlan{radio[-1]}" if radio[-1].isdigit() else "wlan0"]
    for ifn in scan_ifaces:
        run_cmd(f"ip link set {ifn} up 2>/dev/null")
        raw = run_cmd(f"iw dev {ifn} scan 2>/dev/null")
        if not raw or 'BSS ' not in raw:
            raw = run_cmd(f"iw dev {ifn} scan ap-force 2>/dev/null")
        if raw and 'BSS ' in raw:
            parsed = _parse_iw_scan(raw)
            if parsed:
                return parsed, ''

    return [], 'Không tìm thấy sóng Wi-Fi xung quanh (hãy thử quét lại hoặc đổi băng tần)'


def setup_radio_on(radio):
    if radio in ('2g', '5g'):
        radio = _radio_for_band(radio)
    if uci('get', f'wireless.{radio}') != 'wifi-device':
        return False
    changed = False
    if uci('get', f'wireless.{radio}.disabled') == '1':
        uci('set', f'wireless.{radio}.disabled=0')
        uci('commit', 'wireless')
        changed = True
    if changed or not _ifaces_for_radio(radio):
        run_cmd("wifi up 2>/dev/null || wifi reload 2>/dev/null")
        time.sleep(4)
    return True


def wifi_wan_purge():
    n = 0
    for name, cfg in uci_dump('wireless').items():
        if cfg.get('.type') == 'wifi-iface' and cfg.get('network') == 'wwan':
            uci('delete', f'wireless.{name}')
            n += 1
    if n:
        uci('commit', 'wireless')
    return n


# ---- Actions ----

def act_wifi_stations(d):
    cur = {c['mac']: c for c in get_connected_devices()}
    meta = load_proxy_data().get('devices', {})
    rows = []
    for ifc in wifi_ifaces():
        if not re.match(r'^[\w.-]{1,15}$', ifc['ifname']):
            continue
        try:
            res = json.loads(run_cmd("ubus call iwinfo assoclist '%s'" % json.dumps({"device": ifc['ifname']})) or '{}').get('results', [])
        except Exception:
            res = []
        if not res:
            # Fallback đọc trực tiếp từ `iw dev <ifname> station dump`
            raw_st = run_cmd(f"iw dev {ifc['ifname']} station dump 2>/dev/null")
            cur_s = None
            for ln in raw_st.splitlines():
                m = re.match(r'^Station\s+([0-9a-fA-F:]{17})', ln.strip())
                if m:
                    if cur_s:
                        res.append(cur_s)
                    cur_s = {"mac": m.group(1).upper(), "signal": None, "inactive": 0, "rx": {}, "tx": {}}
                elif cur_s:
                    ms = re.search(r'signal:\s*(-?\d+)', ln)
                    if ms and cur_s['signal'] is None:
                        cur_s['signal'] = int(ms.group(1))
                    mr = re.search(r'rx bitrate:\s*([\d.]+)', ln)
                    if mr:
                        cur_s['rx'] = {"rate": int(float(mr.group(1)) * 1000)}
                    mt = re.search(r'tx bitrate:\s*([\d.]+)', ln)
                    if mt:
                        cur_s['tx'] = {"rate": int(float(mt.group(1)) * 1000)}
            if cur_s:
                res.append(cur_s)
        for s in res:
            mac = str(s.get('mac', '')).upper()
            c = cur.get(mac, {})
            rows.append({
                "mac": mac, "ssid": ifc['ssid'], "ifname": ifc['ifname'], "radio": ifc['radio'],
                "signal": s.get('signal'), "noise": s.get('noise'), "inactive": s.get('inactive'),
                "rx": (s.get('rx') or {}).get('rate'), "tx": (s.get('tx') or {}).get('rate'),
                "ip": c.get('ip', ''), "name": (meta.get(mac) or {}).get('alias') or c.get('name', ''),
            })
    rows.sort(key=lambda x: x['signal'] if isinstance(x['signal'], int) else -200, reverse=True)
    return {"ok": True, "stations": rows}


def act_wifi_kick(d):
    mac, ifn = str(d.get('mac', '')).upper(), str(d.get('ifname', ''))
    if not MAC_RE.match(mac) or not re.match(r'^[\w.-]{1,15}$', ifn):
        return bad("Dữ liệu không hợp lệ")
    try:
        bt = max(0, min(3600, int(d.get('ban') or 0)))
    except Exception:
        bt = 0
    run(['ubus', 'call', f'hostapd.{ifn}', 'del_client', json.dumps({"addr": mac.lower(), "reason": 5, "deauth": True, "ban_time": bt * 1000})], 8)
    return good(f"Đã đá {mac} khỏi Wi-Fi" + (f" (cấm kết nối lại {bt} giây)" if bt else ""))


def act_radio_save(d):
    r = str(d.get('radio', ''))
    if r not in RADIOS or uci('get', f'wireless.{r}') != 'wifi-device':
        return bad("Không tìm thấy radio")
    ch = str(d.get('channel', 'auto')).strip().lower() or 'auto'
    if ch != 'auto' and not (ch.isdigit() and 1 <= int(ch) <= 177):
        return bad("Kênh không hợp lệ")
    ht = str(d.get('htmode', '')).strip().upper()
    if ht and not HT_RE.match(ht):
        return bad("Độ rộng kênh (HT mode) không hợp lệ")
    country = str(d.get('country', '')).strip().upper()
    if country and not re.match(r'^[A-Z]{2}$', country):
        return bad("Mã quốc gia phải gồm 2 chữ cái (vd VN)")
    tp = str(d.get('txpower', '')).strip().lower()
    if tp in TXP_PRESETS:
        tp = str(TXP_PRESETS[tp] or '')
    if tp and not (tp.isdigit() and 1 <= int(tp) <= 30):
        return bad("Công suất phát phải từ 1 đến 30 dBm")
    try:
        bi = int(d.get('beacon') or 0)
    except Exception:
        bi = 0
    ww = get_wifi_wan()
    if ww and ch != 'auto' and uci('get', f"wireless.{ww['id']}.device") == r:
        return bad("Radio này đang thu sóng Wi-Fi làm WAN ảo nên kênh phải theo Wi-Fi nguồn (để Tự động)")
    uci('set', f'wireless.{r}.channel={ch}')
    uci('set', f'wireless.{r}.htmode={ht}') if ht else uci('delete', f'wireless.{r}.htmode')
    uci('set', f'wireless.{r}.txpower={tp}') if tp else uci('delete', f'wireless.{r}.txpower')
    uci('set', f'wireless.{r}.country={country}') if country else uci('delete', f'wireless.{r}.country')
    uci('set', f'wireless.{r}.beacon_int={bi}') if 40 <= bi <= 1000 else uci('delete', f'wireless.{r}.beacon_int')
    uci('set', f'wireless.{r}.noscan=1') if d.get('noscan') else uci('delete', f'wireless.{r}.noscan')
    uci('set', f'wireless.{r}.legacy_rates=1') if d.get('legacy') else uci('delete', f'wireless.{r}.legacy_rates')
    uci('set', f'wireless.{r}.disabled=0')
    uci('commit', 'wireless')
    later("wifi reload", 1)
    return good("Đã lưu cấu hình radio, Wi-Fi sẽ khởi động lại vài giây")


def act_wifi_best(d):
    band = '5g' if d.get('band') == '5g' else '2g'
    radio = _radio_for_band(band)
    rows, err = _scan_aps_raw(radio)
    if not rows and err:
        return bad(err)
    aps = [(int(a.get('channel') or 0), int(a.get('signal') or -100)) for a in rows if a.get('channel')]
    cands = [1, 6, 11] if band == '2g' else [36, 40, 44, 48, 149, 153, 157, 161]
    span = 5 if band == '2g' else 2
    score = {}
    for c in cands:
        score[c] = sum(max(0, span - abs(ch - c)) * max(1, sg + 100) for ch, sg in aps)
    best = min(cands, key=lambda c: score[c])
    return {
        "ok": True,
        "best": best,
        "radio": radio,
        "aps": len(aps),
        "score": {str(k): v for k, v in score.items()},
        "count": {str(c): sum(1 for ch, _ in aps if abs(ch - c) < span) for c in cands},
    }


def act_wifi_scan(d):
    band = '5g' if d.get('band') == '5g' else '2g'
    radio = _radio_for_band(band)
    rows, err = _scan_aps_raw(radio)
    if not rows and err:
        return {"ok": True, "aps": [], "note": err}
    best = {}
    for ap in rows:
        ssid = str(ap.get('ssid') or '')
        if not ssid or len(ssid) > 32 or re.search(r'[\x00-\x1f\x7f]', ssid):
            continue
        sg = ap.get('signal')
        sg = int(sg) if isinstance(sg, (int, float)) else -100
        item = {
            "ssid": ssid, "signal": sg, "quality": max(0, min(100, 2 * (sg + 100))),
            "channel": ap.get('channel'),
            "enc": bool(ap.get('enc')),
        }
        if ssid not in best or sg > best[ssid]['signal']:
            best[ssid] = item
    return {"ok": True, "aps": sorted(best.values(), key=lambda x: x['signal'], reverse=True)}


def act_vwifi_add(d):
    ssid, enc, pw = d.get('ssid', '').strip(), d.get('enc', 'psk2'), d.get('pwd', '')
    if not 1 <= len(ssid) <= 32:
        return bad("SSID phải từ 1-32 ký tự")
    if enc not in ('psk2', 'sae', 'none') or (enc != 'none' and len(pw) < 8):
        return bad("Mật khẩu tối thiểu 8 ký tự")
    nid = str(int(time.time()))[-4:]
    lan, wf = f"vlan{nid}", f"vwifi{nid}"
    radio = _radio_for_band('2g' if d.get('band') == '2g' else '5g')
    e = vwifi_sched_save(nid, d)
    if e:
        return e
    used = {x['ip'].split('.')[2] for x in get_virtual_wifis() if x['ip']}
    try:
        used.add(lan_net()[0].split('.')[2])
    except Exception:
        pass
    oct3 = next(str(o) for o in random.sample(range(10, 250), 240) if str(o) not in used)
    for k, v in (
        (f'network.{lan}', 'interface'), (f'network.{lan}.type', 'bridge'), (f'network.{lan}.proto', 'static'),
        (f'network.{lan}.ipaddr', f'192.168.{oct3}.1'), (f'network.{lan}.netmask', '255.255.255.0'),
        (f'dhcp.{lan}', 'dhcp'), (f'dhcp.{lan}.interface', lan), (f'dhcp.{lan}.start', '100'),
        (f'dhcp.{lan}.limit', '150'), (f'dhcp.{lan}.leasetime', '12h'),
        (f'wireless.{wf}', 'wifi-iface'), (f'wireless.{wf}.device', radio), (f'wireless.{wf}.mode', 'ap'),
        (f'wireless.{wf}.network', lan), (f'wireless.{wf}.ssid', ssid), (f'wireless.{wf}.encryption', enc),
        (f'wireless.{wf}.macaddr', generate_mac(d.get('vendor', 'random'))), (f'wireless.{radio}.disabled', '0'),
    ):
        uci('set', f'{k}={v}')
    if enc != 'none':
        uci('set', f'wireless.{wf}.key={pw}')
    if d.get('isolate'):
        uci('set', f'wireless.{wf}.isolate=1')
    if d.get('hidden'):
        uci('set', f'wireless.{wf}.hidden=1')
    try:
        ma = int(d.get('maxassoc') or 0)
    except Exception:
        ma = 0
    if 1 <= ma <= 128:
        uci('set', f'wireless.{wf}.maxassoc={ma}')
    vwifi_adv(wf, enc, d)
    uci('add_list', f'firewall.@zone[0].network={lan}')
    for c in ('network', 'dhcp', 'wireless', 'firewall'):
        uci('commit', c)
    later("/etc/init.d/network restart && /etc/init.d/dnsmasq restart && wifi reload")
    if d.get('proxy') or d.get('webrtc'):
        pd = load_proxy_data()
        pd['wifi_proxies'][f'192.168.{oct3}.0/24'] = {"proxy_id": d.get('proxy', ''), "block_webrtc": bool(d.get('webrtc'))}
        save_proxy_data(pd)
    reapply_later(25)
    return good(f"Đã tạo Wi-Fi ảo {ssid} (192.168.{oct3}.1)")


def act_vwifi_edit(d):
    nid = str(d.get('id', ''))
    if not nid.isdigit():
        return bad("ID không hợp lệ")
    wf, lan = f"vwifi{nid}", f"vlan{nid}"
    ssid, enc = str(d.get('ssid', '')).strip(), d.get('enc', 'psk2')
    if not 1 <= len(ssid) <= 32:
        return bad("SSID phải từ 1-32 ký tự")
    if enc not in ('psk2', 'sae', 'none'):
        return bad("Kiểu bảo mật không hợp lệ")
    if enc != 'none' and len(d.get('pwd', '')) < 8:
        return bad("Mật khẩu tối thiểu 8 ký tự")
    e = vwifi_sched_save(nid, d)
    if e:
        return e
    uci('set', f"wireless.{wf}.ssid={ssid}")
    uci('set', f"wireless.{wf}.encryption={enc}")
    if enc != 'none':
        uci('set', f"wireless.{wf}.key={d['pwd']}")
    else:
        uci('delete', f"wireless.{wf}.key")
    uci('set', f"wireless.{wf}.hidden=1") if d.get('hidden') else uci('delete', f"wireless.{wf}.hidden")
    uci('set', f"wireless.{wf}.isolate=1") if d.get('isolate') else uci('delete', f"wireless.{wf}.isolate")
    try:
        ma = int(d.get('maxassoc') or 0)
    except Exception:
        ma = 0
    uci('set', f"wireless.{wf}.maxassoc={ma}") if 1 <= ma <= 128 else uci('delete', f"wireless.{wf}.maxassoc")
    vwifi_adv(wf, enc, d)
    uci('commit', 'wireless')
    later("wifi reload", 1)
    ip = uci('get', f'network.{lan}.ipaddr')
    if ip:
        sm, pd = ip.rsplit('.', 1)[0] + '.0/24', load_proxy_data()
        if d.get('proxy') or d.get('webrtc'):
            pd['wifi_proxies'][sm] = {"proxy_id": d.get('proxy', ''), "block_webrtc": bool(d.get('webrtc'))}
        else:
            pd['wifi_proxies'].pop(sm, None)
        save_proxy_data(pd)
        # Chỉ áp dụng cho riêng subnet của Wi-Fi ảo này (không ảnh hưởng thiết bị/Wi-Fi khác!)
        apply_all(changed_subnets={sm}, include_extra=False)
    return good("Đã cập nhật Wi-Fi ảo")


def act_vwifi_toggle(d):
    nid = str(d.get('id', ''))
    if not nid.isdigit():
        return bad("ID không hợp lệ")
    wf = f"vwifi{nid}"
    if uci('get', f'wireless.{wf}') != 'wifi-iface':
        return bad("Không tìm thấy Wi-Fi ảo")
    on = bool(d.get('on'))
    uci('delete', f'wireless.{wf}.disabled') if on else uci('set', f'wireless.{wf}.disabled=1')
    uci('commit', 'wireless')
    later("wifi reload", 1)
    return good("Đã bật Wi-Fi" if on else "Đã tắt phát Wi-Fi")


def act_vwifi_del(d):
    nid = str(d.get('id', ''))
    if not nid.isdigit():
        return bad("ID không hợp lệ")
    lan, wf = f"vlan{nid}", f"vwifi{nid}"
    ip = uci('get', f'network.{lan}.ipaddr')
    for k in (f'wireless.{wf}', f'network.{lan}', f'dhcp.{lan}'):
        uci('delete', k)
    uci('del_list', f'firewall.@zone[0].network={lan}')
    for c in ('network', 'dhcp', 'wireless', 'firewall'):
        uci('commit', c)
    later("/etc/init.d/network restart && /etc/init.d/dnsmasq restart && wifi reload")
    if ip:
        pd = load_proxy_data()
        pd['wifi_proxies'].pop(ip.rsplit('.', 1)[0] + '.0/24', None)
        pd['vsched'].pop(nid, None)
        save_proxy_data(pd)
    reapply_later(25)
    return good("Đã xóa Wi-Fi ảo")


def act_wifi_main_remove(d):
    n = 0
    for sec in ('default_radio0', 'default_radio1'):
        if uci('get', f'wireless.{sec}') == 'wifi-iface':
            uci('delete', f'wireless.{sec}')
            n += 1
    for r in ('radio0', 'radio1'):
        if uci('get', f'wireless.{r}'):
            uci('set', f'wireless.{r}.disabled=0')
    uci('commit', 'wireless')
    later("wifi reload", 1)
    return good(f"Đã xóa {n} Wi-Fi gốc mặc định") if n else good("Không còn Wi-Fi gốc nào để xóa")


def act_wifi_wan(d):
    if get_wifi_wan():
        return bad("Bạn phải Xóa kết nối Wi-Fi đang thu hiện tại trước khi kết nối mạng mới!")
    ssid, pwd, band = str(d.get('ssid', '')).strip(), str(d.get('pwd', '')), d.get('band')
    if not ssid:
        return bad("Thiếu tên Wi-Fi")
    radio = _radio_for_band('5g' if band == '5g' else '2g')
    uci('set', f'wireless.{radio}.channel=auto')
    for name, cfg in uci_dump('wireless').items():
        if cfg.get('.type') == 'wifi-iface' and cfg.get('network') == 'wwan':
            uci('delete', f'wireless.{name}')
    sec = f"wwan_{int(time.time())}"[-8:]
    for k, v in (
        (f'wireless.{sec}', 'wifi-iface'), (f'wireless.{sec}.device', radio),
        (f'wireless.{sec}.mode', 'sta'), (f'wireless.{sec}.network', 'wwan'),
        (f'wireless.{sec}.ssid', ssid),
    ):
        uci('set', f'{k}={v}')
    if pwd:
        uci('set', f'wireless.{sec}.encryption=psk2')
        uci('set', f'wireless.{sec}.key={pwd}')
    else:
        uci('set', f'wireless.{sec}.encryption=none')
    uci('set', 'network.wwan=interface')
    uci('set', 'network.wwan.proto=dhcp')
    fw_add_wwan()
    uci('commit', 'wireless')
    uci('commit', 'network')
    later("wifi reload && /etc/init.d/network restart", 1)
    reapply_later(20)
    return good(f"Đang kết nối vào {ssid} làm WAN ảo...")


def act_wifi_wan_del(d):
    found = wifi_wan_purge() > 0
    if found:
        later("wifi reload", 1)
        return good("Đã xóa kết nối Wi-Fi thu sóng.")
    return bad("Không tìm thấy Wi-Fi WAN ảo.")


def act_wifi_wan_toggle(d):
    wid = str(d.get('id', '')).strip()
    on = bool(d.get('on'))
    if not re.fullmatch(r'[\w-]{1,32}', wid):
        return bad("ID cấu hình không hợp lệ.")
    if uci('get', f'wireless.{wid}') != 'wifi-iface':
        return bad("Không tìm thấy cấu hình.")
    if on:
        uci('delete', f'wireless.{wid}.disabled')
    else:
        uci('set', f'wireless.{wid}.disabled=1')
    uci('commit', 'wireless')
    later("wifi reload", 1)
    return good("Đã bật kết nối" if on else "Đã tắt tạm thời")


def act_wifi_wan_edit(d):
    ww = get_wifi_wan()
    if not ww:
        return bad("Chưa có kết nối Wi-Fi thu sóng để sửa")
    sec, ssid, pwd = ww['id'], str(d.get('ssid', '')).strip(), str(d.get('pwd', ''))
    if not ssid or len(ssid) > 32:
        return bad("Tên Wi-Fi không hợp lệ")
    if d.get('open'):
        uci('set', f'wireless.{sec}.encryption=none')
        uci('delete', f'wireless.{sec}.key')
    elif pwd:
        if not 8 <= len(pwd) <= 63:
            return bad("Mật khẩu Wi-Fi phải từ 8 đến 63 ký tự")
        uci('set', f'wireless.{sec}.encryption=psk2')
        uci('set', f'wireless.{sec}.key={pwd}')
    elif ww.get('open'):
        return bad("Mạng này đang để không mật khẩu, hãy nhập mật khẩu mới")
    uci('set', f'wireless.{sec}.ssid={ssid}')
    uci('commit', 'wireless')
    later("wifi reload", 1)
    reapply_later(20)
    return good(f"Đã cập nhật kết nối, đang nối lại {ssid}…")

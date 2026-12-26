"""Quản lý Wi-Fi tối giản (2.4 GHz `KHANH` & 5 GHz `KHANH_5G`) và hỗ trợ tường lửa WAN 4G."""

import json
import re

from core.config import (
    DEFAULT_WIFI_PASS,
    DEFAULT_WIFI_SSID,
    HT_RE,
    RADIOS,
    TXP_PRESETS,
    WIFI_BOOST_COUNTRY,
    WIFI_BOOST_TXPOWER,
)
from core.shell import bad, good, later, run_cmd, uci, uci_dump


def fw_add_wwan():
    """Đảm bảo giao diện 4G (`wwan`, `wwan_4`) nằm trong vùng tường lửa WAN."""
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
    """Giữ hàm trống để tương thích module tường lửa VPN gọn nhẹ."""
    return []


def _radio_for_band(band):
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
        if want == '5g' and (b == '5g' or hw in ('11a', 'a') or (str(o.get('channel', '')).isdigit() and int(o.get('channel')) > 14)):
            return r
        if want == '2g' and (b == '2g' or hw in ('11g', '11b', 'g', 'b')):
            return r
    if want == '5g':
        return 'radio1' if 'radio1' in found else (found[0] if found else 'radio1')
    return 'radio0' if 'radio0' in found else (found[0] if found else 'radio0')


def _iface_sec_for_radio(wl, radio):
    for name, o in wl.items():
        if o.get('.type') == 'wifi-iface' and o.get('device') == radio and o.get('mode', 'ap') == 'ap':
            return name, o
    return f'default_{radio}', {}


def wifi_summary():
    """Đọc cấu hình Wi-Fi 2.4G và 5G gọn gàng (SSID, mật khẩu, bật/tắt, kênh, công suất)."""
    wl = uci_dump('wireless')
    r2g = _radio_for_band('2g')
    out = []
    for r in RADIOS:
        ro = wl.get(r)
        if not ro or ro.get('.type') != 'wifi-device':
            continue
        band = '2g' if r == r2g else '5g'
        sec, io = _iface_sec_for_radio(wl, r)
        out.append({
            "radio": r,
            "section": sec,
            "band": band,
            "ssid": io.get('ssid') or (DEFAULT_WIFI_SSID if band == '2g' else f'{DEFAULT_WIFI_SSID}_5G'),
            "key": io.get('key', ''),
            "enc": io.get('encryption', 'psk2'),
            "disabled": (ro.get('disabled') == '1') or (io.get('disabled') == '1'),
            "hidden": io.get('hidden') == '1',
            "channel": ro.get('channel', 'auto'),
            "htmode": ro.get('htmode', ''),
            "txpower": ro.get('txpower', ''),
        })
    if not out:
        # Dự phòng hiển thị khi chạy thử môi trường mô phỏng
        out = [
            {"radio": "radio0", "section": "default_radio0", "band": "2g", "ssid": DEFAULT_WIFI_SSID, "key": DEFAULT_WIFI_PASS, "enc": "psk2", "disabled": False, "hidden": False, "channel": "auto", "htmode": "HT20", "txpower": ""},
            {"radio": "radio1", "section": "default_radio1", "band": "5g", "ssid": f"{DEFAULT_WIFI_SSID}_5G", "key": DEFAULT_WIFI_PASS, "enc": "psk2", "disabled": False, "hidden": False, "channel": "auto", "htmode": "VHT80", "txpower": ""},
        ]
    return out


def wifi_client_count():
    """Đếm nhanh số thiết bị đang kết nối Wi-Fi (nhẹ, không tốn CPU)."""
    total = 0
    try:
        st = json.loads(run_cmd("ubus call network.wireless status") or '{}')
        for r in st.values():
            for i in r.get('interfaces', []):
                ifn = i.get('ifname')
                if not ifn or not re.match(r'^[\w.-]{1,15}$', ifn):
                    continue
                raw = run_cmd(f"iw dev {ifn} station dump 2>/dev/null")
                if raw:
                    total += len(re.findall(r'^Station\s+', raw, re.M))
    except Exception:
        pass
    return total


def act_wifi_save(d):
    """Lưu cấu hình 1 băng tần Wi-Fi (SSID, mật khẩu, bảo mật, bật/tắt, kênh, công suất)."""
    radio = str(d.get('radio', 'radio0'))
    if radio not in RADIOS:
        return bad("Băng tần Wi-Fi không hợp lệ")
    ssid = str(d.get('ssid', '')).strip()
    enc = str(d.get('enc', 'psk2')).strip()
    pw = str(d.get('key', ''))
    if not 1 <= len(ssid) <= 32:
        return bad("Tên Wi-Fi (SSID) phải từ 1 đến 32 ký tự")
    if enc not in ('psk2', 'sae', 'none'):
        return bad("Kiểu bảo mật không hợp lệ")
    if enc != 'none' and len(pw) < 8:
        return bad("Mật khẩu Wi-Fi tối thiểu 8 ký tự")

    ch = str(d.get('channel', 'auto')).strip().lower() or 'auto'
    if ch != 'auto' and not (ch.isdigit() and 1 <= int(ch) <= 177):
        return bad("Kênh Wi-Fi không hợp lệ")
    ht = str(d.get('htmode', '')).strip().upper()
    if ht and not HT_RE.match(ht):
        return bad("Độ rộng kênh không hợp lệ")
    tp = str(d.get('txpower', '')).strip().lower()
    if tp in TXP_PRESETS:
        tp = str(TXP_PRESETS[tp] or '')
    if tp and not (tp.isdigit() and 1 <= int(tp) <= 30):
        return bad("Công suất phát phải từ 1 đến 30 dBm")

    wl = uci_dump('wireless')
    sec, _ = _iface_sec_for_radio(wl, radio)
    r2g = _radio_for_band('2g')
    is_5g = (radio != r2g)
    disabled = bool(d.get('disabled'))

    # Nâng cấp ẩn phát sóng mạnh (tương đương Padavan):
    # - Mở giới hạn vùng phát công suất cao (country=BO -> 30 dBm trên mọi kênh 2.4G 1-13 & 5G 36-165, không chờ DFS)
    # - Công suất mặc định 28 dBm (driver mt76 tự ghim ở mức tối đa PA EEPROM phần cứng R3P/R3G)
    # - Bật LDPC, STBC, Short-GI, noscan, Beamforming (SU/MU) & WMM
    eff_tp = tp or str(WIFI_BOOST_TXPOWER)
    eff_ht = ht or ('VHT80' if is_5g else 'HT40')

    uci('set', f'wireless.{radio}.disabled={"1" if disabled else "0"}')
    uci('set', f'wireless.{radio}.channel={ch}')
    uci('set', f'wireless.{radio}.country={WIFI_BOOST_COUNTRY}')
    uci('set', f'wireless.{radio}.htmode={eff_ht}')
    uci('set', f'wireless.{radio}.txpower={eff_tp}')
    uci('set', f'wireless.{radio}.noscan=1')
    uci('set', f'wireless.{radio}.ldpc=1')
    uci('set', f'wireless.{radio}.tx_stbc=1')
    uci('set', f'wireless.{radio}.rx_stbc=1')
    if is_5g:
        uci('set', f'wireless.{radio}.short_gi_80=1')
        uci('set', f'wireless.{radio}.su_beamformer=1')
        uci('set', f'wireless.{radio}.su_beamformee=1')
        uci('set', f'wireless.{radio}.mu_beamformer=1')
        uci('set', f'wireless.{radio}.vht_max_a_mpdu_len_exp=7')
    else:
        uci('set', f'wireless.{radio}.short_gi_40=1')

    uci('set', f'wireless.{sec}=wifi-iface')
    uci('set', f'wireless.{sec}.device={radio}')
    uci('set', f'wireless.{sec}.mode=ap')
    uci('set', f'wireless.{sec}.network=lan')
    uci('set', f'wireless.{sec}.ssid={ssid}')
    uci('set', f'wireless.{sec}.encryption={enc}')
    uci('set', f'wireless.{sec}.wmm=1')
    if enc != 'none':
        uci('set', f'wireless.{sec}.key={pw}')
    else:
        uci('delete', f'wireless.{sec}.key')
    uci('set', f'wireless.{sec}.disabled=1') if disabled else uci('delete', f'wireless.{sec}.disabled')
    uci('set', f'wireless.{sec}.hidden=1') if d.get('hidden') else uci('delete', f'wireless.{sec}.hidden')

    uci('commit', 'wireless')
    later(f"iw reg set {WIFI_BOOST_COUNTRY} 2>/dev/null; wifi reload", 1)
    return good(f"Đã lưu Wi-Fi {ssid} — mạng Wi-Fi sẽ áp dụng sau vài giây")

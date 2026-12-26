"""Quản lý Card 4G / 5G (USB, Mini PCIe, M.2 WWAN):
- Tự nhận diện thiết bị USB & PCIe/M.2 WWAN theo VID:PID và chipset.
- Tự phân tích các gói driver/công cụ còn thiếu cho đúng card đang cắm & cài tự động 1 chạm (có fallback Proxy/VPN khi mất WAN).
- Trạng thái kết nối, mức sóng chi tiết, IMEI/IMSI/ICCID, SMS, USSD, đổi IP 4G, failover WAN <-> 4G.
"""

import glob
import json
import os
import re
import shlex
import shutil
import subprocess
import threading
import time

from core.config import LTE_DB, PKG_RE, SMS_SENT_DB
from core.shell import bad, good, later, log, read_text, run, run_cmd, run_rc, uci
from core.store import write_private
from core.time_sync import format_gmt7
from network.lte_modem import (
    at_send,
    find_at_port,
    modem_at_raw,
    modem_diagnose,
    modem_fix_conn_sms,
    modem_fix_sms,
    modem_full_info,
    modem_reboot,
    modem_rotate_ip,
    modem_set_netmode,
    sms_delete,
    sms_list,
    sms_send,
    ussd_send,
)
from network.system_info import _gw_of, active_wan, lan_net, read_netdev, wan_info, wwan_merged_status
from network.wifi import fw_add_wwan
from proxy.engine import reapply_later

USB_VENDORS = {
    '12d1': 'Huawei', '19d2': 'ZTE', '2c7c': 'Quectel', '1199': 'Sierra Wireless', '05c6': 'Qualcomm',
    '2cb7': 'Fibocom', '1e0e': 'SIMCom', '1bc7': 'Telit', '1c9e': 'Longcheer / 4G Dongle', '1bbb': 'Alcatel / TCL',
    '1782': 'Spreadtrum / Unisoc', '0e8d': 'MediaTek', '2357': 'TP-Link', '1a8d': 'Bandrich', '413c': 'Dell (DW58xx)',
    '1004': 'LG', '04e8': 'Samsung', '18d1': 'Google/Android', '05ac': 'Apple (iPhone)', '2717': 'Xiaomi',
    '22b8': 'Motorola', '0fce': 'Sony', '03f0': 'HP (lt4120/lt4132)', '17ef': 'Lenovo (Fibocom/Sierra)',
    '8087': 'Intel', '0489': 'Foxconn (T77W968)',
}
MODEM_VIDS = {
    '12d1', '19d2', '2c7c', '1199', '05c6', '2cb7', '1e0e', '1bc7', '1c9e',
    '1bbb', '1782', '1a8d', '2357', '413c', '03f0', '0489',
}
PCI_MODEM_VIDS = {
    '17cb': 'Qualcomm (SDX55/SDX62/SDX65)',
    '14c3': 'MediaTek (T700 / Fibocom FM350)',
    '8086': 'Intel (XMM7360/XMM7560)',
    '1eac': 'Quectel PCIe (RM520N / EM160R)',
}

# Ánh xạ VID:PID -> (Tên gợi ý, nhóm driver khuyến nghị)
USB_PROFILES = {
    '2c7c:0125': ('Quectel EC25 (4G Cat4 · QMI)', 'qmi'),
    '2c7c:0121': ('Quectel EC21 (4G Cat1 · QMI)', 'qmi'),
    '2c7c:0195': ('Quectel EC20 (4G · QMI)', 'qmi'),
    '2c7c:0296': ('Quectel BG96 (NB-IoT/CatM · QMI)', 'qmi'),
    '2c7c:0306': ('Quectel EG06 / EP06 / EM06 (4G Cat6 · QMI/MBIM)', 'qmi'),
    '2c7c:030e': ('Quectel EM05-G (4G Cat4 · QMI/MBIM)', 'qmi'),
    '2c7c:0512': ('Quectel EG12 / EM12-G (4G Cat12 · QMI/MBIM)', 'qmi'),
    '2c7c:0620': ('Quectel EM160R-GL (4G Cat16 · QMI/MBIM)', 'qmi'),
    '2c7c:0800': ('Quectel RG500Q / RM500Q (5G · QMI/MBIM)', 'qmi'),
    '2c7c:0801': ('Quectel RM520N / RG520N (5G · QMI/MBIM)', 'qmi'),
    '1199:9071': ('Sierra Wireless MC7455 / EM7455 (4G Cat6 · QMI/MBIM)', 'qmi'),
    '1199:9079': ('Sierra Wireless EM7430 / MC7430 (4G Cat6 · QMI/MBIM)', 'qmi'),
    '1199:9091': ('Sierra Wireless EM7565 (4G Cat12 · QMI/MBIM)', 'qmi'),
    '1199:90d3': ('Sierra Wireless EM9190 / EM9191 (5G · MBIM/QMI)', 'mbim'),
    '413c:81d7': ('Dell DW5821e / Foxconn T77W968 (4G Cat16 · MBIM/QMI)', 'mbim'),
    '413c:81e0': ('Dell DW5821e eSIM (4G Cat16 · MBIM/QMI)', 'mbim'),
    '413c:81b6': ('Dell DW5811e / Sierra EM7455 (4G Cat6 · QMI/MBIM)', 'qmi'),
    '0489:e0b4': ('Foxconn T77W968 (Snapdragon X20 · MBIM/QMI)', 'mbim'),
    '2cb7:0007': ('Fibocom L850-GL (4G Cat9 · MBIM/NCM)', 'mbim'),
    '2cb7:0104': ('Fibocom FM150 / FG150 (5G · QMI/MBIM)', 'qmi'),
    '2cb7:01a0': ('Fibocom NL668 (4G · QMI/RNDIS)', 'qmi'),
    '1e0e:9001': ('SIMCom SIM7600 / A7600 (4G · QMI/RNDIS/AT)', 'qmi'),
    '1e0e:9011': ('SIMCom SIM7600 RNDIS (4G · RNDIS/AT)', 'rndis'),
    '1e0e:9003': ('SIMCom SIM8200 (5G · QMI/MBIM)', 'qmi'),
    '12d1:14dc': ('Huawei E3372 HiLink (4G · RNDIS/ECM)', 'rndis'),
    '12d1:14db': ('Huawei E3372 / E8372 HiLink (4G · RNDIS/ECM)', 'rndis'),
    '12d1:1f01': ('Huawei (chế độ ổ đĩa ảo CD-ROM — cần usb-modeswitch)', 'rndis'),
    '12d1:1506': ('Huawei E3372/E398/ME909s Stick (NCM/3G)', 'ncm'),
    '12d1:15c1': ('Huawei ME906s / ME909s (4G · NCM/MBIM)', 'ncm'),
    '19d2:1405': ('ZTE MF79U / MF833 (4G · RNDIS/ECM)', 'rndis'),
    '19d2:0199': ('ZTE ME3630 (4G · QMI/RNDIS)', 'qmi'),
    '05c6:9025': ('Qualcomm MDM9207 / USB 4G Dongle (RNDIS/QMI)', 'rndis'),
    '05c6:90b6': ('Qualcomm Generic 4G/5G (QMI/MBIM)', 'qmi'),
    '05ac:12a8': ('iPhone USB Hotspot (ipheth)', 'iphone'),
}
USB_HINTS = {k: v[0] for k, v in USB_PROFILES.items()}

EKO_FEED_BASE = 'https://dl.eko.one.pl/openwrt-21.02/packages'
# Các card 4G xung đột với usb-modeswitch trên OpenWrt (phải gỡ usb-modeswitch mới nhận đúng cổng MBIM/QMI/AT)
NO_MODESWITCH_IDS = {'413c:81d7', '413c:81e0', '0489:e0b4', '0489:e0b5'}

LTE_PKGS = {
    'base': 'kmod-usb-core kmod-usb2 kmod-usb3 usbutils',
    'modeswitch': 'usb-modeswitch',
    'rndis': 'kmod-usb-net kmod-usb-net-rndis kmod-usb-net-cdc-ether kmod-usb-net-cdc-ncm',
    'ncm': 'kmod-usb-net-huawei-cdc-ncm comgt-ncm kmod-usb-acm',
    'qmi': 'kmod-usb-net-qmi-wwan uqmi kmod-usb-serial-option',
    'mbim': 'kmod-usb-net-cdc-mbim umbim kmod-usb-serial-option',
    'serial': 'kmod-usb-serial kmod-usb-serial-option kmod-usb-serial-wwan comgt ppp chat',
    'sms': 'sms-tool kmod-usb-serial-option',
    'pcie': 'kmod-mhi-bus kmod-mhi-net kmod-wwan',
    'iphone': 'kmod-usb-net-ipheth usbmuxd libimobiledevice',
}
USB_ALL_PKGS = list(dict.fromkeys(
    p for k in ('base', 'rndis', 'ncm', 'qmi', 'mbim', 'serial', 'sms', 'iphone') for p in LTE_PKGS[k].split()
))

FO = {"active": False, "fails": 0}
FO_TARGETS = ('1.1.1.1', '8.8.8.8', '9.9.9.9')

# Cache nhẹ trong RAM để hiển thị sóng 4G & thông báo SMS trên Trang chủ / Topbar mà không gây trễ API
LTE_DASH_CACHE = {
    "present": False, "up": False, "operator": "", "net_type": "", "band": "",
    "rsrp": None, "sinr": None, "rssi": None, "bars": 0, "ip": "",
    "imei": "", "model": "", "sms_total": 0, "sms_unread": 0, "sms_latest": None,
    "dw5821e_conflict": False, "ts": 0.0,
}


def lte_cfg():
    try:
        with open(LTE_DB) as f:
            return json.load(f)
    except Exception:
        return {}


def lte_save_cfg(c):
    with open(LTE_DB, 'w') as f:
        json.dump(c, f)


def _drv(path):
    try:
        return os.path.basename(os.readlink(path + '/driver'))
    except Exception:
        return ''


def _installed_pkgs_set():
    if shutil.which('apk'):
        out = run_cmd("apk info 2>/dev/null")
        return {l.strip().split()[0] for l in out.splitlines() if l.strip()}
    out = run_cmd("opkg list-installed 2>/dev/null")
    return {l.split(' - ')[0].strip() for l in out.splitlines() if ' - ' in l}


def _scan_pci_modems():
    """Quét Card 4G/5G cắm khe M.2 / Mini-PCIe chuẩn PCIe (MHI / WWAN)."""
    out = []
    base = '/sys/bus/pci/devices'
    if not os.path.isdir(base):
        return out
    for slot in sorted(os.listdir(base)):
        p = f'{base}/{slot}'
        cls = read_text(p + '/class').lower()
        vid = read_text(p + '/vendor').lower().replace('0x', '')
        pid = read_text(p + '/device').lower().replace('0x', '')
        drv = _drv(p)
        # Class 0x0d40xx = Wireless controller (RF/WWAN) hoặc 0x0780xx (Simple comm) hoặc driver mhi/wwan
        is_wwan = (
            drv in ('mhi-pci-generic', 'iosm', 'mtk_t7xx', 'wwan')
            or cls.startswith('0x0d40')
            or (vid in PCI_MODEM_VIDS and cls.startswith(('0x0d', '0x0280', '0x0780')))
        )
        if not is_wwan:
            continue
        out.append({
            "bus": f"PCI:{slot}",
            "vid": vid,
            "pid": pid,
            "vendor": PCI_MODEM_VIDS.get(vid, 'PCIe WWAN'),
            "mfr": PCI_MODEM_VIDS.get(vid, ''),
            "prod": f"Card M.2/PCIe ({vid}:{pid})",
            "hint": "Card 4G/5G giao tiếp PCIe/M.2 (cần kmod-mhi-bus, kmod-mhi-net, kmod-wwan)",
            "drivers": [drv] if drv else [],
            "modem": True,
            "pcie": True,
            "cdrom": False,
            "nodriver": not bool(drv),
            "rec_group": "pcie",
        })
    return out


def detect_missing_drivers(scan_res, inst_pkgs=None):
    """Tự động phân tích các gói driver & công cụ còn thiếu VÀ các gói xung đột (như usb-modeswitch trên DW5821e)."""
    inst = inst_pkgs if inst_pkgs is not None else _installed_pkgs_set()
    missing = []
    reasons = []
    conflicts = []
    conflict_reasons = []

    def need(pkg, why):
        if pkg not in inst and pkg not in missing:
            missing.append(pkg)
            reasons.append({"pkg": pkg, "why": why})

    modems = [d for d in scan_res.get('devices', []) if d.get('modem')]
    has_dw5821e = any(f"{d.get('vid')}:{d.get('pid')}" in NO_MODESWITCH_IDS for d in modems)

    # Phát hiện xung đột Dell DW5821e (413c:81d7 / 413c:81e0 / 0489:e0b4) với usb-modeswitch!
    if has_dw5821e and ('usb-modeswitch' in inst or bool(shutil.which('usbmode'))):
        conflicts.append('usb-modeswitch')
        conflict_reasons.append({
            "pkg": "usb-modeswitch",
            "why": "Card Dell DW5821e xung đột với usb-modeswitch — cần gỡ usb-modeswitch để card nhận đúng cổng 4G!",
        })

    if not scan_res.get('usb') and not modems:
        for p in LTE_PKGS['base'].split():
            need(p, "Cơ sở nhận diện cổng USB 4G")

    for d in modems:
        vp = f"{d.get('vid')}:{d.get('pid')}"
        label = d.get('hint') or d.get('prod') or vp
        grp = d.get('rec_group') or ''
        drvs = set(d.get('drivers') or [])

        # Chỉ đề xuất usb-modeswitch khi modem thực sự kẹt ở CD-ROM và KHÔNG phải DW5821e
        if d.get('cdrom') and vp not in NO_MODESWITCH_IDS and not has_dw5821e:
            need('usb-modeswitch', f"{label} đang ở chế độ ổ đĩa ảo CD-ROM, cần chuyển sang chế độ modem")

        if d.get('pcie'):
            for p in LTE_PKGS['pcie'].split():
                need(p, f"Driver M.2/PCIe cho {label}")

        # Nếu nhận diện được nhóm khuyến nghị từ VID:PID
        if grp in LTE_PKGS and grp != 'pcie':
            for p in LTE_PKGS[grp].split():
                need(p, f"Driver chuẩn {grp.upper()} cho {label}")
        elif d.get('nodriver') and not d.get('pcie'):
            for g in ('qmi', 'mbim', 'rndis', 'serial'):
                for p in LTE_PKGS[g].split():
                    need(p, f"Chưa có driver phù hợp cho {label}")

        if 'qmi_wwan' in drvs:
            need('uqmi', f"Công cụ điều khiển QMI / đọc IMEI & sóng cho {label}")
        if 'cdc_mbim' in drvs:
            need('umbim', f"Công cụ điều khiển MBIM / đọc IMEI & sóng cho {label}")
        if 'huawei_cdc_ncm' in drvs:
            need('comgt-ncm', f"Công cụ quay số NCM cho {label}")

        if grp in ('qmi', 'mbim', 'ncm', 'serial') or bool(drvs & {'qmi_wwan', 'cdc_mbim', 'option', 'usb_wwan'}):
            need('kmod-usb-serial-option', "Mở cổng AT (/dev/ttyUSB*) để đọc IMEI, mức sóng chi tiết, SMS và USSD")
            need('sms-tool', "Công cụ đọc/gửi SMS tiếng Việt & USSD ổn định")

    for w in scan_res.get('wdm', []):
        if w.get('driver') == 'qmi_wwan':
            need('uqmi', f"Cổng {w['dev']} dùng qmi_wwan nhưng thiếu uqmi")
        elif w.get('driver') == 'cdc_mbim':
            need('umbim', f"Cổng {w['dev']} dùng cdc_mbim nhưng thiếu umbim")

    # Tuyệt đối không cài usb-modeswitch nếu phát hiện DW5821e
    if has_dw5821e and 'usb-modeswitch' in missing:
        missing = [x for x in missing if x != 'usb-modeswitch']
        reasons = [r for r in reasons if r['pkg'] != 'usb-modeswitch']

    return missing, reasons, conflicts, conflict_reasons


def lte_scan():
    base = '/sys/bus/usb/devices'
    res = {
        "usb": os.path.isdir(base),
        "devices": [],
        "nets": [],
        "wdm": [],
        "serial": [],
        "wwan": [],
        "suggest": [],
        "pkg": 'apk' if shutil.which('apk') else 'opkg',
        "has_usbmode": bool(shutil.which('usbmode')),
        "tools": {t: bool(shutil.which(t)) for t in ('uqmi', 'umbim', 'gcom', 'usbmode', 'sms_tool')},
        "missing_pkgs": [],
        "missing_reasons": [],
        "conflict_pkgs": [],
        "conflict_reasons": [],
        "has_dw5821e": False,
    }

    if res['usb']:
        for n in sorted(os.listdir(base)):
            if ':' in n or n.startswith('usb'):
                continue
            p = f'{base}/{n}'
            vid, pid = read_text(p + '/idVendor').lower(), read_text(p + '/idProduct').lower()
            if not vid or read_text(p + '/bDeviceClass') == '09':
                continue
            drivers, classes = set(), set()
            try:
                for sub in os.listdir(p):
                    if sub.startswith(n + ':'):
                        dv = _drv(f'{p}/{sub}')
                        if dv:
                            drivers.add(dv)
                        classes.add(read_text(f'{p}/{sub}/bInterfaceClass'))
            except Exception:
                pass
            prof = USB_PROFILES.get(f'{vid}:{pid}')
            modem = (
                bool(prof)
                or vid in MODEM_VIDS
                or bool(drivers & {'rndis_host', 'cdc_ether', 'cdc_ncm', 'qmi_wwan', 'cdc_mbim', 'option', 'usb_wwan', 'huawei_cdc_ncm', 'ipheth'})
            )
            storage = 'usb-storage' in drivers or classes == {'08'}
            working = bool(drivers - {'usb-storage', 'hub', 'usbhid'})
            res['devices'].append({
                "bus": n,
                "vid": vid,
                "pid": pid,
                "vendor": USB_VENDORS.get(vid, 'Không rõ'),
                "mfr": read_text(p + '/manufacturer'),
                "prod": read_text(p + '/product'),
                "hint": prof[0] if prof else '',
                "rec_group": prof[1] if prof else '',
                "drivers": sorted(drivers),
                "modem": modem,
                "pcie": False,
                "cdrom": bool((vid in MODEM_VIDS or prof) and storage and not (drivers - {'usb-storage'})),
                "nodriver": bool(modem and not working and not storage),
            })

    # Bổ sung quét card 4G/5G cắm khe PCIe / M.2
    res['devices'].extend(_scan_pci_modems())

    if os.path.isdir('/sys/class/net'):
        for n in sorted(os.listdir('/sys/class/net')):
            dp = f'/sys/class/net/{n}/device'
            if not os.path.exists(dp):
                continue
            rp = os.path.realpath(dp)
            drv = _drv(dp)
            if '/usb' in rp or drv in ('mhi_net', 'mtk_t7xx', 'iosm', 'qmi_wwan', 'cdc_mbim') or n.startswith(('wwan', 'rmnet', 'usb')):
                res['nets'].append({
                    "name": n, "driver": drv, "mac": read_text(f'/sys/class/net/{n}/address'),
                    "state": read_text(f'/sys/class/net/{n}/operstate'),
                })

    for f in sorted(glob.glob('/dev/cdc-wdm*')):
        res['wdm'].append({"dev": f, "driver": _drv(f'/sys/class/usbmisc/{os.path.basename(f)}/device')})
    res['wwan'] = sorted(glob.glob('/dev/wwan*'))
    res['serial'] = sorted(glob.glob('/dev/ttyUSB*') + glob.glob('/dev/ttyACM*'))

    sug = res['suggest']
    for w in res['wdm']:
        if w['driver'] == 'qmi_wwan':
            sug.append({"mode": "qmi", "device": w['dev'], "why": "Card 4G/5G QMI (Quectel/Sierra/SIMCom/Fibocom...)"})
        elif w['driver'] == 'cdc_mbim':
            sug.append({"mode": "mbim", "device": w['dev'], "why": "Card 4G/5G MBIM"})
        elif w['driver'] == 'huawei_cdc_ncm':
            sug.append({"mode": "ncm", "device": w['dev'], "why": "Huawei NCM stick/card"})
    for ww in res['wwan']:
        if 'mbim' in ww:
            sug.append({"mode": "mbim", "device": ww, "why": "Card M.2/PCIe MBIM"})
        elif 'qmi' in ww:
            sug.append({"mode": "qmi", "device": ww, "why": "Card M.2/PCIe QMI"})
    for nt in res['nets']:
        # Không gợi ý DHCP trực tiếp cho card MBIM/QMI/NCM (bắt buộc phải quay số qua /dev/cdc-wdm*)
        if nt['driver'] in ('cdc_mbim', 'qmi_wwan', 'huawei_cdc_ncm'):
            continue
        if nt['driver'] in ('rndis_host', 'cdc_ether', 'cdc_ncm', 'ipheth', 'cdc_subset', 'mhi_net') or nt['name'].startswith(('usb', 'wwan')):
            if not any(s['device'] == nt['name'] for s in sug):
                sug.append({
                    "mode": "dhcp",
                    "device": nt['name'],
                    "why": f"Giao diện mạng 4G ({nt['driver'] or '?'}): HiLink/RNDIS/ECM/tethering",
                })
    if res['serial'] and not sug:
        sug.append({"mode": "3g", "device": res['serial'][0], "why": "Chỉ thấy cổng serial -> quay số PPP (3G/4G)"})

    missing, reasons, conflicts, conflict_reasons = detect_missing_drivers(res)
    res['missing_pkgs'] = missing
    res['missing_reasons'] = reasons
    res['conflict_pkgs'] = conflicts
    res['conflict_reasons'] = conflict_reasons
    res['has_dw5821e'] = any(f"{d.get('vid')}:{d.get('pid')}" in NO_MODESWITCH_IDS for d in res['devices'])
    LTE_DASH_CACHE['dw5821e_conflict'] = bool(conflicts)
    return res


def _analyze_lte_conn_log(log_text, errors=None, proto='', dev=''):
    """Phân tích log kết nối 4G (netifd/mbim/qmi/pppd) để giải thích chính xác lỗi bằng tiếng Việt."""
    raw = str(log_text or '')
    low = raw.lower()
    err_str = ' '.join(str(x) for x in (errors or []))
    comb = (low + ' ' + err_str.lower()).strip()

    if not proto:
        return False, "Chưa cấu hình giao diện 4G (wwan). Hãy vào tab 'Cấu hình & AT' chọn chế độ & APN rồi bấm Lưu."
    if dev and dev.startswith('/dev/') and not os.path.exists(dev):
        return True, f"Không tìm thấy thiết bị {dev} trên hệ thống (card chưa nhận driver hoặc đổi cổng). Hãy bấm 'Quét lại Card 4G'."
    if '3 - pin2' in comb or ('pin2' in comb and 'pin required' in comb):
        return True, "Lỗi PIN2 của Card Dell DW5821e — bấm 'Sửa lỗi 4G & SMS' để tự khắc phục!"
    if 'pin required' in comb or 'pin_failed' in comb or 'unable to verify pin' in comb:
        return True, "SIM đang yêu cầu mã PIN (PIN1) hoặc sai mã PIN — nhập đúng mã PIN trong tab 'Cấu hình & AT'."
    if 'sim not inserted' in comb or 'no_sim' in comb or 'sim_not_inserted' in comb or 'subscriberid' in comb and 'not ready' in comb:
        return True, "Card 4G chưa nhận SIM (SIM not inserted / chưa sẵn sàng). Kiểm tra lại khe SIM và tiếp xúc."
    if 'umbim: not found' in comb or 'uqmi: not found' in comb or 'gcom: not found' in comb or 'protocol not supported' in comb:
        return True, f"Thiếu gói quay số cho chế độ {proto.upper()} (umbim/uqmi/comgt). Vào tab 'Card 4G & Driver' để cài driver còn thiếu."
    if 'radio' in comb and ('off' in comb or 'disabled' in comb or 'low power' in comb):
        return True, "Sóng RF trên Card 4G đang tắt (chế độ máy bay / FCC Lock) — bấm '🔧 Sửa lỗi 4G & SMS' để bật AT+CFUN=1."
    if 'not registered' in comb or 'registration' in comb and ('failed' in comb or 'denied' in comb):
        return True, "Modem chưa đăng ký được với trạm sóng nhà mạng (Registration denied/failed). Kiểm tra SIM còn hạn, sóng 4G & ăng-ten."
    if 'attach failed' in comb or 'packet service' in comb and 'failed' in comb:
        return True, "Không gắn được dịch vụ dữ liệu gói 4G (Attach failed) — kiểm tra SIM có đăng ký gói Data 4G hoặc thử khởi động lại card."
    if any(k in comb for k in ('mbim_connect_failed', 'connect failed', 'call_failed', 'policy mismatch', 'no_cid', 'invalid_apn', 'activation failed')):
        return True, "Nhà mạng từ chối kết nối Data (Connect failed) — kiểm tra lại đúng APN (Viettel: v-internet, Vina: m3-world, Mobi: m-wap) và gói cước Data trên SIM!"
    if 'bringup failed' in comb or 'setup_failed' in comb or 'teardown' in comb and 'failed' in comb:
        return True, "Quay số 4G thất bại (bringup failed) — xem chi tiết dòng log bên dưới để biết bước bị lỗi."
    if 'timeout' in comb or 'timed out' in comb:
        return True, "Quá thời gian chờ Card 4G phản hồi (timeout) — cổng /dev/cdc-wdm0 có thể đang kẹt, hãy thử 'Khởi động lại Card 4G'."
    if errors:
        return True, f"Hệ thống báo lỗi kết nối 4G: {', '.join(str(x) for x in errors)}"
    return False, ""


def lte_conn_log(lines=25):
    """Đọc trạng thái kết nối 4G + log thực tế gần nhất từ OpenWrt (netifd/mbim/qmi/pppd) kèm phân tích lỗi."""
    st = wwan_merged_status()
    proto = uci('get', 'network.wwan.proto')
    dev = uci('get', 'network.wwan.device')
    errs = []
    for e in (st.get('errors') or []):
        if isinstance(e, dict):
            errs.append(str(e.get('code') or e.get('subsystem') or e))
        elif e:
            errs.append(str(e))
    up = bool(st.get('up'))
    pending = bool(st.get('pending'))
    ip = (st.get('ipv4-address') or [{}])[0].get('address', '')
    gw = _gw_of(st)
    log_txt = run_cmd(f"logread 2>/dev/null | grep -iE 'wwan|mbim|qmi|umbim|uqmi|ncm|pppd|chat|cdc-wdm' | tail -n {int(lines)}")
    failed, reason = (False, '') if up else _analyze_lte_conn_log(log_txt, errs, proto, dev)
    return {
        "ok": True,
        "configured": bool(proto),
        "proto": proto,
        "device": dev,
        "up": up,
        "pending": pending,
        "ip": ip,
        "gw": gw,
        "errors": errs,
        "failed": failed,
        "reason": reason,
        "log": log_txt,
    }


def lte_status():
    st = wwan_merged_status()
    proto, dev = uci('get', 'network.wwan.proto'), uci('get', 'network.wwan.device')
    errs = []
    for e in (st.get('errors') or []):
        if isinstance(e, dict):
            errs.append(str(e.get('code') or e.get('subsystem') or e))
        elif e:
            errs.append(str(e))
    o = {
        "configured": bool(proto),
        "proto": proto,
        "device": dev,
        "up": bool(st.get('up')),
        "pending": bool(st.get('pending')),
        "l3": st.get('l3_device', ''),
        "ip": (st.get('ipv4-address') or [{}])[0].get('address', ''),
        "gw": _gw_of(st),
        "dns": st.get('dns-server', []),
        "uptime": st.get('uptime', 0),
        "active": active_wan()['name'] == 'wwan',
        "failover_active": FO['active'],
        "rx": 0,
        "tx": 0,
        "conflict": False,
        "errors": errs,
        "conn_reason": "",
        "conn_log": "",
    }
    if o['l3']:
        o['rx'], o['tx'] = read_netdev(o['l3'])
    pre, _ = lan_net()
    if o['ip'] and o['ip'].rsplit('.', 1)[0] == pre:
        o['conflict'] = True

    if o['configured'] and not o['up']:
        clog = run_cmd("logread 2>/dev/null | grep -iE 'wwan|mbim|qmi|umbim|uqmi|ncm|pppd|chat|cdc-wdm' | tail -n 15")
        _, reason = _analyze_lte_conn_log(clog, errs, proto, dev)
        o['conn_log'] = clog
        o['conn_reason'] = reason

    # Thu thập đầy đủ IMEI, IMSI, ICCID, Model, Sóng chi tiết (truyền wwan_up/pending để KHÔNG làm sập phiên MBIM!)
    try:
        o['modem'] = modem_full_info(proto=proto, dev=dev, gw=o['gw'], wwan_up=o['up'], wwan_pending=o['pending'])
    except Exception:
        o['modem'] = {}

    _update_dash_from_status(o)
    return o


def _update_dash_from_status(st_obj):
    m = st_obj.get('modem') or {}
    present = bool(
        st_obj.get('configured')
        or m.get('imei')
        or m.get('model')
        or m.get('operator')
        or m.get('at_port')
        or (m.get('sources') or [])
    )
    LTE_DASH_CACHE.update(
        present=present,
        up=bool(st_obj.get('up')),
        operator=m.get('operator', ''),
        net_type=m.get('net_type', ''),
        band=m.get('band', ''),
        rsrp=m.get('rsrp'),
        sinr=m.get('sinr'),
        rssi=m.get('rssi'),
        bars=int(m.get('bars') or 0),
        ip=st_obj.get('ip', ''),
        imei=m.get('imei', ''),
        model=' '.join(x for x in (m.get('manufacturer', ''), m.get('model', '')) if x).strip(),
        ts=time.time(),
    )


def _update_dash_from_sms(res):
    if not isinstance(res, dict) or not res.get('ok'):
        return
    msgs = res.get('messages') or []
    unread = sum(1 for x in msgs if x.get('unread'))
    latest = None
    if msgs:
        m0 = msgs[0]
        latest = {
            "sender": str(m0.get('sender', ''))[:40],
            "time": str(m0.get('time', ''))[:32],
            "text": str(m0.get('text', ''))[:120],
            "unread": bool(m0.get('unread')),
        }
    LTE_DASH_CACHE.update(
        sms_total=len(msgs),
        sms_unread=unread,
        sms_latest=latest,
        ts=time.time(),
    )


def get_lte_dash_cache():
    return dict(LTE_DASH_CACHE)


def lte_dash_refresh(include_sms=False):
    """Làm mới nhanh cache sóng 4G & số SMS chưa đọc ở luồng nền (không làm chậm /api/realtime)."""
    try:
        st = lte_status()
        if include_sms and (st.get('modem') or {}).get('sms_capable'):
            proto, dev, gw = st.get('proto', ''), st.get('device', ''), st.get('gw', '')
            res = sms_list(proto, dev, gw)
            _update_dash_from_sms(res)
    except Exception:
        pass


def lte_view():
    c, g = lte_cfg(), (lambda k: uci('get', f'network.wwan.{k}'))
    proto = g('proto')
    return {
        "configured": bool(proto), "mode": proto or 'dhcp', "device": g('device'),
        "apn": g('apn'), "user": g('username'), "pass": g('password'), "pin": g('pincode'),
        "auth": g('auth') or 'none', "pdptype": g('pdptype') or 'ipv4',
        "role": c.get('role', 'backup'), "failover": bool(c.get('failover')),
    }


def _current_modem_ctx():
    st = wwan_merged_status()
    return uci('get', 'network.wwan.proto'), uci('get', 'network.wwan.device'), _gw_of(st)


# ---- Actions ----

def act_lte_scan(d):
    return {"ok": True, **lte_scan()}


def act_lte_status(d):
    return {"ok": True, "st": lte_status(), "cfg": lte_view()}


def act_lte_save(d):
    mode, dev = d.get('mode'), str(d.get('device', '')).strip()
    if mode not in ('dhcp', 'qmi', 'mbim', 'ncm', '3g'):
        return bad("Chế độ 4G không hợp lệ")
    if mode == 'dhcp':
        if not re.match(r'^[\w.-]{1,15}$', dev):
            return bad("Tên giao diện mạng không hợp lệ (ví dụ usb0, eth1, wwan0)")
        if dev in (uci('get', 'network.wan.device'), uci('get', 'network.wan.ifname'), 'lo'):
            return bad("Giao diện này đang là WAN cáp, hãy chọn giao diện 4G khác")
        drv = _drv(f'/sys/class/net/{dev}/device')
        if drv in ('cdc_mbim', 'qmi_wwan', 'huawei_cdc_ncm'):
            rec = 'MBIM' if drv == 'cdc_mbim' else ('QMI' if drv == 'qmi_wwan' else 'NCM')
            return bad(f"Giao diện {dev} dùng driver {drv} — KHÔNG thể kết nối bằng DHCP trực tiếp! Hãy chọn loại kết nối {rec} với thiết bị /dev/cdc-wdm0.")
    elif not re.match(r'^/dev/[\w./-]{1,40}$', dev):
        return bad("Thiết bị phải dạng /dev/cdc-wdm0, /dev/wwan0mbim0 hoặc /dev/ttyUSB0")
    apn = str(d.get('apn', '')).strip() or 'internet'
    if not re.match(r'^[\w.@:-]{1,64}$', apn):
        return bad("APN không hợp lệ")
    user, pw, pin = str(d.get('user', '')), str(d.get('pass', '')), str(d.get('pin', '')).strip()
    if not all(re.match(r'^[^\r\n\x00]{0,64}$', x) for x in (user, pw)):
        return bad("Tài khoản/mật khẩu APN không hợp lệ")
    if pin and not re.match(r'^\d{4,8}$', pin):
        return bad("PIN phải gồm 4-8 chữ số")
    auth, pdp, role = d.get('auth', 'none'), d.get('pdptype', 'ipv4'), d.get('role', 'backup')
    if auth not in ('none', 'pap', 'chap', 'both') or pdp not in ('ipv4', 'ipv6', 'ipv4v6') or role not in ('backup', 'primary'):
        return bad("Tùy chọn không hợp lệ")
    metric = 20 if role == 'backup' else 5

    if mode == 'mbim':
        patched, pmsg = patch_openwrt_mbim_pin2()
        if patched:
            log(pmsg)
    uci('delete', 'network.wwan')
    uci('set', 'network.wwan=interface')
    uci('set', 'network.wwan.auto=1')
    uci('set', f'network.wwan.proto={mode}')
    uci('set', f'network.wwan.device={dev}')
    uci('set', f'network.wwan.metric={metric}')
    uci('set', 'network.wwan.defaultroute=1')
    uci('set', 'network.wwan.peerdns=1')
    if mode != 'dhcp':
        uci('set', f'network.wwan.apn={apn}')
        uci('set', 'network.wwan.delay=2')
        if user:
            uci('set', f'network.wwan.username={user}')
        if pw:
            uci('set', f'network.wwan.password={pw}')
        if pin:
            uci('set', f'network.wwan.pincode={pin}')
        if mode == '3g':
            uci('set', 'network.wwan.service=umts')
        else:
            if auth != 'none':
                uci('set', f'network.wwan.auth={auth}')
            uci('set', f'network.wwan.pdptype={pdp}')
            uci('set', 'network.wwan.dhcpv6=0')
            if mode == 'mbim':
                # Dùng IP trực tiếp từ `umbim config` (tránh lỗi Dell DW5821e / Snapdragon X20 treo udhcpc trên raw-IP)
                uci('set', 'network.wwan.dhcp=0')
            elif mode == 'qmi':
                uci('set', 'network.wwan.autoconnect=1')
        # Đồng bộ luôn PDP context #1 trên cổng AT (nếu có) để modem gắn đúng APN nhà mạng
        try:
            at_p = find_at_port()
            if at_p:
                pt = 'IPV4V6' if pdp == 'ipv4v6' else ('IPV6' if pdp == 'ipv6' else 'IP')
                at_send(at_p, f'AT+CGDCONT=1,"{pt}","{apn}"', 1.8)
        except Exception:
            pass
    if role == 'backup' and not uci('get', 'network.wan.metric'):
        uci('set', 'network.wan.metric=10')
    uci('commit', 'network')
    fw = fw_add_wwan()
    lte_save_cfg({"role": role, "failover": bool(d.get('failover')) and role == 'backup', "mode": mode})
    later("/etc/init.d/network reload; sleep 3; ifup wwan" + ("; /etc/init.d/firewall reload" if fw else ""), 1)
    reapply_later(30)
    return good("Đã lưu cấu hình 4G, đang kết nối… (khoảng 10-40 giây)")


def _heal_wwan_device(proto):
    """Tự kiểm tra & sửa lại đường dẫn thiết bị 4G (ví dụ /dev/cdc-wdm0 -> /dev/cdc-wdm1) để tránh lỗi NO_DEVICE."""
    if proto not in ('mbim', 'qmi', 'ncm'):
        return ''
    cur = uci('get', 'network.wwan.device')
    if cur and os.path.exists(cur):
        return ''
    want_drv = {'mbim': 'cdc_mbim', 'qmi': 'qmi_wwan', 'ncm': 'huawei_cdc_ncm'}.get(proto, '')
    cands = sorted(glob.glob('/dev/cdc-wdm*'))
    pick = ''
    for c in cands:
        if _drv(f'/sys/class/usbmisc/{os.path.basename(c)}/device') == want_drv:
            pick = c
            break
    if not pick and cands:
        pick = cands[0]
    if not pick:
        ww = sorted(glob.glob(f'/dev/wwan*{proto}*'))
        if ww:
            pick = ww[0]
    if pick and pick != cur:
        uci('set', f'network.wwan.device={pick}')
        uci('commit', 'network')
        log(f"Đã tự cập nhật thiết bị 4G wwan: {cur or '(trống)'} -> {pick}")
        return pick
    return ''


def act_lte_conn_log(d):
    return lte_conn_log(lines=28)


def act_lte_ctl(d):
    op = d.get('op')
    if op == 'up':
        proto = uci('get', 'network.wwan.proto')
        if not proto:
            return bad("Chưa cấu hình 4G (wwan). Hãy vào tab 'Cấu hình & AT' chọn chế độ & APN rồi bấm Lưu trước!")
        if proto == 'mbim':
            patched, pmsg = patch_openwrt_mbim_pin2()
            if patched:
                log(pmsg)
        healed = _heal_wwan_device(proto)
        fw_add_wwan()
        # Luôn ifdown trước ifup để xóa trạng thái khóa proto_block_restart (NO_DEVICE / PIN_FAILED) của netifd!
        later("ifdown wwan; sleep 1; /etc/init.d/network reload; sleep 1; ifup wwan", 0)
        extra = f" (đã tự đổi cổng sang {healed})" if healed else ""
        return good(f"Đang kết nối 4G{extra}… (đang theo dõi log kết nối)")
    if op == 'down':
        later("ifdown wwan", 0)
        return good("Đã ngắt 4G")
    if op == 'restart':
        proto = uci('get', 'network.wwan.proto')
        if not proto:
            return bad("Chưa cấu hình 4G (wwan). Hãy vào tab 'Cấu hình & AT' lưu cấu hình trước!")
        if proto == 'mbim':
            patched, pmsg = patch_openwrt_mbim_pin2()
            if patched:
                log(pmsg)
        _heal_wwan_device(proto)
        fw_add_wwan()
        later("ifdown wwan; sleep 2; /etc/init.d/network reload; sleep 1; ifup wwan", 0)
        return good("Đang kết nối lại 4G… (đang theo dõi log kết nối)")
    if op == 'modeswitch':
        if not shutil.which('usbmode'):
            return bad("Chưa cài usb-modeswitch — bấm 'Tự động cài driver còn thiếu' bên dưới")
        out = run(['usbmode', '-s'], 20)
        return {"ok": True, "msg": "Đã chạy usbmode. Chờ vài giây rồi bấm Quét Card 4G", "out": out}
    if op == 'remove':
        uci('delete', 'network.wwan')
        uci('commit', 'network')
        lte_save_cfg({})
        later("/etc/init.d/network reload", 1)
        reapply_later(20)
        return good("Đã xóa cấu hình 4G")
    return bad("Thao tác không hợp lệ")


def build_eko_feed_shell():
    """Sinh đoạn shell tự động thêm thư viện https://dl.eko.one.pl/openwrt-21.02/packages/<ARCH>
    và hàm `install_pkg_smart` tự fallback tải trực tiếp file .ipk từ eko.one.pl nếu kho gốc không có (như sms-tool).
    """
    return f"""
ARCH=$(sed -n "s/^DISTRIB_ARCH='\\(.*\\)'/\\1/p" /etc/openwrt_release 2>/dev/null | head -n1)
[ -z "$ARCH" ] && ARCH=$(opkg print-architecture 2>/dev/null | awk '$2 != "all" && $2 != "noarch" {{a=$2}} END{{print a}}')
EKO_URL="{EKO_FEED_BASE}/$ARCH"
if [ -n "$ARCH" ] && [ -d /etc/opkg ]; then
  if ! grep -q "dl.eko.one.pl/openwrt-21.02/packages" /etc/opkg/customfeeds.conf 2>/dev/null; then
    echo "src/gz eko1 $EKO_URL" >> /etc/opkg/customfeeds.conf
    echo "== Đã thêm thư viện mở rộng eko.one.pl: $EKO_URL"
  fi
fi
install_eko_ipk() {{
  P="$1"
  [ -z "$ARCH" ] && return 1
  echo "   -> Tìm gói '$P' trong thư viện eko.one.pl ($EKO_URL)..."
  IDX="/tmp/.eko_pkgs_$ARCH"
  if [ ! -s "$IDX" ]; then
    curl -fsSL -m 25 "$EKO_URL/Packages.gz" 2>/dev/null | gzip -dc > "$IDX" 2>/dev/null || curl -fsSL -m 25 "$EKO_URL/Packages" -o "$IDX" 2>/dev/null
  fi
  [ ! -s "$IDX" ] && return 1
  FN=$(awk -v pkg="$P" '$1=="Package:"{{ok=($2==pkg)}} ok && $1=="Filename:"{{print $2; exit}}' "$IDX")
  [ -z "$FN" ] && return 1
  echo "   -> Tải trực tiếp $FN từ eko.one.pl..."
  curl -fsSL -m 40 "$EKO_URL/$FN" -o "/tmp/.eko_dl.ipk" || return 1
  opkg install "/tmp/.eko_dl.ipk" --force-depends
  RC=$?
  rm -f "/tmp/.eko_dl.ipk"
  return $RC
}}
"""


def patch_openwrt_mbim_pin2(mbim_sh='/lib/netifd/proto/mbim.sh'):
    """Vá lỗi kinh điển trên OpenWrt + Dell DW5821e (Foxconn T77W968):
    `umbim pinstate` trả về `required pin: 3 - pin2` (PIN2 chỉ dùng cho FDN, không khóa mạng 4G),
    nhưng `/lib/netifd/proto/mbim.sh` gốc hiểu nhầm là 'PIN required' và hủy kết nối lặp vô hạn mỗi 15s!
    """
    if not os.path.isfile(mbim_sh):
        return False, "Không có /lib/netifd/proto/mbim.sh"
    try:
        with open(mbim_sh, 'r', encoding='utf-8', errors='ignore') as f:
            txt = f.read()
        if 'KHANH_DW5821E_PIN2_FIX' in txt:
            return False, "Đã vá lỗi PIN2 trong mbim.sh trước đó"

        def _repl(m):
            ind, cmd = m.group(1), m.group(2).strip()
            return (
                f'{ind}# KHANH_DW5821E_PIN2_FIX: bo qua loi PIN2 (required pin: 3 - pin2) tren Dell DW5821e\n'
                f'{ind}_kh_po=$({cmd} 2>&1); _kh_prc=$?\n'
                f'{ind}echo "$_kh_po"\n'
                f'{ind}[ "$_kh_prc" -eq 0 ] || [ "$_kh_prc" -eq 3 ] || echo "$_kh_po" | grep -qi "pin2" || {{'
            )

        new_txt, n = re.subn(
            r'^([ \t]*)(umbim\b[^\n]*\bpinstate)[ \t]*\|\|[ \t]*\{[ \t]*$',
            _repl, txt, count=1, flags=re.M,
        )
        if not n:
            new_txt, n = re.subn(
                r'^([ \t]*)(umbim\b[^\n]*\bpinstate)[ \t]*\n[ \t]*\[[ \t]*"?\$\?"?[ \t]+-eq[ \t]+0[ \t]*\][ \t]*\|\|[ \t]*\{[ \t]*$',
                _repl, txt, count=1, flags=re.M,
            )
        if not n:
            return False, "Không tìm thấy đoạn kiểm tra pinstate cần vá trong mbim.sh"

        bak = mbim_sh + '.orig'
        if not os.path.exists(bak):
            with open(bak, 'w', encoding='utf-8') as bf:
                bf.write(txt)
        tmp = mbim_sh + '.tmp'
        with open(tmp, 'w', encoding='utf-8', newline='\n') as tf:
            tf.write(new_txt)
        os.chmod(tmp, 0o755)
        os.replace(tmp, mbim_sh)
        return True, "Đã vá lỗi PIN2 (required pin: 3 - pin2) trong /lib/netifd/proto/mbim.sh cho Dell DW5821e"
    except Exception as e:
        return False, f"Lỗi vá mbim.sh: {e}"


def act_lte_fix_dw5821e(d):
    """Gỡ usb-modeswitch & vá lỗi PIN2 trên mbim.sh cho Card Dell DW5821e (413c:81d7 / 413c:81e0 / 0489:e0b4)."""
    if shutil.which('apk'):
        out = run_cmd("apk del usb-modeswitch 2>&1")
    else:
        out = run_cmd("opkg remove usb-modeswitch --force-depends 2>&1")
    run_cmd("rm -f /etc/hotplug.d/usb/*usbmode* 2>/dev/null || true")
    patched, pmsg = patch_openwrt_mbim_pin2()
    LTE_DASH_CACHE['dw5821e_conflict'] = False
    later("/etc/init.d/network reload; sleep 2; ifup wwan", 1)
    extra = f" + {pmsg}" if patched else ""
    return {
        "ok": True,
        "msg": f"Đã gỡ usb-modeswitch{extra} cho Dell DW5821e! Nếu mới gỡ lần đầu hãy rút/cắm lại card hoặc reboot router rồi bấm Quét lại Card 4G.",
        "out": out,
    }


def act_lte_install(d):
    from proxy.smart_egress import open_temp_http_proxy, wan_direct_healthy

    kind = str(d.get('kind', 'auto'))
    lg = '/tmp/lte_install.log'
    try:
        if os.path.exists(lg) and '__DONE__' not in open(lg).read() and time.time() - os.path.getmtime(lg) < 900:
            return bad("Đang có tiến trình cài đặt chạy, hãy chờ xong")
    except Exception:
        pass

    pkg_list = []
    remove_list = []
    sc = lte_scan()
    has_dw = bool(sc.get('has_dw5821e'))

    if kind == 'auto':
        custom = d.get('pkgs')
        if isinstance(custom, list) and custom:
            pkg_list = [p for p in custom if PKG_RE.match(str(p))]
        else:
            pkg_list = [p for p in sc.get('missing_pkgs', []) if PKG_RE.match(str(p))]
            remove_list = [p for p in sc.get('conflict_pkgs', []) if PKG_RE.match(str(p))]
        if not pkg_list and not remove_list:
            return good("Tất cả driver cần thiết cho card 4G hiện tại đã đầy đủ và không có xung đột!")
    elif kind == 'all':
        pkg_list = list(USB_ALL_PKGS)
        if not has_dw:
            pkg_list.append('usb-modeswitch')
    elif kind in LTE_PKGS:
        if kind == 'modeswitch' and has_dw:
            return bad("Đang phát hiện Card Dell DW5821e — KHÔNG nên cài usb-modeswitch vì sẽ gây lỗi không nhận card!")
        keys = [kind] if kind in ('pcie', 'sms', 'modeswitch') else ['base', kind]
        pkg_list = list(dict.fromkeys(p for k in keys for p in LTE_PKGS[k].split()))
    else:
        return bad("Nhóm gói không hợp lệ")

    if has_dw:
        pkg_list = [p for p in pkg_list if p != 'usb-modeswitch']

    pkgs = ' '.join(pkg_list)
    apk = bool(shutil.which('apk'))
    upd, inst, rem = ('apk update', 'apk add', 'apk del') if apk else ('opkg update', 'opkg install', 'opkg remove --force-depends')

    proxy_env = ''
    cleanup = (lambda: None)
    via_note = 'WAN cáp'
    if not wan_direct_healthy():
        px_url, cleanup = open_temp_http_proxy()
        if px_url:
            proxy_env = f'export http_proxy="{px_url}" https_proxy="{px_url}" HTTP_PROXY="{px_url}" HTTPS_PROXY="{px_url}"\n'
            via_note = 'Proxy/VPN dự phòng'

    rem_cmd = ''
    for rp in remove_list:
        rem_cmd += f'echo "== Gỡ gói xung đột: {rp}"; {rem} {rp} || true\n'

    eko_block = '' if apk else build_eko_feed_shell()
    inst_loop = ''
    if pkg_list:
        if apk:
            inst_loop = f'for p in {pkgs}; do echo "== Cài $p"; {inst} $p || echo "!! LỖI: không cài được $p"; done\n'
        else:
            inst_loop = (
                f'for p in {pkgs}; do\n'
                f'  echo "== Cài $p"\n'
                f'  {inst} $p || install_eko_ipk "$p" || echo "!! LỖI: không cài được $p"\n'
                f'done\n'
            )

    sh = (
        f'{proxy_env}(\n'
        f'echo "== Đường tải: {via_note}"\n'
        f'{rem_cmd}'
        f'{eko_block}'
        f'echo "== Cập nhật danh sách gói (kèm kho eko.one.pl)"\n'
        f'{upd} || true\n'
        f'{inst_loop}'
        f'rm -f /tmp/.eko_pkgs_*\n'
        f'echo \'__DONE__\'\n'
        f') > {lg} 2>&1\n'
    )
    sc_path = '/tmp/.khanh_lte_install.sh'
    with open(sc_path, 'w') as file_out:
        file_out.write(sh)

    def _run_and_cleanup():
        try:
            subprocess.call(f"sh {sc_path}", shell=True)
        finally:
            cleanup()

    threading.Thread(target=_run_and_cleanup, daemon=True).start()
    desc = []
    if remove_list:
        desc.append(f"gỡ {len(remove_list)} gói xung đột ({', '.join(remove_list)})")
    if pkg_list:
        desc.append(f"cài {len(pkg_list)} gói driver 4G")
    return good(f"Đang {' & '.join(desc)} ({via_note})…")


def act_lte_log(d):
    t = run_cmd("tail -n 80 /tmp/lte_install.log") or "(chưa có log)"
    return {"ok": True, "out": t, "done": '__DONE__' in t}


def _load_sms_sent():
    try:
        raw = read_text(SMS_SENT_DB)
        if raw:
            obj = json.loads(raw)
            if isinstance(obj, list):
                return obj
    except Exception:
        pass
    return []


def _save_sms_sent(items):
    try:
        write_private(SMS_SENT_DB, json.dumps(items[:100], ensure_ascii=False))
    except Exception:
        pass


def _record_sent_sms(phone, text):
    items = _load_sms_sent()
    items.insert(0, {
        "id": str(int(time.time() * 1000)),
        "to": str(phone or '').strip(),
        "time": format_gmt7(),
        "text": str(text or ''),
        "status": "Đã gửi",
        "source": "local",
    })
    _save_sms_sent(items)


def act_lte_sms_list(d):
    proto, dev, gw = _current_modem_ctx()
    res = sms_list(proto, dev, gw)
    raw_msgs = res.get('messages') or []
    inbox = [m for m in raw_msgs if m.get('box') != 'sent']
    modem_sent = [
        {
            "id": f"m_{m.get('storage', '')}_{m.get('index', '')}",
            "to": m.get('sender', ''),
            "time": m.get('time', ''),
            "text": m.get('text', ''),
            "status": "Đã gửi",
            "source": "modem",
            "index": m.get('index', ''),
            "storage": m.get('storage', ''),
        }
        for m in raw_msgs if m.get('box') == 'sent'
    ]
    local_sent = _load_sms_sent()
    seen = set()
    sent_all = []
    for s in local_sent + modem_sent:
        key = (s.get('to', ''), s.get('text', ''), s.get('time', '')[:12])
        if key in seen:
            continue
        seen.add(key)
        sent_all.append(s)

    out = dict(res)
    out['messages'] = inbox
    out['sent'] = sent_all
    _update_dash_from_sms(out)
    return out


def act_lte_sms_send(d):
    proto, dev, gw = _current_modem_ctx()
    phone = str(d.get('phone') or d.get('to') or '').strip()
    text = str(d.get('text', '')).strip()
    res = sms_send(phone, text, proto, dev, gw)
    if res and res.get('ok'):
        _record_sent_sms(phone, text)
    return res


def act_lte_sms_sent_del(d):
    sid = str(d.get('id', '')).strip()
    if sid == 'all':
        _save_sms_sent([])
        return good("Đã xóa toàn bộ hộp thư đi")
    items = [x for x in _load_sms_sent() if str(x.get('id', '')) != sid]
    _save_sms_sent(items)
    return good("Đã xóa tin nhắn khỏi hộp thư đi")


def act_lte_sms_del(d):
    proto, dev, gw = _current_modem_ctx()
    return sms_delete(d.get('index', ''), proto, dev, gw, storage=str(d.get('storage', '')).upper())


def act_lte_diag(d):
    proto = uci('get', 'network.wwan.proto')
    dev = uci('get', 'network.wwan.device')
    apn = uci('get', 'network.wwan.apn')
    res = modem_diagnose(proto=proto, dev=dev, apn=apn)
    st = wwan_merged_status()
    res['wwan_up'] = bool(st.get('up'))
    res['wwan_errors'] = st.get('errors') or []
    return res


def act_lte_fix_sms(d):
    """Sửa lỗi gửi/nhận SMS 4G (+CMS ERROR: 500 trên Dell DW5821e): bật CEMODE=2, SMSC, CGSMS=1, CNMI/CPMS & re-attach."""
    res = modem_fix_sms(reattach=True)
    if not res.get('ok'):
        return res
    proto = uci('get', 'network.wwan.proto')
    if res.get('reattached') and proto:
        _heal_wwan_device(proto)
        # Chờ 6 giây sau CFUN 0->1 để thiết bị /dev/cdc-wdm* & sóng ổn định hoàn toàn rồi mới ifup wwan (tránh NO_DEVICE!)
        later("ifdown wwan; sleep 2; /etc/init.d/network reload; sleep 1; ifup wwan", 6)
    steps = res.get('steps') or []
    diag = res.get('diag') or ''
    return {
        "ok": True,
        "msg": "Đã áp dụng sửa lỗi SMS 4G: " + " · ".join(steps[:4]) + (f" [{diag}]" if diag else ""),
        "steps": steps,
        "diag": diag,
    }


def act_lte_fix_conn(d):
    """Tự động sửa lỗi kết nối 4G & nhận/gửi SMS (vá PIN2, tự sửa NO_DEVICE, UCI mbim/qmi, firewall wwan_4, lệnh AT)."""
    proto = uci('get', 'network.wwan.proto')
    apn = uci('get', 'network.wwan.apn') or ''
    pdp = uci('get', 'network.wwan.pdptype') or 'ipv4'
    steps = []

    # 0. Vá lỗi kinh điển `required pin: 3 - pin2` trong /lib/netifd/proto/mbim.sh (Dell DW5821e)
    patched, pmsg = patch_openwrt_mbim_pin2()
    if patched:
        steps.append(pmsg)

    # 0b. Tự sửa đường dẫn thiết bị nếu bị NO_DEVICE (/dev/cdc-wdm0 đổi sang /dev/cdc-wdm1 hoặc trống)
    healed = _heal_wwan_device(proto)
    if healed:
        steps.append(f"Đã tự cập nhật cổng thiết bị sang {healed}")

    # 1. Sửa cấu hình UCI wwan cho MBIM/QMI (bỏ auth=none lỗi, bật dhcp=0 cho MBIM, thêm firewall wwan_4)
    if proto in ('mbim', 'qmi'):
        if uci('get', 'network.wwan.auth') == 'none':
            uci('delete', 'network.wwan.auth')
            steps.append("Đã xóa auth=none thừa trên wwan")
        if proto == 'mbim':
            uci('set', 'network.wwan.dhcp=0')
            uci('set', 'network.wwan.dhcpv6=0')
            steps.append("Đã đặt dhcp=0 (dùng IP tĩnh trực tiếp từ MBIM config)")
        uci('set', 'network.wwan.delay=2')
        uci('set', 'network.wwan.defaultroute=1')
        uci('set', 'network.wwan.peerdns=1')
        uci('commit', 'network')
    fw = fw_add_wwan()
    if fw:
        steps.append("Đã thêm wwan & wwan_4 vào firewall zone wan")

    # 2. Sửa cấu hình Modem & SMS qua cổng AT
    m_res = modem_fix_conn_sms(apn=apn, pdp=pdp)
    if m_res.get('ok'):
        steps.extend(m_res.get('steps') or [])
    elif m_res.get('error'):
        steps.append(f"Lưu ý AT: {m_res['error']}")

    # 3. Khởi động lại giao diện wwan
    if proto:
        later("/etc/init.d/network reload; sleep 2; ifdown wwan; sleep 2; ifup wwan" + ("; /etc/init.d/firewall reload" if fw else ""), 1)
        reapply_later(25)
        steps.append("Đang kết nối lại giao diện wwan (chờ 10-25 giây)…")

    return {"ok": True, "msg": "Đã áp dụng sửa lỗi 4G & SMS: " + " · ".join(steps[:4]), "steps": steps}


def act_lte_ussd(d):
    proto, dev, gw = _current_modem_ctx()
    return ussd_send(d.get('code', ''), proto, dev, gw)


def act_lte_rotate_ip(d):
    proto, dev, gw = _current_modem_ctx()
    return modem_rotate_ip(proto, dev, gw)


def act_lte_modem_reboot(d):
    proto, dev, gw = _current_modem_ctx()
    return modem_reboot(proto, dev, gw)


def act_lte_netmode(d):
    proto, dev, gw = _current_modem_ctx()
    return modem_set_netmode(str(d.get('mode', '')).lower(), proto, dev, gw)


def act_lte_at(d):
    return modem_at_raw(d.get('cmd', ''))


# ---- WAN <-> 4G Failover ----

def pingok(dev, ip):
    return run_rc(f"ping -c 1 -W 2 -I {shlex.quote(dev)} {ip}", 6) == 0


def lte_fo_restore(wd, gw):
    metric = uci('get', 'network.wan.metric') or '10'
    run_cmd(f"ip route replace default via {gw} dev {shlex.quote(wd)} metric {metric}")
    FO['active'] = False


def lte_failover_tick():
    c = lte_cfg()
    w, m = wan_info('wan'), wwan_merged_status()
    wd, gw = w.get('l3_device', ''), _gw_of(w)
    if not (w.get('up') and wd and gw):
        FO.update(active=False, fails=0)
        return
    if not (c.get('failover') and c.get('role', 'backup') == 'backup' and m.get('up')):
        if FO['active']:
            lte_fo_restore(wd, gw)
        FO['fails'] = 0
        return
    ok = False
    for t in FO_TARGETS:
        run_cmd(f"ip route replace {t}/32 via {gw} dev {shlex.quote(wd)} metric 1")
        if pingok(wd, t):
            ok = True
            break
    if ok:
        FO['fails'] = 0
        if FO['active']:
            lte_fo_restore(wd, gw)
    else:
        FO['fails'] += 1
        if FO['fails'] >= 3 and not FO['active']:
            run_cmd(f"ip route del default dev {shlex.quote(wd)}")
            FO['active'] = True

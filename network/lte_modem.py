"""Động cơ giao tiếp Card 4G/5G: AT Commands (thuần Python, không cần gói ngoài),
QMI (uqmi), MBIM (umbim), Huawei HiLink HTTP API và sms_tool.

Hỗ trợ:
- Đọc thông tin phần cứng & SIM: IMEI, IMSI, ICCID, MSISDN, Hãng, Model, Firmware, Trạng thái SIM, Nhiệt độ.
- Đọc mức sóng chi tiết: RSRP, RSRQ, SINR, RSSI, CSQ, số vạch sóng (0-5), Nhà mạng, Loại mạng (5G/4G/3G), Band, Cell ID.
- Quản lý SMS đầy đủ: Đọc hộp thư (giải mã UCS2 tiếng Việt + GSM-7 + HiLink XML + sms_tool), Gửi SMS, Xóa SMS.
- Gửi mã USSD (*101#, *102#, *098#...).
- Thao tác Card 4G: Đổi IP 4G (chế độ máy bay CFUN 0/1 hoặc HiLink dataswitch), Khởi động lại Card, Chuyển chế độ mạng (Auto/4G/5G/3G).
"""

import glob
import json
import os
import re
import select
import shutil
import subprocess
import threading
import time

try:
    import termios
except Exception:
    termios = None

from core.shell import log, run, run_cmd

AT_LOCK = threading.Lock()
_AT_PORT_CACHE = {"port": "", "t": 0.0}
_HL_TOK_CACHE = {"gw": "", "cookie": "", "token": "", "t": 0.0}
_SMS_INIT_TS = {"port": "", "t": 0.0}

_CMS_ERR_VN = {
    '302': 'Modem/SIM không cho phép thao tác này',
    '304': 'Sai định dạng PDU/Text SMS',
    '305': 'Sai tham số lệnh gửi SMS',
    '310': 'Chưa lắp SIM hoặc chưa nhận SIM',
    '311': 'SIM đang khóa mã PIN',
    '313': 'Lỗi SIM vật lý',
    '314': 'SIM đang bận',
    '321': 'Vị trí tin nhắn không hợp lệ',
    '322': 'Bộ nhớ SMS đã ĐẦY (hãy xóa bớt tin cũ)',
    '330': 'Thiếu số trung tâm tin nhắn (SMSC / AT+CSCA)',
    '331': 'Chưa đăng ký được sóng nhà mạng',
    '332': 'Quá thời gian chờ nhà mạng phản hồi',
    '500': 'Nhà mạng từ chối gửi SMS (thường do SIM data-only không hỗ trợ SMS, hết tiền, hoặc modem chỉ ở LTE mà chưa có CS/IMS SMS)',
}


def _explain_cms_error(raw):
    m = re.search(r'\+CMS ERROR:\s*(\d+)', str(raw or ''))
    if m:
        code = m.group(1)
        desc = _CMS_ERR_VN.get(code, '')
        return f"+CMS ERROR: {code}" + (f" ({desc})" if desc else '')
    m2 = re.search(r'\+CME ERROR:\s*([^\r\n]+)', str(raw or ''))
    if m2:
        return f"+CME ERROR: {m2.group(1).strip()}"
    return ''


def _setup_serial_raw(fd):
    if termios:
        attr = termios.tcgetattr(fd)
        attr[0] = 0  # iflag
        attr[1] = 0  # oflag
        attr[2] = (attr[2] & ~(termios.PARENB | termios.CSTOPB | termios.CSIZE)) | termios.CS8 | termios.CREAD | termios.CLOCAL
        attr[3] = 0  # lflag (raw, no echo, no canonical)
        try:
            attr[4] = termios.B115200
            attr[5] = termios.B115200
        except Exception:
            pass
        termios.tcsetattr(fd, termios.TCSANOW, attr)
        termios.tcflush(fd, termios.TCIOFLUSH)


# ---- Tiện ích giải mã / mã hóa UCS2 (tiếng Việt) & GSM ----

def _is_hex(s):
    return bool(s) and len(s) % 4 == 0 and bool(re.fullmatch(r'[0-9A-Fa-f]+', s))


def decode_ucs2_or_text(s):
    """Giải mã chuỗi UCS2 hex (thường dùng cho SMS/USSD tiếng Việt trên modem AT) hoặc trả nguyên văn."""
    s = str(s or '').strip().strip('"')
    if _is_hex(s):
        try:
            raw = bytes.fromhex(s)
            txt = raw.decode('utf-16-be', errors='strict')
            # Kiểm tra tránh nhầm chuỗi số hex ngắn bình thường (như "1234") với ký tự CJK lạ
            if len(s) >= 8 or any(ord(ch) > 127 or ch.isprintable() for ch in txt):
                if all(ch.isprintable() or ch in '\r\n\t' for ch in txt):
                    return txt
        except Exception:
            pass
    return s


def encode_ucs2(s):
    return str(s).encode('utf-16-be').hex().upper()


def rsrp_to_bars(rsrp=None, rssi=None, csq=None):
    if rsrp is not None:
        try:
            v = float(rsrp)
            return 5 if v >= -80 else 4 if v >= -90 else 3 if v >= -100 else 2 if v >= -110 else 1 if v >= -125 else 0
        except Exception:
            pass
    if rssi is not None:
        try:
            v = float(rssi)
            return 5 if v >= -65 else 4 if v >= -75 else 3 if v >= -85 else 2 if v >= -95 else 1 if v >= -109 else 0
        except Exception:
            pass
    if csq is not None:
        try:
            v = int(csq)
            if v == 99 or v <= 0:
                return 0
            return 5 if v >= 24 else 4 if v >= 18 else 3 if v >= 12 else 2 if v >= 6 else 1
        except Exception:
            pass
    return 0


def csq_to_rssi(csq):
    try:
        v = int(csq)
        if 0 <= v <= 31:
            return -113 + 2 * v
    except Exception:
        pass
    return None


# ---- Giao tiếp cổng nối tiếp AT thuần Python ----

def _has_dw5821e_usb():
    base = '/sys/bus/usb/devices'
    if not os.path.isdir(base):
        return False
    try:
        for n in os.listdir(base):
            if ':' in n or n.startswith('usb'):
                continue
            p = f'{base}/{n}'
            try:
                vid = open(p + '/idVendor').read().strip().lower()
                pid = open(p + '/idProduct').read().strip().lower()
                if f'{vid}:{pid}' in ('413c:81d7', '413c:81e0', '0489:e0b4', '0489:e0b5'):
                    return True
            except Exception:
                pass
    except Exception:
        pass
    return False


def _list_serial_candidates():
    ports = sorted(
        glob.glob('/dev/ttyUSB*')
        + glob.glob('/dev/ttyACM*')
        + glob.glob('/dev/wwan*at*')
    )
    is_dw = _has_dw5821e_usb()

    def _rank(p):
        if is_dw:
            # Dell DW5821e (Foxconn T77W968): cổng AT & SMS chính là /dev/ttyUSB1 (ttyUSB2 thường là GPS/NMEA)
            if p.endswith('ttyUSB1'):
                return (0, p)
            if p.endswith('ttyUSB0'):
                return (1, p)
            if p.endswith(('ttyUSB2', 'ttyUSB3', 'at0')):
                return (2, p)
            return (3, p)
        # Quectel / Sierra / SIMCom: ưu tiên ttyUSB2, ttyUSB3 trước ttyUSB0 (DM/GPS)
        if p.endswith(('ttyUSB2', 'ttyUSB3', 'at0')):
            return (0, p)
        if 'ttyACM' in p:
            return (1, p)
        return (2, p)
    return sorted(ports, key=_rank)


def at_send(port, cmd, timeout=2.5, wait_prompt=None):
    """Gửi 1 lệnh AT qua cổng serial và đọc phản hồi cho tới OK / ERROR / prompt."""
    if not port or not os.path.exists(port):
        return ''
    with AT_LOCK:
        fd = None
        try:
            fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            _setup_serial_raw(fd)

            payload = (cmd.strip() + '\r').encode('ascii', 'ignore')
            os.write(fd, payload)

            buf = bytearray()
            end = time.time() + timeout
            while time.time() < end:
                rem = max(0.05, end - time.time())
                r, _, _ = select.select([fd], [], [], min(0.25, rem))
                if not r:
                    continue
                try:
                    chunk = os.read(fd, 4096)
                except BlockingIOError:
                    continue
                if not chunk:
                    break
                buf.extend(chunk)
                txt = buf.decode('utf-8', 'ignore')
                if wait_prompt and wait_prompt in txt:
                    break
                if re.search(r'(?:^|\r|\n)(OK|ERROR|\+CME ERROR:.*|\+CMS ERROR:.*)(?:\r|\n|$)', txt):
                    break
            return buf.decode('utf-8', 'ignore').strip()
        except Exception as e:
            log(f"AT [{port}] {cmd}: {e!r}")
            return ''
        finally:
            if fd is not None:
                try:
                    os.close(fd)
                except Exception:
                    pass


def find_at_port(force=False):
    """Tự động tìm cổng serial AT đang phản hồi `AT -> OK`."""
    now = time.time()
    cached = _AT_PORT_CACHE['port']
    if not force and cached and os.path.exists(cached) and (now - _AT_PORT_CACHE['t']) < 120:
        return cached

    for p in _list_serial_candidates():
        out = at_send(p, 'AT', timeout=1.0)
        if 'OK' in out:
            _AT_PORT_CACHE.update(port=p, t=now)
            return p
    _AT_PORT_CACHE.update(port='', t=now)
    return ''


def _at_value_lines(raw, cmd_echo=''):
    """Lọc bỏ dòng echo lệnh, OK, ERROR và dòng trống từ phản hồi AT."""
    lines = []
    ce = cmd_echo.strip().upper()
    for line in str(raw or '').replace('\r', '\n').splitlines():
        s = line.strip()
        if not s or s == 'OK' or s == 'ERROR' or s.startswith(('+CME ERROR', '+CMS ERROR')):
            continue
        if ce and s.upper() == ce:
            continue
        lines.append(s)
    return lines


# ---- Huawei HiLink HTTP API (có tự động lấy Session + Verification Token) ----

def _hilink_session(gw, force=False):
    now = time.time()
    if not force and _HL_TOK_CACHE['gw'] == gw and _HL_TOK_CACHE['token'] and (now - _HL_TOK_CACHE['t']) < 30:
        return _HL_TOK_CACHE['cookie'], _HL_TOK_CACHE['token']
    out = run(['curl', '-s', '-m', '4', f'http://{gw}/api/webserver/SesTokInfo'], 6)
    m_ses = re.search(r'<SesInfo>([^<]+)</SesInfo>', out)
    m_tok = re.search(r'<TokInfo>([^<]+)</TokInfo>', out)
    if m_ses and m_tok:
        _HL_TOK_CACHE.update(gw=gw, cookie=m_ses.group(1), token=m_tok.group(1), t=now)
        return m_ses.group(1), m_tok.group(1)
    # Fallback cho dòng HiLink cũ dùng /api/webserver/token
    out2 = run(['curl', '-s', '-m', '4', f'http://{gw}/api/webserver/token'], 6)
    m_tok2 = re.search(r'<token>([^<]+)</token>', out2)
    tok = m_tok2.group(1) if m_tok2 else ''
    _HL_TOK_CACHE.update(gw=gw, cookie='', token=tok, t=now)
    return '', tok


def hilink_get(gw, path):
    cookie, tok = _hilink_session(gw)
    hdrs = []
    if cookie:
        hdrs += ['-H', f'Cookie: {cookie}']
    if tok:
        hdrs += ['-H', f'__RequestVerificationToken: {tok}']
    return run(['curl', '-s', '-m', '5', *hdrs, f'http://{gw}/api/{path}'], 7)


def hilink_post(gw, path, xml_body):
    cookie, tok = _hilink_session(gw, force=True)
    hdrs = ['-H', 'Content-Type: application/xml']
    if cookie:
        hdrs += ['-H', f'Cookie: {cookie}']
    if tok:
        hdrs += ['-H', f'__RequestVerificationToken: {tok}']
    return run(['curl', '-s', '-m', '7', *hdrs, '-d', xml_body, f'http://{gw}/api/{path}'], 10)


def _xml_map(xml_text):
    out = {}
    if '<response>' in str(xml_text):
        for k, v in re.findall(r'<(\w+)>([^<]*)</\1>', xml_text):
            out.setdefault(k, v.strip())
    return out


# ---- Thu thập thông tin đầy đủ Card 4G (IMEI, IMSI, ICCID, Sóng, Band, Cell ID, Nhiệt độ) ----

def _parse_at_serving_cell(raw):
    """Phân tích lệnh `AT+QENG="servingcell"` (Quectel) hoặc `AT!GSTATUS?` (Sierra) hoặc `AT+CPSI?` (SIMCom)."""
    info = {}
    txt = str(raw or '')
    # Quectel: +QENG: "servingcell","NOCONN","LTE","FDD",452,04,1A2B3C,123,1850,3,5,5,1234,-85,-9,-58,15,...
    m = re.search(r'\+QENG:\s*"servingcell"[^\n]+', txt)
    if m:
        parts = [x.strip().strip('"') for x in m.group(0).split(',')]
        if len(parts) >= 16:
            rat = parts[2].upper()
            info['net_type'] = '5G NR' if 'NR' in rat else ('4G LTE' if 'LTE' in rat else rat)
            if rat == 'LTE':
                info['cell_id'] = parts[6]
                info['pci'] = parts[7]
                if parts[9].isdigit():
                    info['band'] = f"B{parts[9]}"
                for idx, k in ((13, 'rsrp'), (14, 'rsrq'), (15, 'rssi'), (16, 'sinr')):
                    if idx < len(parts) and re.fullmatch(r'-?\d+', parts[idx]):
                        info[k] = int(parts[idx])
            elif 'NR' in rat and len(parts) >= 15:
                info['cell_id'] = parts[6]
                if parts[10].isdigit():
                    info['band'] = f"n{parts[10]}"
                for idx, k in ((12, 'rsrp'), (13, 'rsrq'), (14, 'sinr')):
                    if idx < len(parts) and re.fullmatch(r'-?\d+', parts[idx]):
                        info[k] = int(parts[idx])
    # SIMCom: +CPSI: LTE,Online,452-04,0x1234,123456,123,EUTRAN-BAND3,1850,5,5,-9,-85,-58,15
    m2 = re.search(r'\+CPSI:\s*([^\r\n]+)', txt)
    if m2 and not info:
        parts = [x.strip() for x in m2.group(1).split(',')]
        if len(parts) >= 12:
            info['net_type'] = '4G LTE' if 'LTE' in parts[0].upper() else parts[0]
            info['cell_id'] = parts[4]
            bm = re.search(r'BAND(\d+)', parts[6], re.I)
            if bm:
                info['band'] = f"B{bm.group(1)}"
            if re.fullmatch(r'-?\d+', parts[10]):
                info['rsrq'] = int(parts[10])
            if re.fullmatch(r'-?\d+', parts[11]):
                info['rsrp'] = int(parts[11])
            if len(parts) > 12 and re.fullmatch(r'-?\d+', parts[12]):
                info['rssi'] = int(parts[12])
    return info


def modem_full_info(proto='', dev='', gw='', wwan_up=False, wwan_pending=False):
    """Đọc toàn bộ thông tin Card 4G & SIM + Mức sóng từ mọi nguồn khả dụng (AT, QMI, MBIM, HiLink).
    QUAN TRỌNG: Tuyệt đối KHÔNG gọi `umbim` (không có -n) khi proto='mbim' đang hoạt động hoặc đã có cổng AT,
    vì `umbim` gửi MBIM_CLOSE vào /dev/cdc-wdm0 làm sập phiên dữ liệu 4G của netifd!
    """
    info = {
        "manufacturer": "", "model": "", "firmware": "",
        "imei": "", "imsi": "", "iccid": "", "msisdn": "",
        "sim_status": "", "operator": "", "net_type": "",
        "band": "", "cell_id": "", "pci": "", "temp": "",
        "rsrp": None, "rsrq": None, "sinr": None, "rssi": None, "csq": None, "bars": 0,
        "at_port": "", "sources": [], "sms_capable": False,
        "cfun": None, "reg_cs": None, "reg_lte": None, "cgatt": None,
    }

    # Tìm cổng AT trước để ưu tiên đọc an toàn (không tranh chấp /dev/cdc-wdm0 với MBIM/QMI!)
    at_port = find_at_port()

    # 1. Nguồn Huawei HiLink (nếu đang chạy dhcp và gateway trả lời XML HiLink)
    if proto == 'dhcp' and gw:
        dev_info = _xml_map(hilink_get(gw, 'device/information'))
        sig_info = _xml_map(hilink_get(gw, 'device/signal'))
        plmn = _xml_map(hilink_get(gw, 'net/current-plmn'))
        mon = _xml_map(hilink_get(gw, 'monitoring/status'))
        if dev_info or sig_info:
            info['sources'].append('HiLink')
            info['sms_capable'] = True
            info['manufacturer'] = 'Huawei'
            info['model'] = dev_info.get('DeviceName', '')
            info['firmware'] = dev_info.get('SoftwareVersion', '')
            info['imei'] = dev_info.get('Imei', '')
            info['imsi'] = dev_info.get('Imsi', '')
            info['iccid'] = dev_info.get('Iccid', '') or dev_info.get('iccid', '')
            info['msisdn'] = dev_info.get('Msisdn', '')
            info['operator'] = plmn.get('FullName', '') or plmn.get('ShortName', '')
            info['cell_id'] = sig_info.get('cell_id', '')
            info['pci'] = sig_info.get('pci', '')
            if sig_info.get('band'):
                info['band'] = f"B{sig_info['band']}" if sig_info['band'].isdigit() else sig_info['band']
            for k, sk in (('rsrp', 'rsrp'), ('rsrq', 'rsrq'), ('sinr', 'sinr'), ('rssi', 'rssi')):
                m = re.search(r'-?\d+', str(sig_info.get(sk, '')))
                if m:
                    info[k] = int(m.group(0))
            nt_map = {'19': '4G LTE', '101': '4G LTE', '1011': '4G LTE-A', '111': '5G NR', '7': '3G HSPA', '4': '3G WCDMA', '1': '2G GSM'}
            info['net_type'] = nt_map.get(mon.get('CurrentNetworkType', ''), mon.get('CurrentNetworkType', ''))
            sim_map = {'1': 'Sẵn sàng (READY)', '0': 'Không có SIM', '255': 'Lỗi SIM'}
            info['sim_status'] = sim_map.get(mon.get('SimStatus', ''), '')
            if mon.get('SignalIcon', '').isdigit():
                info['bars'] = min(5, int(mon['SignalIcon']))

    # 2. Nguồn QMI (`uqmi` với timeout ngắn, bỏ qua khi wwan đang quay số để tránh khóa cổng)
    if proto == 'qmi' and not wwan_pending and shutil.which('uqmi') and dev.startswith('/dev/') and os.path.exists(dev):
        info['sources'].append('QMI')
        try:
            sig = json.loads(run(['uqmi', '-t', '2000', '-d', dev, '--get-signal-info'], 4) or '{}')
            if isinstance(sig, dict):
                if sig.get('type'):
                    info['net_type'] = info['net_type'] or str(sig['type']).upper()
                for k, qk in (('rsrp', 'rsrp'), ('rsrq', 'rsrq'), ('sinr', 'snr'), ('rssi', 'rssi')):
                    if info[k] is None and sig.get(qk) is not None:
                        info[k] = sig[qk]
        except Exception:
            pass
        try:
            srv = json.loads(run(['uqmi', '-t', '2000', '-d', dev, '--get-serving-system'], 4) or '{}')
            if isinstance(srv, dict) and not info['operator']:
                info['operator'] = srv.get('plmn_description') or (
                    f"{srv['plmn_mcc']}-{srv['plmn_mnc']}" if srv.get('plmn_mcc') is not None else ''
                )
        except Exception:
            pass
        for arg, field in (('--get-imei', 'imei'), ('--get-imsi', 'imsi'), ('--get-iccid', 'iccid'), ('--get-msisdn', 'msisdn')):
            if not info[field]:
                val = run(['uqmi', '-t', '2000', '-d', dev, arg], 4).strip().strip('"')
                if re.fullmatch(r'[0-9+]{6,22}', val):
                    info[field] = val
        try:
            pin = json.loads(run(['uqmi', '-t', '2000', '-d', dev, '--get-pin-status'], 4) or '{}')
            if isinstance(pin, dict) and pin.get('pin1_status'):
                info['sim_status'] = info['sim_status'] or str(pin['pin1_status'])
        except Exception:
            pass

    # 3. Nguồn MBIM (`umbim`): CHỈ gọi khi KHÔNG có cổng AT VÀ wwan đang tắt hoàn toàn!
    # Lý do: `umbim` gửi MBIM_OPEN + MBIM_CLOSE vào /dev/cdc-wdm0 -> làm ngắt kết nối 4G của netifd!
    if proto == 'mbim' and not at_port and not wwan_up and not wwan_pending and shutil.which('umbim') and dev.startswith('/dev/') and os.path.exists(dev):
        info['sources'].append('MBIM')
        caps = run(['umbim', '-d', dev, 'caps'], 5)
        m = re.search(r'deviceid:\s*([0-9]{14,17})', caps, re.I)
        if m and not info['imei']:
            info['imei'] = m.group(1)
        m_fw = re.search(r'firmwareinfo:\s*(.+)', caps, re.I)
        if m_fw and not info['firmware']:
            info['firmware'] = m_fw.group(1).strip()
        sub = run(['umbim', '-d', dev, 'subscriber'], 5)
        for rx, field in ((r'subscriberid:\s*([0-9]{10,18})', 'imsi'), (r'simiccid:\s*([0-9]{15,22})', 'iccid')):
            mm = re.search(rx, sub, re.I)
            if mm and not info[field]:
                info[field] = mm.group(1)
        sig_out = run(['umbim', '-d', dev, 'signal'], 5)
        mr = re.search(r'rssi:\s*(\d+)', sig_out, re.I)
        if mr and info['csq'] is None:
            info['csq'] = int(mr.group(1))
            info['rssi'] = info['rssi'] if info['rssi'] is not None else csq_to_rssi(info['csq'])

    # 4. Nguồn AT Commands trực tiếp qua serial (hoạt động song song an toàn với MBIM/QMI/NCM/3G!)
    if at_port:
        info['at_port'] = at_port
        info['sources'].append(f"AT ({os.path.basename(at_port)})")
        info['sms_capable'] = True

        if not info['manufacturer']:
            ls = _at_value_lines(at_send(at_port, 'AT+CGMI', 1.5), 'AT+CGMI')
            if ls:
                info['manufacturer'] = ls[0].replace('+CGMI:', '').strip()
        if not info['model']:
            ls = _at_value_lines(at_send(at_port, 'AT+CGMM', 1.5), 'AT+CGMM')
            if ls:
                info['model'] = ls[0].replace('+CGMM:', '').strip()
        if not info['firmware']:
            ls = _at_value_lines(at_send(at_port, 'AT+CGMR', 1.5), 'AT+CGMR')
            if ls:
                info['firmware'] = ls[0].replace('+CGMR:', '').strip()
        if not info['imei']:
            out = at_send(at_port, 'AT+CGSN', 1.5)
            m = re.search(r'\b(\d{15,17})\b', out)
            if m:
                info['imei'] = m.group(1)
        if not info['imsi']:
            out = at_send(at_port, 'AT+CIMI', 1.5)
            m = re.search(r'\b(\d{14,16})\b', out)
            if m:
                info['imsi'] = m.group(1)
        if not info['iccid']:
            for cmd in ('AT+QCCID', 'AT+CCID', 'AT+ICCID'):
                out = at_send(at_port, cmd, 1.5)
                m = re.search(r'\b(89\d{16,20}[0-9A-Fa-f]?)\b', out)
                if m:
                    info['iccid'] = m.group(1)
                    break
        if not info['msisdn']:
            out = at_send(at_port, 'AT+CNUM', 1.5)
            m = re.search(r'\+CNUM:[^,]*,"(\+?[0-9]{7,18})"', out)
            if m:
                info['msisdn'] = m.group(1)
        if not info['sim_status']:
            out = at_send(at_port, 'AT+CPIN?', 1.5)
            m = re.search(r'\+CPIN:\s*([A-Z0-9 _-]+)', out)
            if m:
                info['sim_status'] = m.group(1).strip()
        if not info['operator']:
            out = at_send(at_port, 'AT+COPS?', 1.5)
            m = re.search(r'\+COPS:\s*\d+,\d+,"([^"]+)"(?:,(\d+))?', out)
            if m:
                info['operator'] = m.group(1)
                act_map = {'7': '4G LTE', '11': '5G NR', '12': '5G NR', '13': '4G/5G', '2': '3G', '6': '3G HSPA', '0': '2G'}
                if not info['net_type'] and m.group(2):
                    info['net_type'] = act_map.get(m.group(2), '')
        if info['csq'] is None:
            out = at_send(at_port, 'AT+CSQ', 1.5)
            m = re.search(r'\+CSQ:\s*(\d+),', out)
            if m:
                info['csq'] = int(m.group(1))
                if info['rssi'] is None:
                    info['rssi'] = csq_to_rssi(info['csq'])

        # Kiểm tra nhanh trạng thái RF (FCC Lock / CFUN) & đăng ký mạng CS/LTE/GPRS
        m_cf = re.search(r'\+CFUN:\s*(\d+)', at_send(at_port, 'AT+CFUN?', 1.2))
        if m_cf:
            info['cfun'] = int(m_cf.group(1))
        m_cr = re.search(r'\+CREG:\s*\d+,(\d+)', at_send(at_port, 'AT+CREG?', 1.2))
        if m_cr:
            info['reg_cs'] = int(m_cr.group(1))
        m_ce = re.search(r'\+CEREG:\s*\d+,(\d+)', at_send(at_port, 'AT+CEREG?', 1.2))
        if m_ce:
            info['reg_lte'] = int(m_ce.group(1))
        m_cg = re.search(r'\+CGATT:\s*(\d+)', at_send(at_port, 'AT+CGATT?', 1.2))
        if m_cg:
            info['cgatt'] = int(m_cg.group(1))

        # Chi tiết sóng & băng tần (Quectel / SIMCom / Qualcomm)
        if info['rsrp'] is None or not info['band']:
            for cmd in ('AT+QENG="servingcell"', 'AT+CPSI?'):
                out = at_send(at_port, cmd, 1.8)
                parsed = _parse_at_serving_cell(out)
                if parsed:
                    for k, v in parsed.items():
                        if v is not None and v != '' and (info.get(k) is None or info.get(k) == ''):
                            info[k] = v
                    break

        # Nhiệt độ modem (Quectel AT+QTEMP)
        out_t = at_send(at_port, 'AT+QTEMP', 1.2)
        mt = re.search(r'\+QTEMP:[^0-9-]*(-?\d{1,3})', out_t)
        if mt and -20 <= int(mt.group(1)) <= 120:
            info['temp'] = f"{mt.group(1)}°C"

    # Tính số vạch sóng chuẩn nhất
    if not info['bars']:
        info['bars'] = rsrp_to_bars(info['rsrp'], info['rssi'], info['csq'])
    return info


# ---- Quản lý SMS (Bộ nhớ nhận + Đọc / Gửi / Xóa chuẩn xác) ----

def sms_storage_info(at_port):
    """Đọc dung lượng bộ nhớ SMS trên SIM (SM) & Modem (ME) và số trung tâm SMSC."""
    out = at_send(at_port, 'AT+CPMS?', 1.5)
    st = {"mem1": "", "used1": 0, "max1": 0, "mem2": "", "used2": 0, "max2": 0, "mem3": "", "used3": 0, "max3": 0, "full_warn": False, "smsc": ""}
    m = re.search(r'\+CPMS:\s*"([^"]+)",(\d+),(\d+),"([^"]+)",(\d+),(\d+),"([^"]+)",(\d+),(\d+)', out)
    if m:
        st.update(
            mem1=m.group(1), used1=int(m.group(2)), max1=int(m.group(3)),
            mem2=m.group(4), used2=int(m.group(5)), max2=int(m.group(6)),
            mem3=m.group(7), used3=int(m.group(8)), max3=int(m.group(9)),
        )
        if (st['max3'] > 0 and st['used3'] >= st['max3']) or (st['max1'] > 0 and st['used1'] >= st['max1']):
            st['full_warn'] = True
    csca = at_send(at_port, 'AT+CSCA?', 1.5)
    ms = re.search(r'\+CSCA:\s*"([^"]+)"', csca)
    if ms:
        st['smsc'] = ms.group(1)
    return st


_VN_SMSC = {
    '45204': ('Viettel', '+84980200030'),
    '45202': ('Vinaphone', '+8491020005'),
    '45201': ('MobiFone', '+84900000023'),
    '45205': ('Vietnamobile', '+84920210015'),
    '45207': ('Gmobile', '+84990000001'),
}


def _detect_vn_smsc(at_port):
    imsi = at_send(at_port, 'AT+CIMI', 1.2)
    m = re.search(r'\b(452\d{2})\d{9,11}\b', imsi)
    if m and m.group(1) in _VN_SMSC:
        return _VN_SMSC[m.group(1)]
    cops = at_send(at_port, 'AT+COPS?', 1.2).lower()
    if 'viettel' in cops:
        return _VN_SMSC['45204']
    if 'vina' in cops:
        return _VN_SMSC['45202']
    if 'mobi' in cops:
        return _VN_SMSC['45201']
    if 'vietnamobile' in cops:
        return _VN_SMSC['45205']
    return '', ''


def _probe_cpms_mem(at_port, mem):
    r = at_send(at_port, f'AT+CPMS="{mem}","{mem}","{mem}"', 1.5)
    m = re.search(r'\+CPMS:\s*(\d+),(\d+)', r)
    if m and 'ERROR' not in r:
        return int(m.group(1)), int(m.group(2))
    return None, 0


def sms_ensure_receive(at_port, force=False):
    """Đảm bảo modem lưu tin nhắn mới vào bộ nhớ còn trống thật (kiểm tra dung lượng ME vs SM)
    và bật AT+CNMI=2,1,0,0,0 để tin mới không bị đẩy ra serial rồi mất hút!
    """
    now = time.time()
    if not force and _SMS_INIT_TS['port'] == at_port and (now - _SMS_INIT_TS['t']) < 300:
        return
    _SMS_INIT_TS.update(port=at_port, t=now)
    at_send(at_port, 'AT+CSMS=0', 1.2)
    r = at_send(at_port, 'AT+CNMI=2,1,0,0,0', 1.5)
    if 'ERROR' in r:
        at_send(at_port, 'AT+CNMI=1,1,0,0,0', 1.5)

    # Kiểm tra dung lượng thật của ME và SM — TUYỆT ĐỐI không chọn ME nếu max=0 hoặc đầy!
    me_u, me_m = _probe_cpms_mem(at_port, 'ME')
    sm_u, sm_m = _probe_cpms_mem(at_port, 'SM')
    me_free = (me_m - me_u) if (me_u is not None and me_m > 0) else -1
    sm_free = (sm_m - sm_u) if (sm_u is not None and sm_m > 0) else -1

    target = 'ME' if (me_free >= sm_free and me_free > 0) else ('SM' if sm_free > 0 else ('ME' if me_m > 0 else 'SM'))
    r_mt = at_send(at_port, f'AT+CPMS="MT","{target}","{target}"', 1.5)
    if 'ERROR' in r_mt:
        at_send(at_port, f'AT+CPMS="{target}","{target}","{target}"', 1.5)


def _sms_quick_diag_str(at_port):
    """Đọc nhanh CEMODE / CREG / CEREG / CGSMS / CSCA để giải thích chính xác lỗi +CMS ERROR: 500."""
    parts = []
    cm = re.search(r'\+CEMODE:\s*(\d+)', at_send(at_port, 'AT+CEMODE?', 1.2))
    if cm:
        v = cm.group(1)
        note = ' (CHỈ DATA — cần bấm Sửa lỗi SMS!)' if v in ('0', '3') else ''
        parts.append(f'CEMODE={v}{note}')
    cr = re.search(r'\+CREG:\s*\d+,(\d+)', at_send(at_port, 'AT+CREG?', 1.2))
    if cr:
        parts.append(f'CREG={cr.group(1)}')
    ce = re.search(r'\+CEREG:\s*\d+,(\d+)', at_send(at_port, 'AT+CEREG?', 1.2))
    if ce:
        parts.append(f'CEREG={ce.group(1)}')
    cg = re.search(r'\+CGSMS:\s*(\d+)', at_send(at_port, 'AT+CGSMS?', 1.2))
    if cg:
        parts.append(f'CGSMS={cg.group(1)}')
    sc = re.search(r'\+CSCA:\s*"([^"]*)"', at_send(at_port, 'AT+CSCA?', 1.2))
    if sc:
        parts.append(f'SMSC={sc.group(1) or "TRỐNG"}')
    return ', '.join(parts)


def _parse_cmgl_raw(raw, storage=''):
    msgs = []
    lines = str(raw or '').replace('\r', '\n').splitlines()
    i = 0
    while i < len(lines):
        m = re.match(r'^\+CMGL:\s*(\d+),"([^"]*)","([^"]*)",[^,]*,"([^"]*)"', lines[i].strip())
        if m:
            idx, stat, sender, ts = m.group(1), m.group(2), m.group(3), m.group(4)
            body_lines = []
            i += 1
            while i < len(lines):
                ln = lines[i].strip()
                if ln.startswith('+CMGL:') or ln in ('OK', 'ERROR'):
                    break
                if ln:
                    body_lines.append(ln)
                i += 1
            msgs.append({
                "index": idx,
                "storage": storage,
                "sender": decode_ucs2_or_text(sender),
                "time": ts,
                "text": decode_ucs2_or_text(''.join(body_lines)),
                "unread": 'UNREAD' in stat.upper(),
                "box": 'sent' if 'STO' in stat.upper() else 'inbox',
            })
            continue
        i += 1
    return msgs


def sms_list(proto='', dev='', gw=''):
    """Đọc danh sách tin nhắn SMS từ Card 4G (đọc cả SIM SM + Modem ME, giải mã UCS2 tiếng Việt, giữ trạng thái chưa đọc)."""
    # 1. Huawei HiLink
    if proto == 'dhcp' and gw:
        xml_req = (
            '<?xml version="1.0" encoding="UTF-8"?><request>'
            '<PageIndex>1</PageIndex><ReadCount>30</ReadCount><BoxType>1</BoxType>'
            '<SortType>0</SortType><Ascending>0</Ascending><UnreadPreferred>0</UnreadPreferred></request>'
        )
        out = hilink_post(gw, 'sms/sms-list', xml_req)
        if '<Messages>' in out:
            msgs = []
            for blk in re.findall(r'<Message>(.*?)</Message>', out, re.S):
                m = {k: v for k, v in re.findall(r'<(\w+)>(.*?)</\1>', blk, re.S)}
                msgs.append({
                    "index": m.get('Index', ''),
                    "sender": m.get('Phone', ''),
                    "time": m.get('Date', ''),
                    "text": m.get('Content', ''),
                    "unread": m.get('Smstat') == '0',
                })
            return {"ok": True, "via": "HiLink", "messages": msgs}

    at_port = find_at_port()
    if not at_port:
        return {"ok": False, "error": "Không tìm thấy cổng AT serial (ttyUSB/ttyACM) hoặc giao diện HiLink để đọc SMS. Hãy kiểm tra driver serial (kmod-usb-serial-option)."}

    # Luôn đảm bảo CNMI/CPMS bật lưu tin nhắn đến để không bao giờ bị mất SMS mới
    sms_ensure_receive(at_port)
    storage = sms_storage_info(at_port)

    # 2. sms_tool (quét cả bộ nhớ ME và SM nếu hỗ trợ, giữ trạng thái unread thật!)
    if shutil.which('sms_tool'):
        combined = []
        seen = set()
        got_json = False
        for mem in ('ME', 'SM', ''):
            cmd = ['sms_tool', '-d', at_port] + (['-s', mem] if mem else []) + ['-j', 'recv']
            out = run(cmd, 12)
            try:
                j = json.loads(out)
                got_json = True
                raw_list = j.get('msg', []) if isinstance(j, dict) else (j if isinstance(j, list) else [])
                for it in raw_list:
                    key = (str(it.get('sender', '')), str(it.get('timestamp', '')), str(it.get('content', '')))
                    if key in seen:
                        continue
                    seen.add(key)
                    st_val = str(it.get('status', '')).strip().lower()
                    is_unread = st_val in ('0', 'rec unread', 'unread') or ('unread' in st_val)
                    combined.append({
                        "index": str(it.get('index', '')),
                        "storage": mem or storage.get('mem1', ''),
                        "sender": str(it.get('sender', '')),
                        "time": str(it.get('timestamp', '')),
                        "text": str(it.get('content', '')),
                        "unread": is_unread,
                    })
            except Exception:
                continue
            if mem == 'SM' and got_json:
                break
        if got_json:
            combined.reverse()
            return {"ok": True, "via": f"sms_tool ({os.path.basename(at_port)})", "messages": combined, "storage": storage}

    # 3. AT+CMGL thuần Python (đọc cả ME và SM, tự ghép không trùng lặp)
    at_send(at_port, 'AT+CMGF=1', 1.5)
    msgs = []
    seen = set()
    mem_tried = False
    for mem in ('ME', 'SM'):
        r_m = at_send(at_port, f'AT+CPMS="{mem}"', 1.5)
        if 'ERROR' in r_m:
            continue
        mem_tried = True
        at_send(at_port, 'AT+CSCS="UCS2"', 1.5)
        raw = at_send(at_port, 'AT+CMGL="ALL"', 4.0)
        if 'ERROR' in raw:
            at_send(at_port, 'AT+CSCS="GSM"', 1.5)
            raw = at_send(at_port, 'AT+CMGL="ALL"', 4.0)
        for it in _parse_cmgl_raw(raw, mem):
            key = (it['sender'], it['time'], it['text'])
            if key not in seen:
                seen.add(key)
                msgs.append(it)
    if not mem_tried:
        at_send(at_port, 'AT+CSCS="UCS2"', 1.5)
        raw = at_send(at_port, 'AT+CMGL="ALL"', 4.0)
        if 'ERROR' in raw:
            at_send(at_port, 'AT+CSCS="GSM"', 1.5)
            raw = at_send(at_port, 'AT+CMGL="ALL"', 4.0)
        msgs = _parse_cmgl_raw(raw, '')
    msgs.reverse()
    return {"ok": True, "via": f"AT ({os.path.basename(at_port)})", "messages": msgs, "storage": storage}


def _at_cmgs_once(at_port, phone_num, text):
    """Gửi 1 lần AT+CMGS (raw termios, flush, đợi prompt '>', CHỈ thành công khi nhận '+CMGS: <ref>')."""
    is_unicode = any(ord(c) > 127 for c in text)
    at_send(at_port, 'AT+CMGF=1', 1.5)
    if is_unicode:
        at_send(at_port, 'AT+CSCS="UCS2"', 1.5)
        at_send(at_port, 'AT+CSMP=17,167,0,8', 1.5)
        addr_arg = encode_ucs2(phone_num)
        body_arg = encode_ucs2(text)
    else:
        at_send(at_port, 'AT+CSCS="GSM"', 1.5)
        at_send(at_port, 'AT+CSMP=17,167,0,0', 1.5)
        addr_arg = phone_num
        body_arg = text

    with AT_LOCK:
        fd = None
        try:
            fd = os.open(at_port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            _setup_serial_raw(fd)
            os.write(fd, f'AT+CMGS="{addr_arg}"\r'.encode('ascii'))

            pbuf = bytearray()
            pend = time.time() + 3.5
            got_prompt = False
            while time.time() < pend:
                r, _, _ = select.select([fd], [], [], 0.2)
                if not r:
                    continue
                try:
                    ch = os.read(fd, 1024)
                except BlockingIOError:
                    continue
                if not ch:
                    break
                pbuf.extend(ch)
                ptxt = pbuf.decode('utf-8', 'ignore')
                if '>' in ptxt:
                    got_prompt = True
                    break
                if 'ERROR' in ptxt:
                    break

            if not got_prompt:
                try:
                    os.write(fd, b'\x1b')
                except Exception:
                    pass
                ptxt = pbuf.decode('utf-8', 'ignore').strip()
                return False, '', ptxt or 'không thấy dấu nhắc >'

            os.write(fd, body_arg.encode('ascii', 'ignore') + b'\x1a')
            buf = bytearray()
            end = time.time() + 18.0
            while time.time() < end:
                r, _, _ = select.select([fd], [], [], 0.3)
                if not r:
                    continue
                try:
                    chunk = os.read(fd, 4096)
                except BlockingIOError:
                    continue
                if not chunk:
                    break
                buf.extend(chunk)
                txt = buf.decode('utf-8', 'ignore')
                if '+CMGS:' in txt and ('OK' in txt or '\n' in txt.split('+CMGS:', 1)[1]):
                    break
                if 'ERROR' in txt:
                    break
            res = buf.decode('utf-8', 'ignore').strip()
            m_ref = re.search(r'\+CMGS:\s*(\d+)', res)
            if m_ref:
                return True, m_ref.group(1), res
            return False, '', res or 'hết thời gian chờ (+CMGS)'
        except Exception as e:
            return False, '', f'Lỗi mở cổng AT: {e}'
        finally:
            if fd is not None:
                try:
                    os.close(fd)
                except Exception:
                    pass


def sms_send(phone, text, proto='', dev='', gw=''):
    phone = re.sub(r'[\s.-]', '', str(phone or '').strip())
    text = str(text or '').strip()
    if not re.fullmatch(r'\+?\d{3,20}', phone):
        return {"ok": False, "error": "Số điện thoại nhận không hợp lệ"}
    if not text or len(text) > 480:
        return {"ok": False, "error": "Nội dung tin nhắn phải từ 1 đến 480 ký tự"}

    # 1. Huawei HiLink
    if proto == 'dhcp' and gw:
        from xml.sax.saxutils import escape as xesc
        now_s = time.strftime('%Y-%m-%d %H:%M:%S')
        xml_req = (
            '<?xml version="1.0" encoding="UTF-8"?><request>'
            f'<Index>-1</Index><Phones><Phone>{xesc(phone)}</Phone></Phones>'
            f'<Sca></Sca><Content>{xesc(text)}</Content><Length>{len(text)}</Length>'
            f'<Reserved>1</Reserved><Date>{now_s}</Date></request>'
        )
        out = hilink_post(gw, 'sms/send-sms', xml_req)
        if '<response>OK</response>' in out:
            return {"ok": True, "msg": f"Đã gửi SMS tới {phone} (HiLink)"}
        if '<error>' in out:
            return {"ok": False, "error": f"HiLink từ chối gửi SMS: {out[:160]}"}

    at_port = find_at_port()
    if not at_port:
        return {"ok": False, "error": "Không tìm thấy cổng AT serial để gửi SMS"}

    # Kiểm tra trước SMSC (nếu rỗng thì chắc chắn không thể gửi đi!)
    csca_raw = at_send(at_port, 'AT+CSCA?', 1.5)
    m_csca = re.search(r'\+CSCA:\s*"([^"]*)"', csca_raw)
    if m_csca and not m_csca.group(1).strip():
        return {"ok": False, "error": "SIM chưa có số trung tâm tin nhắn SMSC (AT+CSCA trống). Hãy bấm 'Sửa lỗi SMS 4G' để tự cài SMSC nhà mạng!"}

    # 2. sms_tool (kiểm tra CHẶT exit code == 0 VÀ chuỗi xác nhận sent/succes/+cmgs)
    tool_err = ''
    if shutil.which('sms_tool'):
        try:
            proc = subprocess.run(
                ['sms_tool', '-d', at_port, 'send', phone, text],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=25,
            )
            comb = ((proc.stdout or '') + '\n' + (proc.stderr or '')).strip()
            low = comb.lower()
            has_err = any(w in low for w in ('error', 'fail', 'cannot', 'unable', 'timeout', 'not '))
            has_ok = any(w in low for w in ('sent', 'succes', '+cmgs:'))
            if proc.returncode == 0 and has_ok and not has_err:
                return {"ok": True, "msg": f"Đã gửi SMS tới {phone} ({comb.splitlines()[-1][:60]})"}
            tool_err = f"sms_tool rc={proc.returncode}: {comb[:140]}"
            log(f"SMS send via sms_tool failed: {tool_err}")
        except Exception as e:
            tool_err = f"sms_tool exception: {e}"

    # 3. Pure-Python AT+CMGS — nếu gặp +CMS ERROR: 500, tự thử các miền CGSMS (1=CS/SGs, 3=CS ưu tiên, 0=PS) & định dạng quốc tế +84
    ok, ref, res = _at_cmgs_once(at_port, phone, text)
    if ok:
        return {"ok": True, "msg": f"Đã gửi SMS tới {phone} (mã xác nhận SMSC #{ref})"}

    tried_doms = []
    if '500' in res or '500' in tool_err:
        intl_phone = ('+84' + phone[1:]) if (len(phone) == 10 and phone.startswith('0')) else phone
        for dom, num in (('1', phone), ('1', intl_phone), ('3', intl_phone), ('0', intl_phone)):
            if dom == '1' and num == phone and tried_doms:
                continue
            r_cg = at_send(at_port, f'AT+CGSMS={dom}', 1.5)
            if 'OK' not in r_cg:
                continue
            tried_doms.append(f"{dom}({num})")
            ok2, ref2, res2 = _at_cmgs_once(at_port, num, text)
            if ok2:
                return {"ok": True, "msg": f"Đã gửi SMS tới {num} (mã xác nhận SMSC #{ref2}, miền CGSMS={dom})"}
            res = res2
            if '500' not in res2:
                break

    ex = _explain_cms_error(res)
    ds = _sms_quick_diag_str(at_port)
    extra = f"Port={os.path.basename(at_port)}" + (f", {ds}" if ds else '')
    if tried_doms:
        extra += f", đã thử CGSMS={','.join(tried_doms)}"
    return {
        "ok": False,
        "error": f"Tổng đài/Modem KHÔNG xác nhận gửi SMS: {ex or res[-140:]}" + (f" | {tool_err}" if tool_err else '') + f" · [{extra}]",
    }


def sms_delete(index, proto='', dev='', gw='', storage=''):
    idx = str(index or '').strip()
    if idx != 'all' and not idx.isdigit():
        return {"ok": False, "error": "Chỉ số tin nhắn không hợp lệ"}

    if proto == 'dhcp' and gw and idx.isdigit():
        xml_req = f'<?xml version="1.0" encoding="UTF-8"?><request><Index>{idx}</Index></request>'
        out = hilink_post(gw, 'sms/delete-sms', xml_req)
        if '<response>OK</response>' in out:
            return {"ok": True, "msg": "Đã xóa tin nhắn"}

    at_port = find_at_port()
    if not at_port:
        return {"ok": False, "error": "Không tìm thấy cổng AT serial để xóa SMS"}

    mem = storage if storage in ('SM', 'ME', 'MT') else ''
    if shutil.which('sms_tool'):
        if idx == 'all':
            for m in ('ME', 'SM'):
                run(['sms_tool', '-d', at_port, '-s', m, 'delete', 'all'], 10)
            run(['sms_tool', '-d', at_port, 'delete', 'all'], 10)
            return {"ok": True, "msg": "Đã xóa toàn bộ SMS trên cả SIM và Modem"}
        cmd = ['sms_tool', '-d', at_port] + (['-s', mem] if mem else []) + ['delete', idx]
        run(cmd, 10)
        return {"ok": True, "msg": f"Đã xóa tin nhắn #{idx}"}

    if idx == 'all':
        for m in ('ME', 'SM'):
            at_send(at_port, f'AT+CPMS="{m}"', 1.5)
            at_send(at_port, 'AT+CMGD=1,4', 3.0)
        return {"ok": True, "msg": "Đã xóa toàn bộ SMS trên cả SIM và Modem"}

    if mem:
        at_send(at_port, f'AT+CPMS="{mem}"', 1.5)
    out = at_send(at_port, f'AT+CMGD={idx}', 3.0)
    if 'OK' in out:
        return {"ok": True, "msg": f"Đã xóa tin nhắn #{idx}"}
    return {"ok": False, "error": f"Không xóa được SMS: {out[-120:]}"}


# ---- USSD (*101#, *098#...) ----

def ussd_send(code, proto='', dev='', gw=''):
    code = str(code or '').strip()
    if not re.fullmatch(r'[*#0-9]{2,32}', code):
        return {"ok": False, "error": "Mã USSD không hợp lệ (ví dụ: *101#, *102#, *098#)"}

    if proto == 'dhcp' and gw:
        xml_req = f'<?xml version="1.0" encoding="UTF-8"?><request><content>{code}</content><codeType>CodeType</codeType></request>'
        out = hilink_post(gw, 'ussd/send', xml_req)
        if '<response>OK</response>' in out:
            time.sleep(2.5)
            resp = _xml_map(hilink_get(gw, 'ussd/get'))
            if resp.get('content'):
                return {"ok": True, "out": resp['content']}

    at_port = find_at_port()
    if not at_port:
        return {"ok": False, "error": "Không tìm thấy cổng AT serial để gửi mã USSD"}

    if shutil.which('sms_tool'):
        out = run(['sms_tool', '-d', at_port, 'ussd', code], 15)
        if out:
            return {"ok": True, "out": out}

    at_send(at_port, 'AT+CSCS="GSM"', 1.5)
    raw = at_send(at_port, f'AT+CUSD=1,"{code}",15', timeout=10.0)
    m = re.search(r'\+CUSD:\s*\d+,"([^"]+)"', raw, re.S)
    if m:
        return {"ok": True, "out": decode_ucs2_or_text(m.group(1))}
    return {"ok": False, "error": f"Không nhận được phản hồi USSD (một số SIM 4G Data-only không hỗ trợ USSD). Phản hồi: {raw[-160:]}"}


# ---- Thao tác Card 4G: Đổi IP (Airplane), Chế độ mạng, Reboot, AT Raw ----

def modem_rotate_ip(proto='', dev='', gw=''):
    """Đổi IP 4G nhanh bằng chế độ máy bay (AT+CFUN=0 -> AT+CFUN=1 hoặc HiLink dataswitch)."""
    if proto == 'dhcp' and gw:
        off = hilink_post(gw, 'dialup/mobile-dataswitch', '<?xml version="1.0" encoding="UTF-8"?><request><dataswitch>0</dataswitch></request>')
        if '<response>OK</response>' in off:
            time.sleep(2)
            hilink_post(gw, 'dialup/mobile-dataswitch', '<?xml version="1.0" encoding="UTF-8"?><request><dataswitch>1</dataswitch></request>')
            return {"ok": True, "msg": "Đã tắt/bật dữ liệu di động trên HiLink để cấp IP 4G mới"}

    at_port = find_at_port()
    if at_port:
        at_send(at_port, 'AT+CFUN=0', 3.0)
        time.sleep(2.0)
        at_send(at_port, 'AT+CFUN=1', 3.0)
        run_cmd("(ifdown wwan; sleep 2; ifup wwan) >/dev/null 2>&1 &")
        return {"ok": True, "msg": "Đã bật/tắt chế độ máy bay (CFUN 0→1) và kết nối lại để nhận IP 4G mới"}

    run_cmd("(ifdown wwan; sleep 3; ifup wwan) >/dev/null 2>&1 &")
    return {"ok": True, "msg": "Đang ngắt và kết nối lại 4G để nhận IP mới…"}


def modem_reboot(proto='', dev='', gw=''):
    if proto == 'dhcp' and gw:
        out = hilink_post(gw, 'device/control', '<?xml version="1.0" encoding="UTF-8"?><request><Control>1</Control></request>')
        if '<response>OK</response>' in out:
            return {"ok": True, "msg": "Đang khởi động lại dongle HiLink…"}
    at_port = find_at_port()
    if at_port:
        at_send(at_port, 'AT+CFUN=1,1', 2.0)
        _AT_PORT_CACHE.update(port='', t=0.0)
        return {"ok": True, "msg": "Đã gửi lệnh khởi động lại Card 4G (AT+CFUN=1,1), chờ 15–30 giây…"}
    return {"ok": False, "error": "Không tìm thấy cổng AT / HiLink để khởi động lại card"}


def modem_set_netmode(mode, proto='', dev='', gw=''):
    """Chuyển chế độ mạng: auto / 4g / 5g / 3g (hỗ trợ Quectel, SIMCom, Sierra, HiLink)."""
    if mode not in ('auto', '4g', '5g', '3g'):
        return {"ok": False, "error": "Chế độ mạng không hợp lệ"}

    if proto == 'dhcp' and gw:
        hl_map = {'auto': '00', '3g': '02', '4g': '03', '5g': '08'}
        xml_req = f'<?xml version="1.0" encoding="UTF-8"?><request><NetworkMode>{hl_map[mode]}</NetworkMode><NetworkBand>3FFFFFFF</NetworkBand><LTEBand>7FFFFFFFFFFFFFFF</LTEBand></request>'
        out = hilink_post(gw, 'net/net-mode', xml_req)
        if '<response>OK</response>' in out:
            return {"ok": True, "msg": f"Đã chuyển HiLink sang chế độ {mode.upper()}"}

    at_port = find_at_port()
    if not at_port:
        return {"ok": False, "error": "Không tìm thấy cổng AT serial để đổi chế độ mạng"}

    mfr = (at_send(at_port, 'AT+CGMI', 1.5) + ' ' + at_send(at_port, 'AT+CGMM', 1.5)).lower()
    cmds = []
    if 'quectel' in mfr:
        qmap = {'auto': 'AUTO', '4g': 'LTE', '5g': 'NR5G:LTE', '3g': 'WCDMA'}
        cmds = [f'AT+QNWPREFCFG="mode_pref",{qmap[mode]}']
    elif 'simcom' in mfr:
        smap = {'auto': '2', '3g': '14', '4g': '38', '5g': '71'}
        cmds = [f'AT+CNMP={smap[mode]}']
    elif 'sierra' in mfr:
        rmap = {'auto': '00', '3g': '01', '4g': '06', '5g': '00'}
        cmds = [f'AT!SELRAT={rmap[mode]}']
    else:
        # Thử Quectel trước rồi SIMCom
        qmap = {'auto': 'AUTO', '4g': 'LTE', '5g': 'NR5G:LTE', '3g': 'WCDMA'}
        smap = {'auto': '2', '3g': '14', '4g': '38', '5g': '71'}
        cmds = [f'AT+QNWPREFCFG="mode_pref",{qmap[mode]}', f'AT+CNMP={smap[mode]}']

    for c in cmds:
        out = at_send(at_port, c, 2.5)
        if 'OK' in out:
            return {"ok": True, "msg": f"Đã đặt chế độ mạng {mode.upper()} ({c})"}
    return {"ok": False, "error": "Modem không hỗ trợ lệnh chuyển chế độ mạng tự động (có thể thử gửi lệnh AT thủ công)"}


def modem_at_raw(cmd):
    cmd = str(cmd or '').strip()
    if not re.fullmatch(r'AT[A-Za-z0-9+^!#$%&*=?,"._:/ -]{0,80}', cmd, re.I):
        return {"ok": False, "error": "Lệnh AT không hợp lệ (phải bắt đầu bằng AT)"}
    at_port = find_at_port()
    if not at_port:
        return {"ok": False, "error": "Không tìm thấy cổng AT serial"}
    out = at_send(at_port, cmd, timeout=4.0)
    return {"ok": True, "port": at_port, "out": out or "(không có phản hồi)"}


def modem_diagnose(proto='', dev='', apn=''):
    """Chẩn đoán chuyên sâu nguyên nhân không vào được mạng 4G & không nhận/gửi được SMS."""
    issues = []
    details = {}
    at_port = find_at_port()
    details['at_port'] = at_port or '(không thấy cổng AT)'
    details['proto'] = proto or '(chưa cấu hình)'
    details['device'] = dev or '(chưa cấu hình)'
    details['apn'] = apn or '(chưa nhập)'

    if not proto:
        issues.append("Chưa lưu cấu hình giao diện 4G (wwan). Hãy vào tab 'Cấu hình & AT' chọn chế độ MBIM/QMI và bấm Lưu.")
    if proto == 'dhcp' and dev.startswith('wwan'):
        issues.append(f"Đang cấu hình sai: đặt chế độ DHCP trực tiếp lên {dev}. Card MBIM/QMI (như Dell DW5821e, Quectel) BẮT BUỘC phải chọn chế độ MBIM hoặc QMI với thiết bị /dev/cdc-wdm0!")

    if at_port:
        cfun = at_send(at_port, 'AT+CFUN?', 1.5)
        cpin = at_send(at_port, 'AT+CPIN?', 1.5)
        cemode = at_send(at_port, 'AT+CEMODE?', 1.5)
        creg = at_send(at_port, 'AT+CREG?', 1.5)
        cereg = at_send(at_port, 'AT+CEREG?', 1.5)
        cgatt = at_send(at_port, 'AT+CGATT?', 1.5)
        cops = at_send(at_port, 'AT+COPS?', 1.5)
        cgdcont = at_send(at_port, 'AT+CGDCONT?', 1.5)
        csca = at_send(at_port, 'AT+CSCA?', 1.5)
        cpms = at_send(at_port, 'AT+CPMS?', 1.5)
        cnmi = at_send(at_port, 'AT+CNMI?', 1.5)
        cgsms = at_send(at_port, 'AT+CGSMS?', 1.5)
        details.update(
            cfun=cfun, cpin=cpin, cemode=cemode, creg=creg, cereg=cereg, cgatt=cgatt,
            cops=cops, cgdcont=cgdcont, csca=csca, cpms=cpms, cnmi=cnmi, cgsms=cgsms,
        )

        m_cf = re.search(r'\+CFUN:\s*(\d+)', cfun)
        if m_cf and int(m_cf.group(1)) != 1:
            issues.append(f"Modem đang ở chế độ RF CFUN={m_cf.group(1)} (chế độ máy bay hoặc khóa FCC Lock trên Dell DW5821e) — không thể kết nối mạng/SMS khi CFUN ≠ 1!")

        m_cm = re.search(r'\+CEMODE:\s*(\d+)', cemode)
        if m_cm and m_cm.group(1) in ('0', '3'):
            issues.append(f"Card 4G đang ở chế độ CHỈ DATA (AT+CEMODE={m_cm.group(1)} — PS-only, mặc định của Dell DW5821e) nên KHÔNG đăng ký kênh SMS 4G (gây lỗi +CMS ERROR: 500 và không nhận SMS mới)! Hãy bấm '🔧 Sửa lỗi gửi/nhận SMS 4G' để chuyển sang CEMODE=2 (CS/PS Combined Attach).")

        if 'READY' not in cpin.upper():
            issues.append(f"SIM chưa sẵn sàng ({cpin or 'không phản hồi'}). Kiểm tra khe SIM hoặc mã PIN.")

        m_cr = re.search(r'\+CREG:\s*\d+,(\d+)', creg)
        if m_cr and int(m_cr.group(1)) not in (1, 5):
            st_map = {'0': 'chưa đăng ký', '2': 'đang tìm sóng', '3': 'bị nhà mạng từ chối', '4': 'không xác định'}
            issues.append(f"Chưa đăng ký mạng thoại/SMS CS (CREG={m_cr.group(1)}: {st_map.get(m_cr.group(1), '?')}) -> không nhận/gửi được SMS qua CS!")

        m_ce = re.search(r'\+CEREG:\s*\d+,(\d+)', cereg)
        if m_ce and int(m_ce.group(1)) not in (1, 5):
            issues.append(f"Chưa đăng ký mạng dữ liệu 4G LTE (CEREG={m_ce.group(1)}) -> không thể lên mạng 4G!")

        m_cg = re.search(r'\+CGATT:\s*(\d+)', cgatt)
        if m_cg and int(m_cg.group(1)) == 0:
            issues.append("Chưa gắn dịch vụ dữ liệu gói (AT+CGATT=0). Cần bật dữ liệu / đặt đúng APN.")

        m_sc = re.search(r'\+CSCA:\s*"([^"]*)"', csca)
        if not m_sc or not m_sc.group(1).strip():
            issues.append("Thiếu số trung tâm SMS (SMSC / AT+CSCA trống) -> không thể gửi tin nhắn đi!")

        st_sms = sms_storage_info(at_port)
        if st_sms.get('full_warn'):
            issues.append(f"Bộ nhớ SMS đã ĐẦY ({st_sms['mem3']}: {st_sms['used3']}/{st_sms['max3']}) -> không thể nhận thêm tin nhắn mới! Hãy xóa bớt SMS cũ hoặc chuyển sang bộ nhớ ME.")

        if '+CNMI:' in cnmi and re.search(r'\+CNMI:\s*\d+,\s*[02]', cnmi):
            issues.append(f"Cấu hình nhận SMS ({cnmi.splitlines()[0]}) đang KHÔNG lưu tin mới vào bộ nhớ -> tin nhắn mới đến bị rơi mất! Bấm 'Sửa lỗi 4G & SMS' để đặt AT+CNMI=2,1,0,0,0.")

    # Đọc log netifd / mbim / qmi gần nhất trên OpenWrt
    wwan_log = run_cmd("logread 2>/dev/null | grep -iE 'wwan|mbim|qmi|umbim|uqmi|cdc-wdm' | tail -n 18")
    details['log'] = wwan_log
    if 'pin2' in wwan_log.lower() or ('pin required' in wwan_log.lower() and '3 - pin2' in wwan_log.lower()):
        issues.append("Phát hiện lỗi kinh điển Dell DW5821e: umbim báo 'required pin: 3 - pin2' khiến /lib/netifd/proto/mbim.sh hủy kết nối liên tục! Hãy bấm '🔧 Sửa lỗi 4G & SMS' để tự động vá mbim.sh bỏ qua PIN2.")
    if 'MBIM_CONNECT_FAILED' in wwan_log or 'CALL_FAILED' in wwan_log or 'NO_CID' in wwan_log:
        issues.append("Log hệ thống ghi nhận lỗi quay số MBIM/QMI (kiểm tra lại APN đúng nhà mạng & cước data của SIM).")
    if 'PIN_FAILED' in wwan_log and 'pin2' not in wwan_log.lower():
        issues.append("Log hệ thống báo lỗi mã PIN SIM.")

    return {"ok": True, "issues": issues, "details": details}


def modem_fix_sms(reattach=True):
    """Sửa lỗi chuyên sâu không gửi/nhận được SMS trên Card 4G (đặc biệt Dell DW5821e bị +CMS ERROR: 500):
    1. Chuyển AT+CEMODE=2 (CS/PS Combined EPS/IMSI Attach — bật SMS over SGs trên 4G LTE thay vì PS-only CEMODE=0).
    2. Tự điền số trung tâm SMSC (AT+CSCA) theo nhà mạng VN nếu đang trống.
    3. Đặt AT+CGSMS=2 (PS preferred / CS fallback) và bật lưu tin nhắn mới vào bộ nhớ thật còn trống (CNMI/CPMS).
    4. Nếu vừa đổi CEMODE hoặc chưa đăng ký CS (CREG≠1/5), tự bật/tắt nhanh RF (CFUN 0→1) để đăng ký lại kênh SMS!
    """
    at_port = find_at_port()
    if not at_port:
        return {"ok": False, "error": "Không tìm thấy cổng AT serial để sửa lỗi SMS"}

    steps = []
    need_reattach = False

    # 1. Kiểm tra & bật Combined EPS/IMSI Attach (CEMODE=2 hoặc 1)
    cm_raw = at_send(at_port, 'AT+CEMODE?', 1.5)
    m_cm = re.search(r'\+CEMODE:\s*(\d+)', cm_raw)
    if m_cm and m_cm.group(1) in ('0', '3'):
        r = at_send(at_port, 'AT+CEMODE=2', 2.0)
        if 'OK' not in r:
            r = at_send(at_port, 'AT+CEMODE=1', 2.0)
            steps.append(f"AT+CEMODE=1 (bật CS/PS SMS) -> {'OK' if 'OK' in r else r[:50]}")
        else:
            steps.append("AT+CEMODE=2 (bật Combined EPS/IMSI cho SMS 4G) -> OK")
        if 'OK' in r:
            need_reattach = True
    elif m_cm:
        steps.append(f"AT+CEMODE={m_cm.group(1)} (đã bật CS/PS)")

    # 2. Tự điền số trung tâm SMSC nếu trống
    csca_raw = at_send(at_port, 'AT+CSCA?', 1.5)
    m_sc = re.search(r'\+CSCA:\s*"([^"]*)"', csca_raw)
    if not m_sc or not m_sc.group(1).strip():
        op_name, smsc = _detect_vn_smsc(at_port)
        if smsc:
            r_sc = at_send(at_port, f'AT+CSCA="{smsc}",145', 1.8)
            steps.append(f"Đặt SMSC {op_name} ({smsc}) -> {'OK' if 'OK' in r_sc else r_sc[:40]}")
        else:
            steps.append("Lưu ý: AT+CSCA đang trống & chưa nhận diện được nhà mạng")
    else:
        steps.append(f"SMSC: {m_sc.group(1)}")

    # 3. Đặt miền truyền SMS ưu tiên CS/SGs (1=CS/SGs chuẩn Vina/Viettel/Mobi, fallback 3=CS ưu tiên, fallback 2)
    for dom in ('1', '3', '2'):
        r_cg = at_send(at_port, f'AT+CGSMS={dom}', 1.5)
        if 'OK' in r_cg:
            steps.append(f"AT+CGSMS={dom} -> OK")
            break

    # 4. Bật lưu tin nhắn đến + chọn bộ nhớ ME/SM thực sự còn chỗ trống
    sms_ensure_receive(at_port, force=True)
    stg = sms_storage_info(at_port)
    steps.append(f"CNMI=2,1 & Bộ nhớ {stg['mem3'] or stg['mem1']} ({stg['used3']}/{stg['max3']})")

    # 5. Kiểm tra đăng ký CS/SGs (CREG); nếu cần thì CFUN 0->1 để nhà mạng đăng ký lại Combined Attach
    cr_raw = at_send(at_port, 'AT+CREG?', 1.5)
    m_cr = re.search(r'\+CREG:\s*\d+,(\d+)', cr_raw)
    if reattach and (need_reattach or (m_cr and m_cr.group(1) not in ('1', '5'))):
        at_send(at_port, 'AT+CFUN=0', 3.0)
        time.sleep(2.0)
        at_send(at_port, 'AT+CFUN=1', 3.0)
        steps.append("Đã khởi động lại RF (CFUN 0→1) để đăng ký lại kênh SMS 4G (chờ 15-25s)")

    return {"ok": True, "port": at_port, "reattached": need_reattach, "steps": steps, "diag": _sms_quick_diag_str(at_port)}


def modem_fix_conn_sms(apn='', pdp='ipv4'):
    """Tự động gửi bộ lệnh AT sửa lỗi kết nối 4G & nhận/gửi SMS trên modem (CFUN=1, CEMODE=2, CGDCONT, CGATT=1, CNMI, CPMS, CGSMS)."""
    at_port = find_at_port()
    if not at_port:
        return {"ok": False, "error": "Không tìm thấy cổng AT serial để sửa lỗi modem"}

    steps = []
    # 1. Đảm bảo RF đang bật (CFUN=1)
    cf = at_send(at_port, 'AT+CFUN?', 1.5)
    if '+CFUN: 1' not in cf:
        r = at_send(at_port, 'AT+CFUN=1', 3.0)
        steps.append(f"AT+CFUN=1 -> {'OK' if 'OK' in r else r[:60]}")

    # 2. Đồng bộ PDP Context #1 đúng APN & giao thức IP
    apn = str(apn or '').strip()
    if apn:
        pt = 'IPV4V6' if pdp == 'ipv4v6' else ('IPV6' if pdp == 'ipv6' else 'IP')
        r = at_send(at_port, f'AT+CGDCONT=1,"{pt}","{apn}"', 2.0)
        steps.append(f'AT+CGDCONT=1,"{pt}","{apn}" -> {"OK" if "OK" in r else r[:60]}')

    # 3. Gắn dịch vụ dữ liệu gói
    r_att = at_send(at_port, 'AT+CGATT=1', 3.0)
    steps.append(f"AT+CGATT=1 -> {'OK' if 'OK' in r_att else r_att[:60]}")

    # 4. Sửa cấu hình SMS (CEMODE=2, SMSC, CGSMS, CNMI, CPMS)
    s_res = modem_fix_sms(reattach=False)
    if s_res.get('ok'):
        steps.extend(s_res.get('steps') or [])

    return {"ok": True, "port": at_port, "steps": steps}


def modem_get_network_time():
    """Đọc thời gian trực tiếp từ trạm phát sóng 4G qua NITZ (`AT+CTZU=1` + `AT+CCLK?`).
    Hoạt động KỂ CẢ KHI SIM 4G KHÔNG CÓ DATA / 0 ĐỒNG!
    Trả về `(utc_epoch, mô_tả)` hoặc `(0, '')`.
    """
    import calendar
    port = find_at_port()
    if not port:
        return 0, ''
    at_send(port, 'AT+CTZU=1', 1.2)
    raw = at_send(port, 'AT+CCLK?', 1.5)
    m = re.search(r'\+CCLK:\s*"(\d{2})/(\d{2})/(\d{2}),(\d{2}):(\d{2}):(\d{2})([+-]\d{2})?"', raw)
    if not m:
        return 0, ''
    yy, mo, dd, hh, mi, ss, qz = m.groups()
    year = 2000 + int(yy)
    if not (2024 <= year <= 2099):
        return 0, ''
    try:
        local_ep = calendar.timegm((year, int(mo), int(dd), int(hh), int(mi), int(ss), 0, 0, 0))
        off_sec = int(qz) * 900 if qz else (7 * 3600)
        utc_ep = local_ep - off_sec
        if 1700000000 <= utc_ep <= 4102444800:
            return int(utc_ep), f"NITZ {port}"
    except Exception:
        pass
    return 0, ''

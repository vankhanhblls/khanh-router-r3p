"""Quản lý tiến trình Xray cô lập theo từng Proxy/VPN.

Thiết kế cốt lõi:
- Mỗi proxy đang được sử dụng chạy 1 tiến trình Xray riêng biệt (/tmp/xray_px_<pid>.json).
- Đổi proxy cho thiết bị A chỉ khởi động/dừng tiến trình của proxy liên quan, KHÔNG BAO GIỜ
  `killall xray` -> các thiết bị khác (B, C, D) không bị rớt kết nối, không mất bảng FakeDNS,
  và đường hầm Tailscale / công cụ test proxy không bị giết nhầm.
- Mỗi tiến trình Xray tự định tuyến DNS nội bộ qua chính outbound của proxy đó (out_<pid>),
  loại bỏ hoàn toàn lỗi rò DNS chéo qua proxy đầu tiên.
"""

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import time

from core.config import DOM_RE
from core.shell import log
from proxy.parser import build_outbound, tcp_ping

XRAY_CONF_PREFIX = '/tmp/xray_px_'
XRAY_LOG = '/tmp/xray.log'

# pid -> {"sig": str, "proc": Popen|None, "conf": str, "web": int, "dns": int, "udp": int}
_INSTANCES = {}
_LAST_ERRORS = {}
_XRAY_CAP = {"bin": None, "use_run": None}


def _optimal_gogc():
    """Tối ưu Go GC theo dung lượng RAM thật của router:
    Xiaomi R3P có 512MB RAM chỉ chạy 1 tiến trình VPN toàn hệ thống -> GOGC=100 giảm 5 lần dừng GC trên MIPS, hạ ping tối đa!
    """
    try:
        with open('/proc/meminfo') as f:
            for ln in f:
                if ln.startswith('MemTotal:'):
                    kb = int(ln.split()[1])
                    return '100' if kb >= 240000 else ('50' if kb >= 120000 else '20')
    except Exception:
        pass
    return '50'


def xray_bin(force=False):
    """Tìm đường dẫn thực thi của xray (hoặc v2ray dự phòng) trên OpenWrt."""
    if not force and _XRAY_CAP['bin'] is not None:
        if _XRAY_CAP['bin'] and os.path.exists(_XRAY_CAP['bin']):
            return _XRAY_CAP['bin']
    found = ''
    for name in ('xray', 'v2ray'):
        w = shutil.which(name)
        if w:
            found = w
            break
    if not found:
        for p in ('/usr/bin/xray', '/usr/sbin/xray', '/usr/local/bin/xray', '/root/xray', '/usr/bin/v2ray'):
            if os.path.isfile(p) and os.access(p, os.X_OK):
                found = p
                break
    _XRAY_CAP['bin'] = found
    if not found:
        _XRAY_CAP['use_run'] = None
    return found


def xray_uses_run_subcmd(bin_path=''):
    """Tự nhận diện xem phiên bản xray trên router dùng cú pháp mới `xray run -c`
    hay cú pháp cũ (OpenWrt 21.02 xray-core < 1.5.5 / v2ray) `xray -c`.
    """
    b = bin_path or xray_bin()
    if not b:
        return True
    if _XRAY_CAP['use_run'] is not None:
        return bool(_XRAY_CAP['use_run'])
    use_run = True
    try:
        p = subprocess.run([b, 'run', '-h'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=4)
        out = ((p.stdout or '') + '\n' + (p.stderr or '')).lower()
        if p.returncode != 0 and ('unknown command' in out or 'not defined' in out or 'flag provided' in out):
            use_run = False
        elif 'usage:' in out and 'run' in out:
            use_run = True
        else:
            p2 = subprocess.run([b, 'help'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=4)
            out2 = ((p2.stdout or '') + '\n' + (p2.stderr or '')).lower()
            if 'run' not in out2:
                use_run = False
    except Exception:
        use_run = True
    _XRAY_CAP['use_run'] = use_run
    return use_run


def xray_cmd(conf_path, test=False):
    """Trả về mảng lệnh chạy/kiểm tra Xray tương thích 100% mọi phiên bản OpenWrt."""
    b = xray_bin() or 'xray'
    if xray_uses_run_subcmd(b):
        return [b, 'run', '-test', '-c', conf_path] if test else [b, 'run', '-c', conf_path]
    return [b, '-test', '-c', conf_path] if test else [b, '-c', conf_path]


def _safe_pid(pid):
    return re.sub(r'[^A-Za-z0-9_.-]', '_', str(pid))


def conf_path_for(pid):
    return f"{XRAY_CONF_PREFIX}{_safe_pid(pid)}.json"


def _find_pids_by_conf(conf_path):
    """Tìm PID của đúng tiến trình xray đang chạy với config `conf_path` (đọc /proc)."""
    pids = []
    target = conf_path.encode('utf-8')
    me = os.getpid()
    try:
        for entry in os.listdir('/proc'):
            if not entry.isdigit() or int(entry) == me:
                continue
            try:
                with open(f'/proc/{entry}/cmdline', 'rb') as f:
                    cl = f.read()
                if b'xray' in cl and target in cl:
                    pids.append(int(entry))
            except Exception:
                continue
    except Exception:
        pass
    return pids


def _find_all_managed_pids():
    """Tìm mọi tiến trình xray do xray_mgr quản lý (/tmp/xray_px_*.json hoặc /tmp/xray.json cũ)."""
    found = {}
    me = os.getpid()
    try:
        for entry in os.listdir('/proc'):
            if not entry.isdigit() or int(entry) == me:
                continue
            try:
                with open(f'/proc/{entry}/cmdline', 'rb') as f:
                    parts = [x.decode('utf-8', 'ignore') for x in f.read().split(b'\0') if x]
                if not parts or 'xray' not in os.path.basename(parts[0]):
                    continue
                for arg in parts:
                    if arg.startswith(XRAY_CONF_PREFIX) or arg == '/tmp/xray.json':
                        found.setdefault(arg, []).append(int(entry))
                        break
            except Exception:
                continue
    except Exception:
        pass
    return found


def _kill_pids(pids):
    if not pids:
        return
    for p in pids:
        try:
            os.kill(p, signal.SIGTERM)
        except Exception:
            pass
    end = time.time() + 2.0
    while time.time() < end:
        alive = []
        for p in pids:
            try:
                os.kill(p, 0)
                alive.append(p)
            except Exception:
                pass
        if not alive:
            return
        time.sleep(0.1)
    for p in pids:
        try:
            os.kill(p, signal.SIGKILL)
        except Exception:
            pass


def _port_listening(port, host='127.0.0.1', timeout=0.35):
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except Exception:
        return False


def _wait_port(port, proc=None, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        if proc is not None and proc.poll() is not None:
            return False
        if _port_listening(port):
            return True
        time.sleep(0.15)
    return _port_listening(port)


def build_proxy_config(p, pt, settings, use_tproxy, relay_p=None, compat_tier=0):
    """Dựng file cấu hình Xray hoàn chỉnh cho DUY NHẤT 1 proxy `p`.
    - Tắt HOÀN TOÀN sniffing (`enabled: False`) trên cả TCP và UDP để không bị treo kết nối
      với giao thức nhị phân (UltraViewer, camera DMSS...).
    - Toàn bộ DNS (cổng 53 -> 5353 -> `in_dns_<pid>`) đi trực tiếp qua đường hầm VPN `out_<pid>`
      tới `1.1.1.1:53` (hoặc DNS tùy chỉnh), không dùng FakeDNS -> trả IP thật cho P2P DMSS & UltraViewer
      mà vẫn chống rò rỉ DNS 100%.
    - Tăng bộ đệm (`bufferSize`: 64 KB) và thời gian giữ kết nối (`handshake`: 10s, `connIdle`: 600s)
      giúp luồng video DMSS & điều khiển từ xa UltraViewer mượt, không rớt giữa chừng.
    - `compat_tier=0`: chuẩn Xray hiện đại (kèm sockopt `tcpNoDelay` & `tcpKeepAliveInterval` trên inbound).
    - `compat_tier=1`: tương thích Xray cũ OpenWrt 21.02 (bỏ sockopt trên inbound TCP).
    - `compat_tier=2`: tương thích tối đa (bật `compat=True` trên outbound).
    - `relay_p`: nếu `p` chỉ thông khi đi qua 1 VPN/Proxy trung gian (`via_relay`), tự nối `dialerProxy`.
    """
    pid = p['id']
    dns_addr = settings.get('dns_custom', '1.1.1.1') if settings.get('dns_mode') == 'custom' else '1.1.1.1'
    lvl = settings.get('xray_log') if settings.get('xray_log') in ('debug', 'info', 'warning', 'error', 'none') else 'none'

    ob = build_outbound(p, f"out_{pid}", bool(settings.get('mux')), compat=(compat_tier >= 2))
    extra_obs = []
    if relay_p and relay_p.get('id') != pid:
        rtag = f"relay_{pid}"
        ss = ob.setdefault('streamSettings', {})
        ss.setdefault('sockopt', {})['dialerProxy'] = rtag
        extra_obs.append(build_outbound(relay_p, rtag, False, compat=(compat_tier >= 2)))

    # Tắt HOÀN TOÀN sniffing để không làm treo giao thức nhị phân UltraViewer & DMSS
    sniff_off = {"enabled": False}

    web_inbound = {
        "listen": "0.0.0.0",
        "port": pt['web'],
        "protocol": "dokodemo-door",
        "settings": {"network": "tcp", "followRedirect": True},
        "sniffing": dict(sniff_off),
        "tag": f"in_web_{pid}",
    }
    if compat_tier == 0:
        web_inbound["streamSettings"] = {
            "sockopt": {"tcpNoDelay": True, "tcpKeepAliveInterval": 30},
        }

    conf = {
        "log": {"loglevel": lvl},
        "policy": {
            "levels": {
                "0": {
                    "handshake": 10,
                    "connIdle": 600,
                    "uplinkOnly": 5,
                    "downlinkOnly": 10,
                    "bufferSize": 64,
                }
            }
        },
        "inbounds": [
            web_inbound,
            {
                "listen": "0.0.0.0",
                "port": pt['dns'],
                "protocol": "dokodemo-door",
                "settings": {"network": "tcp,udp", "address": dns_addr, "port": 53},
                "tag": f"in_dns_{pid}",
            },
        ],
        "outbounds": [
            ob,
            *extra_obs,
            {"protocol": "freedom", "tag": "direct"},
            {"protocol": "blackhole", "tag": "block"},
        ],
        "routing": {"rules": []},
    }

    # Toàn bộ TCP, DNS (chống rò rỉ qua in_dns -> out_<pid>), HTTP cục bộ nội bộ và UDP TPROXY đều đi qua out_<pid>
    tags = [f"in_web_{pid}", f"in_dns_{pid}"]

    if pt.get('http'):
        conf["inbounds"].append({
            "listen": "127.0.0.1",
            "port": int(pt['http']),
            "protocol": "http",
            "tag": f"in_http_{pid}",
        })
        tags.append(f"in_http_{pid}")

    if use_tproxy:
        conf["inbounds"].append({
            "listen": "0.0.0.0",
            "port": pt['udp'],
            "protocol": "dokodemo-door",
            "settings": {"network": "udp", "followRedirect": True},
            "streamSettings": {"sockopt": {"tproxy": "tproxy"}},
            "sniffing": dict(sniff_off),
            "tag": f"in_udp_{pid}",
        })
        tags.append(f"in_udp_{pid}")

    blk = [x for x in settings.get('block_domains', []) if DOM_RE.match(x)]
    dd = [x for x in settings.get('direct_domains', []) if DOM_RE.match(x)]

    conf["routing"]["rules"] = (
        [{"type": "field", "network": "udp", "port": 443, "outboundTag": "block"}]
        + ([{"type": "field", "domain": blk, "outboundTag": "block"}] if blk else [])
        + ([{"type": "field", "domain": dd, "outboundTag": "direct"}] if dd else [])
        + [{"type": "field", "inboundTag": tags, "outboundTag": f"out_{pid}"}]
    )
    return conf


def _proxy_sig(p, pt, settings, use_tproxy, relay_p=None):
    relevant_settings = {
        "dns_mode": settings.get('dns_mode'),
        "dns_custom": settings.get('dns_custom'),
        "udp_mode": settings.get('udp_mode'),
        "mux": bool(settings.get('mux')),
        "block_domains": settings.get('block_domains', []),
        "direct_domains": settings.get('direct_domains', []),
        "xray_log": settings.get('xray_log', 'warning'),
    }
    return json.dumps([p, pt, relevant_settings, bool(use_tproxy), relay_p['id'] if relay_p else ''], sort_keys=True)


def _is_instance_alive(pid):
    inst = _INSTANCES.get(pid)
    if not inst:
        return False
    proc = inst.get('proc')
    if proc is not None and proc.poll() is not None:
        return False
    return _port_listening(inst['web'])


def _stop_instance(pid):
    inst = _INSTANCES.pop(pid, None)
    cpath = inst['conf'] if inst else conf_path_for(pid)
    if inst and inst.get('proc') is not None:
        proc = inst['proc']
        try:
            proc.terminate()
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    _kill_pids(_find_pids_by_conf(cpath))
    try:
        if os.path.exists(cpath):
            os.remove(cpath)
    except Exception:
        pass


def _test_xray_config(conf_path):
    """Kiểm tra file cấu hình bằng `xray -test` với exit code thật (tự thử lại cú pháp cũ nếu cần)."""
    cmd = xray_cmd(conf_path, test=True)
    try:
        pr = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=15)
        out = ((pr.stdout or '') + '\n' + (pr.stderr or '')).strip()
        if pr.returncode == 0:
            return True, out
        # Nếu thất bại vì binary cũ không nhận subcommand `run`, chuyển sang cú pháp `-test -c` và thử lại!
        if 'run' in cmd and ('unknown command' in out.lower() or 'flag provided' in out.lower()):
            _XRAY_CAP['use_run'] = False
            cmd2 = xray_cmd(conf_path, test=True)
            pr2 = subprocess.run(cmd2, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=15)
            out2 = ((pr2.stdout or '') + '\n' + (pr2.stderr or '')).strip()
            return (pr2.returncode == 0), out2
        return False, out
    except Exception as e:
        return False, str(e)


def _start_instance(p, pt, settings, use_tproxy, relay_p=None):
    pid = p['id']
    xb = xray_bin()
    if not xb:
        err = "Thiếu nhân định tuyến Proxy/VPN trên thiết bị! Hãy kiểm tra lại bản firmware hoặc khởi động lại router."
        _LAST_ERRORS[pid] = err
        log("[Xray]", err)
        return False

    cpath = conf_path_for(pid)
    # QUAN TRỌNG: Xray xác định định dạng file theo đuôi `.json` — KHÔNG dùng `.json.new` (Xray báo "Failed to get format")!
    tmp_path = f"{XRAY_CONF_PREFIX}{_safe_pid(pid)}_tmp.json"

    # Thử lần lượt 3 mức tương thích cấu hình (hiện đại -> Xray cũ 1.4/1.5 -> tương thích tối đa)
    last_chk_err = ''
    chosen_ok = False
    for tier in (0, 1, 2):
        try:
            conf = build_proxy_config(p, pt, settings, use_tproxy, relay_p=relay_p, compat_tier=tier)
        except Exception as e:
            last_chk_err = f"Lỗi dựng cấu hình: {e}"
            continue
        with open(tmp_path, 'w') as f:
            json.dump(conf, f, indent=2)
        ok_test, chk_out = _test_xray_config(tmp_path)
        if ok_test:
            chosen_ok = True
            if tier > 0:
                log(f"[Xray] Đã dùng chế độ tương thích tier={tier} cho {p.get('name', pid)}")
            break
        last_chk_err = chk_out[-280:] if chk_out else 'xray -test trả về mã lỗi'

    if not chosen_ok:
        err = f"Cấu hình Xray không hợp lệ ({p.get('name', pid)}): {last_chk_err}"
        _LAST_ERRORS[pid] = err
        try:
            with open(XRAY_LOG, 'a') as lf:
                lf.write(f"[CONFIG LỖI {pid}] {last_chk_err}\n")
        except Exception:
            pass
        try:
            os.remove(tmp_path)
        except Exception:
            pass
        return False

    # Dừng bản cũ của ĐÚNG proxy này (nếu có) trước khi mở cổng mới
    _stop_instance(pid)
    os.replace(tmp_path, cpath)

    env = {**os.environ, "GOGC": _optimal_gogc(), "GOMAXPROCS": "4"}
    err_cap = f'/tmp/.khanh_xerr_{_safe_pid(pid)}.log'
    cmd = xray_cmd(cpath, test=False)
    if shutil.which('nice'):
        cmd = ['nice', '-n', '-10'] + cmd
    try:
        lf = open(err_cap, 'wb')
        proc = subprocess.Popen(
            cmd,
            stdout=lf,
            stderr=lf,
            start_new_session=True,
            env=env,
        )
        lf.close()
    except Exception as e:
        err = f"Không chạy được {xb} cho {p.get('name', pid)}: {e}"
        _LAST_ERRORS[pid] = err
        log("[Xray]", err)
        return False

    if not _wait_port(pt['web'], proc=proc, timeout=12.0):
        detail = ''
        try:
            with open(err_cap, 'r', encoding='utf-8', errors='ignore') as ef:
                detail = ' '.join(ef.read().strip().splitlines()[-3:])[:220]
            if detail:
                with open(XRAY_LOG, 'ab') as xl:
                    xl.write(f"[START LỖI {pid}] {detail}\n".encode('utf-8', 'ignore'))
        except Exception:
            pass
        rc_info = f" (exit={proc.poll()})" if proc.poll() is not None else " (quá 12s chưa mở cổng)"
        err = f"Xray cho {p.get('name', pid)} không mở được cổng {pt['web']}{rc_info}" + (f": {detail}" if detail else "")
        _LAST_ERRORS[pid] = err
        log("[Xray]", err)
        _stop_instance(pid)
        return False

    _LAST_ERRORS.pop(pid, None)
    _INSTANCES[pid] = {
        "sig": _proxy_sig(p, pt, settings, use_tproxy, relay_p=relay_p),
        "proc": proc,
        "conf": cpath,
        "web": pt['web'],
        "dns": pt['dns'],
        "udp": pt['udp'],
        "http": pt.get('http', 0),
    }
    return True


def _resolve_relay_for(p, all_proxies):
    """Nếu proxy `p` chỉ kết nối được thông qua 1 relay (`via_relay`/`tcp_via`) và ping trực tiếp thất bại,
    tự động tìm relay đó trong kho để Xray nối xuyên qua `dialerProxy`!
    """
    rname = str(p.get('via_relay') or p.get('tcp_via') or '').strip()
    if not rname:
        return None
    relay = next((x for x in all_proxies if x['id'] != p['id'] and (x.get('name') == rname or x['id'] == rname)), None)
    if not relay:
        return None
    # Chỉ gắn dialerProxy nếu kết nối trực tiếp tới `p` thực sự đang lỗi
    if tcp_ping(p['ip'], p['port'], to=1.5) >= 0:
        return None
    return relay


def prepare_proxies(data, ports, desired_ids, use_tproxy, force=False):
    """Đảm bảo mọi proxy trong `desired_ids` đều đang chạy đúng cấu hình.

    QUAN TRỌNG:
    - Proxy nào đã chạy đúng cấu hình và còn sống thì GIỮ NGUYÊN (0ms gián đoạn!).
    - Chưa dừng proxy thừa ở bước này; `cleanup_unused_proxies()` sẽ chạy SAU khi
      iptables đã chuyển hướng nguyên tử xong.
    - Trả về: (ready_pids: set, failed_pids: set, restarted_dns_ports: set)
    """
    # Dọn tiến trình legacy /tmp/xray.json (nếu còn sót từ phiên bản cũ)
    legacy = _find_pids_by_conf('/tmp/xray.json')
    if legacy:
        _kill_pids(legacy)
        try:
            os.remove('/tmp/xray.json')
        except Exception:
            pass

    all_proxies = data.get('proxies', [])
    pmap = {p['id']: p for p in all_proxies}
    settings = data.get('settings', {})
    ready_pids = set()
    failed_pids = set()
    restarted_dns_ports = set()

    for pid in sorted(desired_ids):
        p = pmap.get(pid)
        pt = ports.get(pid)
        if not p or not pt:
            failed_pids.add(pid)
            continue

        relay_p = _resolve_relay_for(p, all_proxies)
        sig = _proxy_sig(p, pt, settings, use_tproxy, relay_p=relay_p)
        inst = _INSTANCES.get(pid)

        # Kiểm tra xem có thể tái sử dụng tiến trình đang chạy hay không
        if not force and inst and inst['sig'] == sig and _is_instance_alive(pid):
            ready_pids.add(pid)
            continue

        # Nếu tiến trình sống sót từ lần chạy app trước (cùng file conf & cùng port)
        cpath = conf_path_for(pid)
        if not force and not inst and _find_pids_by_conf(cpath) and _port_listening(pt['web']):
            try:
                expected_conf = build_proxy_config(p, pt, settings, use_tproxy, relay_p=relay_p)
                with open(cpath) as f:
                    cur_conf = json.load(f)
                if cur_conf == expected_conf:
                    _INSTANCES[pid] = {
                        "sig": sig, "proc": None, "conf": cpath,
                        "web": pt['web'], "dns": pt['dns'], "udp": pt['udp'],
                        "http": pt.get('http', 0),
                    }
                    ready_pids.add(pid)
                    continue
            except Exception:
                pass

        # Cần khởi động / khởi động lại RIÊNG proxy này
        ok = _start_instance(p, pt, settings, use_tproxy, relay_p=relay_p) if relay_p else _start_instance(p, pt, settings, use_tproxy)
        if ok:
            ready_pids.add(pid)
            restarted_dns_ports.add(pt['dns'])
        else:
            failed_pids.add(pid)

    return ready_pids, failed_pids, restarted_dns_ports


def cleanup_unused_proxies(desired_ids):
    """Dừng các tiến trình xray của proxy không còn thiết bị / Wi-Fi / toàn mạng nào dùng."""
    desired_confs = {conf_path_for(pid) for pid in desired_ids}
    stopped_dns_ports = set()

    for pid in list(_INSTANCES.keys()):
        if pid not in desired_ids:
            stopped_dns_ports.add(_INSTANCES[pid]['dns'])
            _stop_instance(pid)

    # Dọn các tiến trình mồ côi (/tmp/xray_px_*.json) không còn trong desired_ids
    for cpath, pids in _find_all_managed_pids().items():
        if cpath not in desired_confs:
            _kill_pids(pids)
            try:
                if os.path.exists(cpath):
                    os.remove(cpath)
            except Exception:
                pass

    return stopped_dns_ports


def stop_all_proxy_instances():
    """Dừng tất cả tiến trình Xray định tuyến (KHÔNG đụng đường hầm Tailscale hay test)."""
    for pid in list(_INSTANCES.keys()):
        _stop_instance(pid)
    for cpath, pids in _find_all_managed_pids().items():
        _kill_pids(pids)
        try:
            if os.path.exists(cpath):
                os.remove(cpath)
        except Exception:
            pass
    _LAST_ERRORS.clear()


def any_xray_running():
    """True nếu có ít nhất 1 tiến trình Xray định tuyến đang hoạt động."""
    for pid in list(_INSTANCES.keys()):
        if _is_instance_alive(pid):
            return True
    return bool(_find_all_managed_pids())


def get_running_proxy_ids():
    return {pid for pid in list(_INSTANCES.keys()) if _is_instance_alive(pid)}


def get_running_http_port(pid):
    """Trả về cổng HTTP cục bộ (127.0.0.1:<port>) của tiến trình Xray đang chạy cho `pid`, hoặc 0."""
    if not pid:
        return 0
    inst = _INSTANCES.get(pid)
    if inst and inst.get('http') and _is_instance_alive(pid):
        hp = int(inst['http'])
        if _port_listening(hp):
            return hp
    return 0


def get_active_local_http_proxy():
    """Trả về `(pid, http_port)` của VPN đang chạy toàn hệ thống (ưu tiên `global_proxy`).
    Giúp Link Sub, kiểm tra IPv4/Ping qua VPN và Test VPN tái sử dụng trực tiếp đường hầm đang sống!
    """
    from core.store import load_proxy_data
    try:
        st = (load_proxy_data() or {}).get('settings') or {}
        gp = str(st.get('global_proxy') or '')
        if st.get('global_on') and gp:
            hp = get_running_http_port(gp)
            if hp:
                return gp, hp
    except Exception:
        pass
    for pid in list(_INSTANCES.keys()):
        hp = get_running_http_port(pid)
        if hp:
            return pid, hp
    return '', 0


def get_last_errors():
    return dict(_LAST_ERRORS)

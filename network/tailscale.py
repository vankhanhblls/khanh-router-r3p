import json
import os
import re
import select
import shutil
import signal
import socket
import subprocess
import time

from core.config import (
    APPLY_LOCK,
    IP_RE,
    SSH_OPEN_FLAG,
    TS_PROXY_PORT,
    TS_PROXY_VARS,
    TS_SSH_FLAG,
    TS_TUN_CONF,
)
from core.license import gsheet_call
from core.shell import bad, good, later, log, run, run_cmd, run_rc, uci, uci_dump
from core.store import load_auth
from proxy.engine import reapply_later
from proxy.firewall import sync_extra
from proxy.parser import build_outbound, smart_proxy_candidates, tcp_ping
from proxy.rotation import ev

TS_STATE = {
    "ip": "", "sent": 0.0, "link": "", "link_sent": 0.0, "prefs": 0.0, "ssh_fix": False,
    "via": "direct", "via_name": "Trực tiếp", "pid": "", "proc": None, "fails": 0, "nostat": 0, "restarts": 0,
    "last_restart": 0.0, "boot": 0.0, "sig": "", "err": "", "push_t": 0.0, "note_t": 0.0,
    "direct_retry": 0.0, "direct_chk": 0.0, "argv": [], "env": {}, "argv_t": 0.0,
    "stuck": 0, "relogin_t": 0.0, "relogin_n": 0,
}

TS_LOGIN_RE = re.compile(
    r'logged out|needs? login|key (has )?expired|node key|re-?authenticat|not authorized|invalid key|machine (was )?deleted',
    re.I,
)


def ts_bin():
    for p in ('/usr/sbin/tailscale', '/usr/bin/tailscale'):
        if os.path.exists(p):
            return p
    return shutil.which('tailscale') or ''


def dropbear_ports():
    ports = []
    try:
        for o in uci_dump('dropbear').values():
            if o.get('.type') != 'dropbear':
                continue
            p = str(o.get('Port', '22')).strip()
            p = int(p) if p.isdigit() and 1 <= int(p) <= 65535 else 22
            if p not in ports:
                ports.append(p)
    except Exception:
        pass
    return ports or [22]


def dropbear_port():
    return dropbear_ports()[0]


def ssh_block_wanted():
    if os.path.exists(SSH_OPEN_FLAG):
        return False
    return bool(ts_bin())


def ssh_block_active():
    out = run_cmd("iptables -w -S BLOCK_SSH 2>/dev/null")
    return all(f'--dport {p} -j DROP' in out for p in dropbear_ports())


def ssh_port_open(port=22, ts_ip=''):
    hx = f"{int(port):04X}"
    ok_ad = set()
    if IP_RE.match(ts_ip or ''):
        try:
            b = [int(x) for x in ts_ip.split('.')]
            ok_ad = {''.join(f"{x:02X}" for x in b), ''.join(f"{x:02X}" for x in reversed(b))}
        except Exception:
            pass
    for fn in ('/proc/net/tcp', '/proc/net/tcp6'):
        try:
            with open(fn) as fh:
                lines = fh.read().splitlines()[1:]
            for line in lines:
                f = line.split()
                if len(f) > 3 and f[3] == '0A':
                    ad, pt = f[1].rsplit(':', 1)
                    if pt == hx and (set(ad) <= {'0'} or ad in ok_ad):
                        return True
        except Exception:
            pass
    return False


def ts_fix_dropbear():
    try:
        if ssh_block_wanted() and not ssh_block_active():
            if APPLY_LOCK.locked():
                return
            sync_extra()
            if not ssh_block_active():
                log("SSH: chưa nạp được luật chặn LAN/WAN nên CHƯA bật dropbear (tránh lộ SSH)")
                return
        changed = False
        for sec, o in uci_dump('dropbear').items():
            if o.get('.type') == 'dropbear' and 'Interface' in o:
                uci('delete', f'dropbear.{sec}.Interface')
                changed = True
        if changed:
            uci('commit', 'dropbear')
        run_cmd("/etc/init.d/dropbear disable")
        if changed or not run(['pidof', 'dropbear']):
            run_cmd("/etc/init.d/dropbear restart")
            log("SSH: đã bật dropbear (chỉ Tailscale vào được, LAN/WAN bị chặn)")
    except Exception as e:
        log(f"ts_fix_dropbear lỗi: {e!r}")


def ts_ssh_sync():
    try:
        want = ssh_block_wanted()
        has = ssh_block_active()
        if want != has and not APPLY_LOCK.locked():
            log(f"SSH: {'bật' if want else 'gỡ'} luật chặn SSH ngoài Tailscale")
            sync_extra()
            has = ssh_block_active()
        if has == want and time.time() - TS_STATE.get('ssh_t2', 0) > 60 and not ssh_port_open(dropbear_port(), TS_STATE.get('ip', '')):
            TS_STATE['ssh_t2'] = time.time()
            ts_fix_dropbear()
    except Exception:
        pass


def act_ssh_status(d):
    return {
        "ok": True,
        "tailscale_installed": bool(ts_bin()),
        "block_wanted": ssh_block_wanted(),
        "block_active": ssh_block_active(),
        "rescue_flag": os.path.exists(SSH_OPEN_FLAG),
        "ports": dropbear_ports(),
        "listening": ssh_port_open(dropbear_port(), TS_STATE.get('ip', '')),
        "tailscale_ip": TS_STATE.get('ip', ''),
    }


def ts_status(tb):
    try:
        r = subprocess.run([tb, 'status', '--json'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=12)
        return json.loads(r.stdout.decode('utf-8', 'ignore') or '{}')
    except Exception:
        return {}


def ts_ssh_arg():
    return '--ssh=true' if os.path.exists(TS_SSH_FLAG) else '--ssh=false'


def ts_runssh(tb):
    try:
        r = subprocess.run([tb, 'debug', 'prefs'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10)
        return bool(json.loads(r.stdout.decode('utf-8', 'ignore') or '{}').get('RunSSH'))
    except Exception:
        return None


def ts_set_prefs(tb):
    flag = ts_ssh_arg()
    want = flag.endswith('true')
    rc = run_rc(f"{tb} set {flag} --accept-dns=false", 30)
    cur = ts_runssh(tb)
    if rc != 0 or (cur is not None and cur != want):
        log(f"Tailscale: RunSSH={cur}, cần {want} -> đặt lại bằng 'up --reset'")
        run_rc(f"{tb} up --reset {flag} --accept-dns=false --timeout=20s", 40)


def ts_get_link(tb, force=False):
    link, buf = '', b''
    args = [tb, 'up', ts_ssh_arg(), '--accept-dns=false', '--reset'] + (['--force-reauth'] if force else [])
    try:
        p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except Exception:
        return ''
    end = time.time() + 30
    try:
        fd = p.stdout.fileno()
        while time.time() < end:
            r, _, _ = select.select([fd], [], [], 1)
            if r:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                buf += chunk
                m = re.search(rb'(https://[^\s]+/a/[A-Za-z0-9_-]+)', buf)
                if m:
                    link = m.group(1).decode('utf-8', 'ignore')
                    break
            elif p.poll() is not None:
                break
    finally:
        try:
            p.terminate()
        except Exception:
            pass
        try:
            p.wait(timeout=3)
        except Exception:
            pass
    return link or ts_status(tb).get('AuthURL', '') or ''


def ts_login_needed(sj):
    try:
        if TS_LOGIN_RE.search(' | '.join(str(x) for x in (sj.get('Health') or []))):
            return True
        if (sj.get('Self') or {}).get('Expired'):
            return True
    except Exception:
        pass
    return False


def ts_direct_ok():
    try:
        with socket.create_connection(('controlplane.tailscale.com', 443), timeout=5):
            return True
    except Exception:
        if shutil.which('curl'):
            out = run(
                ['curl', '-s', '-o', '/dev/null', '-m', '6', '-w', '%{http_code}', 'https://controlplane.tailscale.com/key?v=71'],
                10,
            )
            return out.strip()[-3:] == '200'
        return False


def ts_candidates(limit=20):
    from proxy.smart_egress import discover_alive_proxies
    return discover_alive_proxies(limit=limit, prefer=TS_STATE.get('pid', ''), include_dead=True)


def ts_kill_tunnels():
    me = os.getpid()
    try:
        for pid in os.listdir('/proc'):
            if not pid.isdigit() or int(pid) == me:
                continue
            try:
                with open(f'/proc/{pid}/cmdline', 'rb') as f:
                    cl = f.read()
            except Exception:
                continue
            if TS_TUN_CONF.encode() in cl:
                try:
                    os.kill(int(pid), signal.SIGKILL)
                except Exception:
                    pass
    except Exception:
        pass


def ts_tun_stop():
    p = TS_STATE.get('proc')
    TS_STATE['proc'] = None
    if p:
        try:
            p.kill()
        except Exception:
            pass
        try:
            p.wait(timeout=3)
        except Exception:
            pass
    ts_kill_tunnels()
    try:
        os.remove(TS_TUN_CONF)
    except Exception:
        pass


def ts_tun_alive():
    try:
        with socket.create_connection(('127.0.0.1', TS_PROXY_PORT), timeout=1):
            return True
    except Exception:
        return False


def ts_tun_start(px):
    from proxy.xray_mgr import xray_bin, xray_cmd

    ts_tun_stop()
    if not xray_bin():
        return False
    conf = {
        "log": {"loglevel": "none"},
        "inbounds": [{"port": TS_PROXY_PORT, "listen": "127.0.0.1", "protocol": "http"}],
        "outbounds": [build_outbound(px, 'ts_out')],
    }
    with open(TS_TUN_CONF, 'w') as f:
        json.dump(conf, f)
    try:
        TS_STATE['proc'] = subprocess.Popen(
            xray_cmd(TS_TUN_CONF, test=False),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            env={**os.environ, "GOGC": "20"},
        )
    except Exception:
        return False
    for _ in range(40):
        if TS_STATE['proc'].poll() is not None:
            break
        if ts_tun_alive():
            return True
        time.sleep(0.2)
    ts_tun_stop()
    return False


def ts_tun_works():
    out = run(
        ['curl', '-s', '-o', '/dev/null', '-m', '10', '-w', '%{http_code}', '-x', f'http://127.0.0.1:{TS_PROXY_PORT}',
         'https://controlplane.tailscale.com/key?v=71'],
        16,
    )
    return out.strip()[-3:] == '200'


def ts_ctl_reachable():
    if TS_STATE['via'] == 'proxy':
        return ts_tun_alive() and ts_tun_works()
    return ts_direct_ok()


def ts_push(a, ip, link, status):
    st = TS_STATE
    r = gsheet_call(
        'tailscale', a['user'], a.get('phone', ''),
        ts_ip=ip, ts_link=link, ts_via=st['via_name'], ts_status=status,
        ts_restarts=st['restarts'], ts_err=st['err'], ts_time=time.strftime('%H:%M:%S %d/%m/%Y'),
    )
    return r is not None


def ts_push_link(a, link):
    st = TS_STATE
    st['push_t'] = time.time()
    if ts_push(a, 'Đang chờ', link, 'needslogin'):
        st['link'], st['link_sent'] = link, time.time()
        log(f"Tailscale Worker: Đã gửi link đăng ký mới lên máy chủ: {link}")
        return True
    return False


def ts_force_relogin(tb, why):
    st = TS_STATE
    if time.time() - st['relogin_t'] < 240:
        return ''
    st['relogin_t'] = time.time()
    st['relogin_n'] += 1
    msg = f"Tailscale: {why} → đăng xuất và xin link đăng ký mới"
    log(msg)
    ev(msg)
    run([tb, 'logout'], 15)
    time.sleep(2)
    link = ts_get_link(tb, force=True)
    st.update(ip='', sig='', ssh_fix=False, fails=0, stuck=0, link='')
    return link


def ts_daemon_info():
    for pid in run(['pidof', 'tailscaled'], 3).split():
        try:
            with open(f'/proc/{pid}/cmdline', 'rb') as f:
                argv = [x.decode('utf-8', 'ignore') for x in f.read().split(b'\0') if x]
            env = {}
            with open(f'/proc/{pid}/environ', 'rb') as f:
                for kv in f.read().split(b'\0'):
                    if b'=' in kv:
                        k, v = kv.split(b'=', 1)
                        env[k.decode('utf-8', 'ignore')] = v.decode('utf-8', 'ignore')
            if argv:
                return argv, env
        except Exception:
            continue
    return [], {}


def ts_cache_argv(adopt=False):
    st = TS_STATE
    argv, env = ts_daemon_info()
    if not argv or 'tailscaled' not in os.path.basename(argv[0]):
        return
    ours = f'http://127.0.0.1:{TS_PROXY_PORT}'
    if env.get('HTTPS_PROXY', '') == ours:
        if adopt:
            st['via'], st['via_name'] = 'proxy', 'Proxy/VPN (nhận lại sau khi app khởi động lại)'
        if st['argv']:
            return
    st['argv'] = argv
    st['env'] = {k: v for k, v in env.items() if k not in TS_PROXY_VARS and k not in ('NO_PROXY', 'no_proxy')}
    st['argv_t'] = time.time()


def ts_proxy_up(avoid=''):
    from proxy.smart_egress import mark_route_success

    st = TS_STATE
    cands = ts_candidates(20)
    cands.sort(key=lambda p: p['id'] == avoid)
    for px in cands:
        try:
            if ts_tun_start(px) and ts_tun_works():
                st['pid'] = px['id']
                st['via_name'] = f"Proxy/VPN: {px.get('name', px['id'])}"
                mark_route_success(px)
                return True
        except Exception as e:
            log('ts_proxy_up lỗi:', repr(e))
    ts_tun_stop()
    return False


def ts_daemon_stop():
    run_cmd("/etc/init.d/tailscale stop 2>/dev/null; killall tailscaled 2>/dev/null")
    for _ in range(25):
        if not run(['pidof', 'tailscaled'], 3):
            return
        time.sleep(0.2)
    run_cmd("killall -9 tailscaled 2>/dev/null")
    time.sleep(0.5)


def ts_daemon_start(proxy=False):
    st = TS_STATE
    ts_daemon_stop()
    if not proxy:
        run_cmd("/etc/init.d/tailscale enable; /etc/init.d/tailscale start")
        return
    argv = st.get('argv') or [
        shutil.which('tailscaled') or '/usr/sbin/tailscaled',
        '--state=/etc/tailscale/tailscaled.state',
        '--socket=/var/run/tailscale/tailscaled.sock',
        '--port=41641',
    ]
    env = dict(st.get('env') or os.environ)
    url = f'http://127.0.0.1:{TS_PROXY_PORT}'
    for k in TS_PROXY_VARS:
        env[k] = url
    env['NO_PROXY'] = env['no_proxy'] = '127.0.0.1,localhost'
    try:
        os.makedirs('/var/run/tailscale', exist_ok=True)
    except Exception:
        pass
    try:
        subprocess.Popen(argv, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception as e:
        log('Tailscale: không chạy được tailscaled qua proxy:', repr(e))


def ts_reset_after_change():
    TS_STATE.update(boot=time.time(), fails=0, ip='', sig='', sent=0.0, link='', link_sent=0.0, prefs=0.0, ssh_fix=False)


def ts_switch(mode, why):
    st = TS_STATE
    if mode == 'proxy':
        if not ts_proxy_up(st.get('pid', '')):
            return False
        st['via'] = 'proxy'
        st['direct_retry'] = time.time() + 600
        msg = f"Tailscale: {why} → chuyển sang đi qua {st['via_name']}"
    else:
        ts_tun_stop()
        st.update(via='direct', via_name='Trực tiếp', pid='')
        msg = f"Tailscale: {why} → chuyển về đường trực tiếp"
    ts_daemon_start(mode == 'proxy')
    ts_reset_after_change()
    log(msg)
    ev(msg)
    return True


def ts_restart(why):
    st = TS_STATE
    st['last_restart'] = time.time()
    st['restarts'] += 1
    st['err'] = why
    msg = f"Tailscale lỗi ({why}) → tự khởi động lại"
    log(msg)
    ev(msg)
    if st['via'] == 'proxy' and not (ts_tun_alive() and ts_tun_works()):
        if not ts_proxy_up(st.get('pid', '')):
            ts_tun_stop()
            st.update(via='direct', via_name='Trực tiếp', pid='')
    ts_daemon_start(st['via'] == 'proxy')
    ts_reset_after_change()


def ts_recover(why, restart_ok=True):
    st, now = TS_STATE, time.time()
    direct_ok = ts_direct_ok()
    if st['via'] == 'direct':
        if not direct_ok:
            if ts_switch('proxy', "WAN không tới được máy chủ Tailscale"):
                return 'proxy'
            if now - st['note_t'] > 1800:
                st['note_t'] = now
                ev("Tailscale: WAN không có Internet và chưa có proxy/VPN nào sống để đi nhờ, sẽ tự thử lại")
            return ''
    else:
        if direct_ok and now >= st['direct_retry']:
            if ts_switch('direct', "WAN đã có Internet trở lại"):
                return 'direct'
        if not ts_tun_alive() or not ts_tun_works():
            if ts_proxy_up(st.get('pid', '')):
                return ''
            if direct_ok and ts_switch('direct', "proxy/VPN cho Tailscale đều chết"):
                return 'direct'
            return ''
    if restart_ok and now - st['last_restart'] >= 120:
        ts_restart(why)
        return 'restart'
    return ''


def ts_fw_zone():
    try:
        fw = uci_dump('firewall')
        if not fw:
            return False
        changed, found = False, False
        for sec, o in fw.items():
            if o.get('.type') != 'zone':
                continue
            devs = re.findall(r"[\w.+-]+", str(o.get('device', '')))
            nets = re.findall(r"[\w.+-]+", str(o.get('network', '')))
            if 'tailscale0' not in devs and 'tailscale' not in nets:
                continue
            found = True
            for k in ('input', 'output'):
                if str(o.get(k, '')).upper() != 'ACCEPT':
                    uci('set', f'firewall.{sec}.{k}=ACCEPT')
                    changed = True
        if not found:
            uci('delete', 'firewall.khanh_ts')
            for k, v in (
                ('firewall.khanh_ts', 'zone'), ('firewall.khanh_ts.name', 'khanh_ts'),
                ('firewall.khanh_ts.input', 'ACCEPT'), ('firewall.khanh_ts.output', 'ACCEPT'),
                ('firewall.khanh_ts.forward', 'REJECT'),
            ):
                uci('set', f'{k}={v}')
            uci('add_list', 'firewall.khanh_ts.device=tailscale0')
            changed = True
        if changed:
            uci('commit', 'firewall')
            log("Tailscale: đã mở firewall cho tailscale0 (vào router bằng IP Tailscale từ mạng ngoài)")
            ev("Tailscale: đã cấu hình vùng firewall cho tailscale0, đang nạp lại firewall")
            later("/etc/init.d/firewall reload", 1)
            reapply_later(15)
        return changed
    except Exception as e:
        log('ts_fw_zone lỗi:', repr(e))
        return False


def tailscale_worker():
    time.sleep(25)
    st = TS_STATE
    try:
        ts_cache_argv(adopt=True)
    except Exception:
        pass
    while True:
        wait = 30
        try:
            tb = ts_bin()
            if not tb:
                time.sleep(60)
                continue
            a = load_auth()
            now = time.time()
            ts_ssh_sync()

            if st['via'] == 'proxy' and not ts_tun_alive():
                if not ts_proxy_up(st.get('pid', '')):
                    ts_switch('direct', "đường hầm proxy/VPN của Tailscale đã chết và không còn proxy nào sống")
                    time.sleep(10)
                    continue
                log(f"Tailscale: đã dựng lại đường hầm {st['via_name']}")

            if now - st['boot'] < 20:
                time.sleep(5)
                continue

            if not run(['pidof', 'tailscaled'], 3):
                if now - st['last_restart'] < 60:
                    time.sleep(10)
                    continue
                ts_restart("tailscaled đã dừng")
                time.sleep(8)
                continue

            sj = ts_status(tb)
            if not sj:
                st['nostat'] += 1
                if st['nostat'] >= 3 and now - st['last_restart'] >= 90:
                    ts_restart("tailscaled không phản hồi")
                time.sleep(10)
                continue
            st['nostat'] = 0
            if st['via'] == 'direct' and (not st['argv'] or now - st['argv_t'] > 600):
                ts_cache_argv()

            bs = sj.get('BackendState', '')
            health = [str(x) for x in (sj.get('Health') or [])]
            ctl_bad = any(re.search(r'coordination server|unable to connect|not connected to the control', h, re.I) for h in health)
            me = sj.get('Self') or {}
            explicit = ts_login_needed(sj)
            offline = (me.get('Online') is False)

            if bs != 'NeedsLogin':
                unhealthy = explicit or (bs == 'Running' and (offline or ctl_bad)) or bs in ('Starting', 'NoState', 'Stopped', '')
                st['stuck'] = st['stuck'] + 1 if unhealthy else 0
                if st['stuck'] >= (2 if explicit else 8) and (explicit or ts_ctl_reachable()):
                    link = ts_force_relogin(tb, "máy có vẻ đã bị xóa / không còn được máy chủ Tailscale chấp nhận")
                    if link and a.get('hash'):
                        ts_push_link(a, link)
                    time.sleep(20)
                    continue
            else:
                st['stuck'] = 0

            if bs == 'Running':
                ips = sj.get('TailscaleIPs') or []
                ip4 = next((x for x in ips if IP_RE.match(str(x))), '') or (run_cmd(f"{tb} ip -4 2>/dev/null").split() or [''])[0]
                if IP_RE.match(ip4 or ''):
                    if f"inet {ip4}/" not in run_cmd("ip -4 addr show dev tailscale0 2>/dev/null"):
                        if now - st['last_restart'] >= 60:
                            log("Tailscale: tailscale0 mất địa chỉ -> khởi động lại Tailscale")
                            ts_restart("tailscale0 mất địa chỉ")
                        time.sleep(10)
                        continue
                    if ctl_bad:
                        st['fails'] += 1
                        if st['fails'] >= 2:
                            st['fails'] = 0
                            if ts_recover("mất liên lạc máy chủ điều khiển Tailscale", restart_ok=False):
                                continue
                    else:
                        st['fails'] = 0
                        st['err'] = ''
                    if now - st.get('fw_t', 0) > 300:
                        st['fw_t'] = now
                        ts_fw_zone()
                    if time.time() - st['prefs'] > 600:
                        ts_set_prefs(tb)
                        st['prefs'] = time.time()
                    if not st['ssh_fix'] or now - st.get('ssh_t', 0) > 600:
                        ts_fix_dropbear()
                        st['ssh_fix'] = True
                        st['ssh_t'] = now
                    if 'KH_TS' not in run_cmd("iptables -w -S INPUT") and not APPLY_LOCK.locked():
                        sync_extra()
                    if st['via'] == 'proxy' and now >= st['direct_retry'] and now - st['direct_chk'] >= 180:
                        st['direct_chk'] = now
                        if ts_direct_ok() and ts_switch('direct', "WAN đã có Internet trở lại"):
                            continue
                    if a.get('hash'):
                        sig = f"{ip4}|{st['via']}|{st['via_name']}"
                        if (sig != st['sig'] or now - st['sent'] > 1800) and now - st['push_t'] >= 60:
                            st['push_t'] = now
                            note = 'Đã đăng nhập (OK)' + (f" · Đang đi qua {st['via_name']}" if st['via'] == 'proxy' else '')
                            if ts_push(a, ip4, note, 'running'):
                                st.update(ip=ip4, sig=sig, sent=now, link='')
                                log(f"Tailscale Worker: Đã gửi IP lên hệ thống ({st['via_name']})")
                    if st['via'] == 'proxy':
                        wait = 15
                else:
                    st['fails'] += 1
                    wait = 15
                    if st['fails'] >= 3 and ts_recover("Tailscale chạy nhưng chưa có IP"):
                        continue

            elif bs in ('NeedsLogin', 'NoState', 'Stopped', ''):
                st['ip'] = ''
                st['sig'] = ''
                st['ssh_fix'] = False
                link = ''
                if bs in ('NeedsLogin', 'Stopped'):
                    link = sj.get('AuthURL', '') if bs == 'NeedsLogin' else ''
                    if not link:
                        link = ts_get_link(tb)
                    if not link and bs == 'NeedsLogin':
                        link = ts_get_link(tb, force=True)
                if link:
                    st['fails'] = 0
                    if a.get('hash') and (link != st['link'] or now - st['link_sent'] > 1800) and now - st['push_t'] >= 60:
                        ts_push_link(a, link)
                    wait = 45
                else:
                    st['fails'] += 1
                    wait = 15
                    if st['fails'] >= 2 and not ts_direct_ok() and ts_recover(f"WAN mất mạng, Tailscale kẹt ở {bs or 'không rõ'}"):
                        continue
                    if st['fails'] >= 3 and ts_ctl_reachable():
                        l2 = ts_force_relogin(tb, f"kẹt ở trạng thái {bs or 'không rõ'} nhưng mạng vẫn tới được máy chủ")
                        if l2 and a.get('hash'):
                            ts_push_link(a, l2)
                        continue
                    if st['fails'] >= 3 and ts_recover(f"Tailscale kẹt ở trạng thái {bs or 'không rõ'}"):
                        continue
            else:
                wait = 15
                if bs != 'NeedsMachineAuth':
                    st['fails'] += 1
                    if st['fails'] >= 2 and not ts_direct_ok() and ts_recover(f"WAN mất mạng, Tailscale kẹt ở {bs}"):
                        continue
                    if st['fails'] >= 6 and ts_recover(f"Tailscale kẹt ở trạng thái {bs}"):
                        continue
        except Exception as e:
            log(f"Lỗi Tailscale Worker: {e}")
        time.sleep(wait)


def act_ts_info(d):
    tb = ts_bin()
    st = TS_STATE
    bs = ''
    if tb and run(['pidof', 'tailscaled'], 3):
        sj = ts_status(tb)
        bs = sj.get('BackendState', '')
    return {
        "ok": True,
        "installed": bool(tb),
        "running": bool(run(['pidof', 'tailscaled'], 3)) if tb else False,
        "state": bs or ('Chưa cài' if not tb else 'Đã dừng'),
        "ip": st.get('ip', ''),
        "via": st.get('via', 'direct'),
        "via_name": st.get('via_name', 'Trực tiếp'),
        "restarts": st.get('restarts', 0),
        "err": st.get('err', ''),
        "link": st.get('link', ''),
        "ssh_block": ssh_block_active(),
    }


def act_ts_ctl(d):
    tb = ts_bin()
    if not tb:
        return bad("Router chưa cài Tailscale")
    op = str(d.get('op', ''))
    if op == 'proxy':
        ok = ts_switch('proxy', 'người dùng chuyển thủ công')
        return good(f"Đã chuyển Tailscale sang {TS_STATE.get('via_name')}") if ok else bad("Không tìm thấy Proxy/VPN nào hoạt động cho Tailscale")
    if op == 'direct':
        ts_switch('direct', 'người dùng chuyển thủ công')
        return good("Đã chuyển Tailscale về kết nối trực tiếp")
    if op == 'restart':
        ts_restart('người dùng khởi động lại thủ công')
        return good("Đang khởi động lại Tailscale…")
    return bad("Thao tác Tailscale không hợp lệ")

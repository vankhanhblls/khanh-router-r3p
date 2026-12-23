import os
import re
import socket
import subprocess
import threading
import time

from core.config import LOG_FILE, TZ_RE


def run_cmd(cmd, timeout=60):
    try:
        return subprocess.check_output(
            cmd, shell=True, stderr=subprocess.STDOUT, timeout=timeout
        ).decode('utf-8', 'ignore').strip()
    except Exception:
        return ""


def run(args, timeout=10):
    try:
        return subprocess.check_output(
            args, stderr=subprocess.STDOUT, timeout=timeout
        ).decode('utf-8', 'ignore').strip()
    except Exception as e:
        out = getattr(e, 'output', b'')
        return out.decode('utf-8', 'ignore').strip() if out else ""


def run_rc(cmd, timeout=20):
    try:
        return subprocess.call(
            cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout
        )
    except Exception:
        return 1


def run_batch(cmds):
    """Chạy nhiều lệnh shell trong 1 script duy nhất để giảm overhead và giữ tính nguyên tử."""
    if not cmds:
        return 0
    p = f"/tmp/.khanh_{os.getpid()}_{threading.get_ident()}.sh"
    try:
        with open(p, 'w') as f:
            f.write('\n'.join(cmds) + '\n')
        return subprocess.call(
            ['sh', p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120
        )
    except Exception:
        return 1
    finally:
        try:
            os.remove(p)
        except Exception:
            pass


def uci(*a):
    return run(['uci', '-q', *a])


def uci_dump(pkg):
    """Đọc cả gói UCI bằng 1 lệnh -> {section: {option: value, '.type': type}}."""
    secs = {}
    for line in uci('show', pkg).splitlines():
        m = re.match(r"^%s\.([^.=]+)\.([^=]+)=(.*)$" % re.escape(pkg), line)
        if m:
            v = m[3]
            if len(v) >= 2 and v[0] == "'" and v[-1] == "'":
                v = v[1:-1].replace("'\\''", "'")
            secs.setdefault(m[1], {})[m[2]] = v
            continue
        m = re.match(r"^%s\.([^.=]+)=(.*)$" % re.escape(pkg), line)
        if m:
            secs.setdefault(m[1], {})['.type'] = m[2].strip("'")
    return secs


def later(cmd, delay=2):
    subprocess.Popen(
        f"sleep {delay} && {cmd}",
        shell=True,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def log(*a):
    try:
        with open(LOG_FILE, 'a') as f:
            f.write(time.strftime('%H:%M:%S ') + ' '.join(str(x) for x in a) + '\n')
        if os.path.getsize(LOG_FILE) > 200000:
            with open(LOG_FILE) as f:
                tail = f.read()[-60000:]
            with open(LOG_FILE, 'w') as f:
                f.write(tail)
    except Exception:
        pass
    try:
        print(*a, flush=True)
    except Exception:
        pass


def bad(msg):
    return {"ok": False, "error": msg}


def good(msg="Đã lưu thành công"):
    return {"ok": True, "msg": msg}


def read_text(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except Exception:
        return ''


def apply_tz(tz=''):
    """Áp múi giờ cho chính process app để lịch chặn, lịch Wi-Fi và thống kê đúng giờ địa phương."""
    tz = tz or read_text('/etc/TZ') or uci('get', 'system.@system[0].timezone')
    if tz and TZ_RE.match(tz):
        os.environ['TZ'] = tz
        try:
            time.tzset()
        except Exception:
            pass


def port_free(port, host='0.0.0.0'):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def pick_free_port(low=32000, high=45000, host='127.0.0.1'):
    """Tìm cổng cục bộ trống an toàn, không đụng dải 10000-29999 của Xray proxy/TPROXY."""
    import random
    for _ in range(40):
        pt = random.randint(low, high)
        if port_free(pt, host):
            return pt
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind((host, 0))
    pt = s.getsockname()[1]
    s.close()
    return pt

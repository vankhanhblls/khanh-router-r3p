"""KHANH OS (Lite 4G & VPN Edition) — Entry point tối giản, siêu nhẹ."""

import os
import sys
import time

from flask import Flask

try:
    from waitress import serve as _waitress_serve
except Exception:
    _waitress_serve = None

_ROOT = os.path.dirname(os.path.abspath(__file__))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from core.config import CHANGELOG, DATA_DIR, VERSION  # noqa: E402
from core.integrity import verify_runtime_integrity  # noqa: E402
from core.shell import log, port_free  # noqa: E402
from core.store import boot_secret  # noqa: E402
from core.time_sync import enforce_gmt7  # noqa: E402
from network.system_info import lan_net  # noqa: E402
from web.routes import register_routes  # noqa: E402
from workers.runner import start_all_workers  # noqa: E402


def create_app():
    verify_runtime_integrity(strict=True)
    enforce_gmt7()
    app = Flask(
        __name__,
        static_folder=None,
        template_folder=None,
    )
    app.secret_key = boot_secret()
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Strict',
        SESSION_COOKIE_NAME='khos_sid',
        PERMANENT_SESSION_LIFETIME=86400 * 7,
        MAX_CONTENT_LENGTH=256 * 1024 * 1024,
    )
    register_routes(app)
    return app


app = create_app()


def listen_ports():
    ports = []
    pf = os.path.join(DATA_DIR, 'port.txt')
    fv = open(pf).read().strip() if os.path.exists(pf) else ''
    for v in (os.environ.get('KHANH_PORT', ''), fv):
        if v.isdigit() and 1 <= int(v) <= 65535:
            ports.append(int(v))
    for p in (80, 8080):
        if p not in ports:
            ports.append(p)
    return ports


def run_server():
    for port in listen_ports():
        for _ in range(3 if port == listen_ports()[0] else 1):
            if port_free(port):
                break
            time.sleep(2)
        else:
            continue
        lan = lan_net()[1]
        log(f"KHANH OS v{VERSION} chạy tại http://{lan}{'' if port == 80 else ':%d' % port}/")
        try:
            if _waitress_serve:
                _waitress_serve(app, host='0.0.0.0', port=port, threads=4, channel_timeout=60, cleanup_interval=30)
            else:
                app.run(host='0.0.0.0', port=port, threaded=True, use_reloader=False)
            return
        except Exception as e:
            log(f"Lỗi mở cổng {port}: {e!r}")
    sys.exit(1)


if __name__ == '__main__':
    try:
        # Hạ nhẹ độ ưu tiên CPU của giao diện Web để nhường toàn bộ CPU tức thời cho tiến trình VPN (Xray)
        os.nice(5)
    except Exception:
        pass
    verify_runtime_integrity(strict=True)
    enforce_gmt7()
    start_all_workers()
    run_server()

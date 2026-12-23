"""Khanh Router OS — Entry point chính (kiến trúc tách module)."""

import os
import sys
import threading
import time

from flask import Flask

try:
    from waitress import serve as _waitress_serve
except Exception:
    _waitress_serve = None

# Đảm bảo import tương đối từ thư mục gốc dù khởi chạy từ đâu
_ROOT = os.path.dirname(os.path.abspath(__file__))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

VERSION = '11.0.0'
CHANGELOG = (
    "11.0.0: Thêm Proxy/VPN Server tích hợp (SOCKS5/HTTP/VLESS/VMess) & quay đa luồng PPPoE (MACVLAN + Policy Routing, "
    "tự sinh Link Cục bộ LAN và Link Công khai Public IP, tự mở cổng tường lửa & đổi IP từng luồng); "
    "xóa hẳn 2 Wi-Fi gốc mặc định và phát sẵn bằng Wi-Fi ảo khi mới nạp ROM; "
    "sửa triệt để lỗi không quét được sóng Wi-Fi ở màn hình đăng ký (tích hợp rpcd-mod-iwinfo/iwinfo/iw + fallback 3 tầng)."
)

from core.config import DATA_DIR  # noqa: E402
from core.security import factory_snapshot, legacy_cleanup  # noqa: E402
from core.shell import apply_tz, log, port_free  # noqa: E402
from core.store import boot_secret  # noqa: E402
from network.system_info import lan_net  # noqa: E402
from system.updater import upd_boot_guard  # noqa: E402
from web.routes import register_routes  # noqa: E402
from workers.runner import start_all_workers  # noqa: E402


def create_app():
    app = Flask(
        __name__,
        static_folder=os.path.join(_ROOT, 'static'),
        template_folder=os.path.join(_ROOT, 'templates'),
    )
    app.secret_key = boot_secret()
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Strict',
        SESSION_COOKIE_NAME='krsid',
        PERMANENT_SESSION_LIFETIME=86400 * 7,
        MAX_CONTENT_LENGTH=8 * 1024 * 1024,
    )
    register_routes(app)
    return app


app = create_app()


def listen_ports():
    ports = []
    port_file = os.path.join(DATA_DIR, 'port.txt')
    file_val = open(port_file).read().strip() if os.path.exists(port_file) else ''
    for v in (os.environ.get('KHANH_PORT', ''), file_val):
        if v.isdigit() and 1 <= int(v) <= 65535:
            ports.append(int(v))
    for p in (80, 8080, 8888):
        if p not in ports:
            ports.append(p)
    return ports


def run_server():
    last = None
    for port in listen_ports():
        for _ in range(3 if port == listen_ports()[0] else 1):
            if port_free(port):
                break
            time.sleep(2)
        else:
            log(f"Cổng {port} đang được sử dụng, chuyển sang cổng dự phòng...")
            continue
        lan = lan_net()[1]
        log(f"Web quản trị chạy tại http://{lan}{'' if port == 80 else ':%d' % port}/")
        try:
            if _waitress_serve:
                _waitress_serve(app, host='0.0.0.0', port=port, threads=16, channel_timeout=120, cleanup_interval=30)
            else:
                log("Đang sử dụng máy chủ web dự phòng...")
                app.run(host='0.0.0.0', port=port, threaded=True, use_reloader=False)
            return
        except Exception as e:
            last = e
            log(f"Không chạy được trên cổng {port}: {e!r}")
    log(f"KHÔNG MỞ ĐƯỢC CỔNG NÀO: {last!r}")
    sys.exit(1)


if __name__ == '__main__':
    legacy_cleanup()
    threading.Thread(target=factory_snapshot, daemon=True).start()
    apply_tz()
    upd_boot_guard()
    start_all_workers()
    run_server()

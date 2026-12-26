"""Các luồng chạy nền tối giản & siêu nhẹ của KHANH OS (chỉ giữ giờ GMT+7, 4G, VPN Guard & DNS)."""

import threading
import time

from core.config import APPLY_LOCK
from core.integrity import verify_runtime_integrity
from core.shell import log, run_cmd
from core.time_sync import TIME_STATE, auto_sync_time, enforce_gmt7
from core.updater import ota_background_tick
from network.lte import lte_dash_refresh, lte_failover_tick, patch_openwrt_mbim_pin2
from network.system_info import PING, wan_devs
from proxy.dns_proxy import dns_worker
from proxy.engine import apply_all
from proxy.firewall import guard_off
from proxy.smart_egress import EGRESS_STATE, wan_direct_healthy


def time_sync_worker():
    """Luôn ép GMT+7 & tự động lấy giờ qua 4 tầng (Internet / Sóng trạm 4G NITZ 0đ / Cổng nhà mạng / VPN)
    kèm cập nhật Link Sub VPN tự động (24h) mà không tốn thêm luồng nền."""
    from core.store import load_proxy_data, save_proxy_data
    from proxy.parser import merge_sub, parse_sub

    enforce_gmt7()
    time.sleep(3)
    last_sub_chk = 0.0
    last_ota_chk = 0.0
    boot_t = time.time()
    while True:
        try:
            enforce_gmt7()
            now = time.time()
            need = (not TIME_STATE['synced']) or (time.gmtime(now).tm_year < 2024) or (now - TIME_STATE['last_sync'] >= 3600)
            if need:
                ok, delta, _ = auto_sync_time(force=True)
                if ok and delta > 30:
                    threading.Thread(target=lambda: apply_all(force=False), daemon=True).start()
            # Kiểm tra bản cập nhật hệ thống từ máy chủ sau khởi động 90s và định kỳ mỗi 2 giờ
            if (now - boot_t >= 90) and (last_ota_chk == 0.0 or (now - last_ota_chk >= 7200)):
                last_ota_chk = now
                threading.Thread(target=ota_background_tick, daemon=True).start()
            # Cập nhật Link Sub VPN tự động mỗi 24h (kiểm tra mỗi 1 giờ)
            if now - last_sub_chk >= 3600:
                last_sub_chk = now
                pd = load_proxy_data()
                changed = False
                for sub in pd.get('subs', []):
                    if sub.get('auto') and (int(now) - int(sub.get('last_up', 0)) > 86400):
                        try:
                            items, via = parse_sub(sub['url'], with_via=True)
                            if items:
                                merge_sub(pd, sub['url'], items)
                                sub['last_up'] = int(now)
                                sub['via'] = via
                                changed = True
                        except Exception:
                            pass
                if changed:
                    save_proxy_data(pd)
                    apply_all(force=False)
        except Exception as e:
            log('[TimeWorker]', repr(e))
        time.sleep(45 if not TIME_STATE['synced'] else 600)


def lte_monitor_worker():
    """Tự vá lỗi PIN2 Dell DW5821e + đọc sóng 4G & SMS chu kỳ thưa để giảm tải tối đa cho CPU."""
    time.sleep(8)
    try:
        patched, pmsg = patch_openwrt_mbim_pin2()
        if patched:
            log(pmsg)
            run_cmd("(/etc/init.d/network reload; sleep 2; ifup wwan) >/dev/null 2>&1 &")
    except Exception:
        pass
    tick = 0
    while True:
        try:
            lte_dash_refresh(include_sms=(tick % 3 == 0))
            lte_failover_tick()
            tick += 1
        except Exception:
            pass
        time.sleep(45)


def guard_worker():
    """Giám sát WAN ping nhẹ & tự khôi phục luật VPN (chu kỳ 45s giảm tối đa fork trên MIPS)."""
    last_wd = ''
    tick = 0
    while True:
        time.sleep(45)
        try:
            # Tái kiểm tra toàn vẹn chữ ký số ROM định kỳ chống chỉnh sửa nóng khi đang chạy
            if tick % 4 == 0:
                verify_runtime_integrity(strict=True)
            tick += 1
            direct_ok = wan_direct_healthy(force=True)
            PING['ms'] = EGRESS_STATE['wan_ms'] if direct_ok else -1
            PING['t'] = time.time()

            nat_pre = run_cmd("iptables -w -t nat -S PREROUTING")
            ok = ('PROXY_REDIRECT' in nat_pre) or ('PROXY_REDIRECT_N' in nat_pre)
            if not APPLY_LOCK.locked() and 'KH_GUARD' in run_cmd("iptables -w -S FORWARD"):
                guard_off()
            wd = ','.join(wan_devs())
            if not ok or (last_wd and wd != last_wd):
                apply_all(force=False)
            last_wd = wd
        except Exception:
            pass


def bg_apply():
    for _ in range(3):
        try:
            apply_all(force=True)
            return
        except Exception:
            time.sleep(8)


def start_all_workers():
    for fn in (
        time_sync_worker,
        dns_worker,
        lte_monitor_worker,
        guard_worker,
        bg_apply,
    ):
        threading.Thread(target=fn, daemon=True).start()

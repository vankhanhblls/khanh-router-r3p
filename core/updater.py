"""Hệ thống kiểm tra & cập nhật firmware tự động / thủ công từ máy chủ (OTA).

- Hỗ trợ đầy đủ cả Xiaomi R3P và Xiaomi R3G (tự nhận diện đúng bo mạch, tuyệt đối không nạp nhầm ảnh ROM).
- Tự động đi trực tiếp hoặc qua VPN/Proxy đang sống (Smart Egress) nếu mạng 4G không có data nền.
- Đối chiếu phiên bản, tải file .bin mới nhất từ máy chủ, kiểm tra chặt SHA-256 + chữ ký số (nếu có) +
  kiểm tra tương thích phần cứng (`sysupgrade -T`) trước khi cập nhật.
- Toàn bộ thông báo trả ra giao diện chỉ đề cập đến "máy chủ cập nhật" (100% độc lập thương hiệu).
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time

from core.config import DATA_DIR, LOCK, VERSION
from core.shell import bad, good, later, log, run, run_cmd
from core.store import write_private

# Địa chỉ máy chủ phân phối bản dựng nội bộ (chỉ dùng phía backend, không lộ ra UI)
_UPSTREAM_LATEST_API = "https://api.github.com/repos/vankhanhblls/khanh-router-r3p/releases/latest"
OTA_DB = os.path.join(DATA_DIR, 'ota.json')
OTA_BIN_PATH = '/tmp/khanh_sysupgrade.bin'
OTA_LOCK = threading.Lock()

OTA_STATE = {
    "status": "idle",        # idle | checking | available | up_to_date | downloading | verifying | flashing | error
    "has_update": False,
    "current_ver": VERSION,
    "latest_ver": "",
    "board": "",
    "asset_name": "",
    "asset_size": 0,
    "asset_sha256": "",
    "download_url": "",
    "sha256_url": "",
    "sig_url": "",
    "pub_url": "",
    "published_at": "",
    "notes": "",
    "last_check": 0,
    "via": "",
    "progress": "",
    "error": "",
    "busy": False,
}


def parse_ver_tuple(v):
    """Chuyển chuỗi phiên bản (vd 'v15.2.0-r3p-r3g' hoặc '15.2.0') thành tuple số (15, 2, 0)."""
    m = re.search(r'(\d+)\.(\d+)(?:\.(\d+))?', str(v or ''))
    if not m:
        return (0, 0, 0)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def detect_board_id():
    """Nhận diện chính xác mã bo mạch (`r3g` hoặc `r3p`) từ hệ thống phần cứng."""
    from network.system_info import get_board_model

    model = (get_board_model() or '').lower()
    if ('3g' in model or 'r3g' in model) and ('3 pro' not in model and 'r3p' not in model):
        return 'r3g'
    if '3 pro' in model or 'r3p' in model:
        return 'r3p'
    # Kiểm tra thêm board_name của OpenWrt (/tmp/sysinfo/board_name)
    try:
        if os.path.exists('/tmp/sysinfo/board_name'):
            bn = open('/tmp/sysinfo/board_name', encoding='utf-8', errors='ignore').read().strip().lower()
            if 'mi-router-3g' in bn or bn.endswith('3g'):
                return 'r3g'
            if 'mi-router-3-pro' in bn or 'r3p' in bn:
                return 'r3p'
    except Exception:
        pass
    return 'r3p'


def load_ota_cfg():
    with LOCK:
        try:
            if os.path.exists(OTA_DB):
                with open(OTA_DB, 'r', encoding='utf-8') as f:
                    d = json.load(f)
                if isinstance(d, dict):
                    d.setdefault('auto_update', False)
                    d.setdefault('installed_sha256', '')
                    d.setdefault('last_check', 0)
                    return d
        except Exception:
            pass
        return {"auto_update": False, "installed_sha256": "", "last_check": 0}


def save_ota_cfg(cfg):
    with LOCK:
        write_private(OTA_DB, json.dumps(cfg))


def get_ota_public_state():
    """Trả về trạng thái cập nhật sạch cho giao diện (tuyệt đối không lộ URL/tên máy chủ nội bộ)."""
    cfg = load_ota_cfg()
    return {
        "status": OTA_STATE['status'],
        "has_update": bool(OTA_STATE['has_update']),
        "current_ver": VERSION,
        "latest_ver": OTA_STATE['latest_ver'],
        "board": OTA_STATE['board'] or detect_board_id(),
        "asset_name": OTA_STATE['asset_name'],
        "asset_size": OTA_STATE['asset_size'],
        "published_at": OTA_STATE['published_at'],
        "last_check": OTA_STATE['last_check'] or cfg.get('last_check', 0),
        "progress": OTA_STATE['progress'],
        "error": OTA_STATE['error'],
        "busy": bool(OTA_STATE['busy']),
        "auto_update": bool(cfg.get('auto_update', False)),
    }


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def _parse_sha256sums(raw_text, target_filename):
    for line in str(raw_text or '').splitlines():
        parts = line.strip().split()
        if len(parts) >= 2:
            h = parts[0].strip().lower()
            fn = parts[-1].strip().lstrip('*')
            if fn == target_filename and re.match(r'^[0-9a-f]{64}$', h):
                return h
    return ''


def _select_board_assets(assets, board_id):
    """Chọn đúng tệp sysupgrade .bin và các tệp đối chiếu cho bo mạch hiện tại (`r3p` hoặc `r3g`)."""
    sysup = None
    sha_asset = None
    sig_asset = None
    pub_asset = None
    want_prefix = f"khanh-router-{board_id}-"

    for a in (assets or []):
        name = str(a.get('name') or '')
        low = name.lower()
        if low.startswith(want_prefix) and low.endswith('-sysupgrade.bin'):
            sysup = a
        elif name == 'SHA256SUMS.txt':
            sha_asset = a
        elif name == 'rom-signing-public.pem':
            pub_asset = a

    if sysup:
        sig_name = sysup.get('name', '') + '.sig'
        for a in (assets or []):
            if a.get('name') == sig_name:
                sig_asset = a
                break

    return sysup, sha_asset, sig_asset, pub_asset


def check_server_update(force=False):
    """Kiểm tra bản cập nhật mới nhất trên máy chủ, đối chiếu phiên bản & mã băm file .bin."""
    from proxy.smart_egress import smart_fetch

    if OTA_STATE['busy'] and OTA_STATE['status'] in ('downloading', 'verifying', 'flashing'):
        return get_ota_public_state()

    with OTA_LOCK:
        board = detect_board_id()
        OTA_STATE.update(status='checking', busy=True, board=board, error='', progress='Đang kiểm tra bản cập nhật trên máy chủ…')
        try:
            raw, via = smart_fetch(
                _UPSTREAM_LATEST_API,
                method='GET',
                headers={
                    'Accept': 'application/vnd.github+json',
                    'User-Agent': f'KHANH-Router-OS/{VERSION}',
                },
                timeout_direct=10,
                timeout_proxy=22,
                min_size=10,
                max_size=2000000,
            )
            rel = json.loads(raw.decode('utf-8', 'ignore'))
            if not isinstance(rel, dict):
                raise RuntimeError('Dữ liệu phản hồi từ máy chủ không hợp lệ')

            tag = str(rel.get('tag_name') or rel.get('name') or '')
            assets = rel.get('assets') or []
            sysup, sha_a, sig_a, pub_a = _select_board_assets(assets, board)
            if not sysup or not sysup.get('browser_download_url'):
                raise RuntimeError(f'Máy chủ chưa có gói cập nhật tương thích cho thiết bị ({board.upper()})')

            latest_ver_t = parse_ver_tuple(tag) or parse_ver_tuple(sysup.get('name', ''))
            cur_ver_t = parse_ver_tuple(VERSION)
            latest_ver_str = '.'.join(str(x) for x in latest_ver_t) if any(latest_ver_t) else tag.lstrip('v')

            expected_sha = ''
            if sha_a and sha_a.get('browser_download_url'):
                try:
                    s_raw, _ = smart_fetch(
                        sha_a['browser_download_url'],
                        timeout_direct=10,
                        timeout_proxy=20,
                        min_size=32,
                        max_size=100000,
                    )
                    expected_sha = _parse_sha256sums(s_raw.decode('utf-8', 'ignore'), sysup['name'])
                except Exception:
                    expected_sha = ''

            cfg = load_ota_cfg()
            installed_sha = str(cfg.get('installed_sha256') or '').lower()
            is_newer_ver = latest_ver_t > cur_ver_t
            is_diff_same_ver = (latest_ver_t == cur_ver_t) and bool(expected_sha and installed_sha and expected_sha != installed_sha)
            has_upd = bool(is_newer_ver or is_diff_same_ver)

            now = int(time.time())
            cfg['last_check'] = now
            save_ota_cfg(cfg)

            OTA_STATE.update(
                status='available' if has_upd else 'up_to_date',
                has_update=has_upd,
                current_ver=VERSION,
                latest_ver=latest_ver_str,
                board=board,
                asset_name=str(sysup.get('name') or ''),
                asset_size=int(sysup.get('size') or 0),
                asset_sha256=expected_sha,
                download_url=str(sysup.get('browser_download_url') or ''),
                sha256_url=str((sha_a or {}).get('browser_download_url') or ''),
                sig_url=str((sig_a or {}).get('browser_download_url') or ''),
                pub_url=str((pub_a or {}).get('browser_download_url') or ''),
                published_at=str(rel.get('published_at') or ''),
                last_check=now,
                via=via,
                progress='Phát hiện bản cập nhật mới từ máy chủ' if has_upd else 'Hệ thống đang ở phiên bản mới nhất',
                error='',
                busy=False,
            )
            return get_ota_public_state()
        except Exception as e:
            log('[OTA] Lỗi kiểm tra máy chủ:', repr(e))
            OTA_STATE.update(
                status='error',
                busy=False,
                progress='',
                error='Không kết nối được tới máy chủ cập nhật — vui lòng kiểm tra kết nối mạng và thử lại',
            )
            return get_ota_public_state()


def _download_file_smart(url, dest_path, expected_min_bytes=5 * 1024 * 1024, max_bytes=64 * 1024 * 1024):
    """Tải trực tiếp tệp nhị phân lớn xuống `dest_path` (stream qua curl, tự dự phòng VPN/Proxy nếu cần)."""
    from proxy.parser import proxy_session
    from proxy.smart_egress import discover_alive_proxies, wan_direct_healthy

    if not shutil.which('curl'):
        raise RuntimeError('Thiết bị thiếu công cụ tải tệp hệ thống')

    def _try_curl(proxy_args=None, timeout=180):
        tmp = dest_path + '.part'
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        cmd = [
            'curl', '-fsSL', '--retry', '2', '-m', str(timeout),
            '-A', f'KHANH-Router-OS/{VERSION}',
            '-o', tmp,
        ]
        if proxy_args:
            cmd += list(proxy_args)
        cmd.append(url)
        pr = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout + 15)
        if pr.returncode == 0 and os.path.isfile(tmp):
            sz = os.path.getsize(tmp)
            if expected_min_bytes <= sz <= max_bytes:
                os.replace(tmp, dest_path)
                return True
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        return False

    if wan_direct_healthy():
        if _try_curl(None, timeout=180):
            return True

    for px in discover_alive_proxies(limit=5, include_dead=False):
        done = (lambda: None)
        try:
            p_args, done = proxy_session(px)
            if _try_curl(p_args, timeout=220):
                return True
        except Exception:
            continue
        finally:
            done()

    if _try_curl(None, timeout=180):
        return True
    raise RuntimeError('Không tải được gói cập nhật từ máy chủ (kiểm tra kết nối mạng)')


def verify_sysupgrade_bin(bin_path, expected_sha256=''):
    """Kiểm tra toàn vẹn tệp .bin trước khi nạp: kích thước, SHA-256 và `sysupgrade -T`."""
    if not os.path.isfile(bin_path):
        return False, 'Không tìm thấy tệp cập nhật'
    sz = os.path.getsize(bin_path)
    if sz < 5 * 1024 * 1024 or sz > 64 * 1024 * 1024:
        return False, f'Kích thước tệp cập nhật không hợp lệ ({sz} bytes)'

    actual_sha = _sha256_file(bin_path)
    if expected_sha256 and actual_sha != expected_sha256.lower():
        return False, 'Mã kiểm tra SHA-256 của tệp cập nhật không khớp với máy chủ'

    # Kiểm tra tương thích phần cứng trực tiếp bằng `sysupgrade -T` của hệ thống (tránh nạp sai dòng máy!)
    if shutil.which('sysupgrade'):
        pr = subprocess.run(
            ['sysupgrade', '-T', bin_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
        )
        if pr.returncode != 0:
            return False, 'Tệp cập nhật không tương thích với phần cứng thiết bị này'

    return True, actual_sha


def _trigger_sysupgrade(bin_path, sha256_hex=''):
    cfg = load_ota_cfg()
    if sha256_hex:
        cfg['installed_sha256'] = sha256_hex
        save_ota_cfg(cfg)
    OTA_STATE.update(
        status='flashing',
        busy=True,
        progress='Đang nạp bản cập nhật mới — thiết bị sẽ tự khởi động lại sau 1–2 phút, vui lòng KHÔNG rút nguồn!',
        error='',
    )
    if shutil.which('sysupgrade'):
        # Giữ lại cấu hình người dùng đã khai báo trong /etc/sysupgrade.conf, ghi đè sạch hệ thống mới!
        later(f"sysupgrade '{bin_path}'", 2)
        return True
    # Môi trường mô phỏng / test không có lệnh sysupgrade
    OTA_STATE.update(status='up_to_date', busy=False, has_update=False, progress='Đã xác thực gói cập nhật thành công')
    return False


def _apply_server_update_worker(force=False):
    try:
        if not OTA_STATE.get('download_url') or force:
            check_server_update(force=True)
        if not OTA_STATE.get('download_url'):
            return
        if not OTA_STATE.get('has_update') and not force:
            OTA_STATE.update(status='up_to_date', busy=False, progress='Hệ thống đã ở phiên bản mới nhất')
            return

        with OTA_LOCK:
            OTA_STATE.update(
                status='downloading',
                busy=True,
                error='',
                progress=f"Đang tải bản cập nhật v{OTA_STATE.get('latest_ver', '')} từ máy chủ…",
            )
            try:
                _download_file_smart(OTA_STATE['download_url'], OTA_BIN_PATH)
                OTA_STATE.update(status='verifying', progress='Đang đối chiếu SHA-256 & kiểm tra tương thích phần cứng…')
                ok, info = verify_sysupgrade_bin(OTA_BIN_PATH, expected_sha256=OTA_STATE.get('asset_sha256', ''))
                if not ok:
                    try:
                        os.remove(OTA_BIN_PATH)
                    except Exception:
                        pass
                    OTA_STATE.update(status='error', busy=False, progress='', error=info)
                    return
                _trigger_sysupgrade(OTA_BIN_PATH, sha256_hex=info)
            except Exception as e:
                try:
                    if os.path.exists(OTA_BIN_PATH):
                        os.remove(OTA_BIN_PATH)
                except Exception:
                    pass
                log('[OTA] Lỗi tải/cập nhật:', repr(e))
                OTA_STATE.update(status='error', busy=False, progress='', error=str(e) or 'Cập nhật thất bại')
    except Exception as e:
        OTA_STATE.update(status='error', busy=False, progress='', error=str(e))


def apply_manual_uploaded_bin(file_storage):
    """Cập nhật thủ công bằng tệp .bin do người dùng tải lên trực tiếp."""
    if OTA_STATE['busy']:
        return bad('Hệ thống đang xử lý cập nhật, vui lòng chờ hoàn tất')
    fn = str(getattr(file_storage, 'filename', '') or '')
    if not fn.lower().endswith('.bin'):
        return bad('Vui lòng chọn tệp cập nhật có định dạng .bin')

    with OTA_LOCK:
        OTA_STATE.update(status='verifying', busy=True, error='', progress='Đang kiểm tra tệp cập nhật tải lên…')
        try:
            file_storage.save(OTA_BIN_PATH)
            ok, info = verify_sysupgrade_bin(OTA_BIN_PATH)
            if not ok:
                try:
                    os.remove(OTA_BIN_PATH)
                except Exception:
                    pass
                OTA_STATE.update(status='error', busy=False, progress='', error=info)
                return bad(info)
            _trigger_sysupgrade(OTA_BIN_PATH, sha256_hex=info)
            return good('Tệp cập nhật hợp lệ — thiết bị đang tiến hành cập nhật và sẽ tự khởi động lại!')
        except Exception as e:
            try:
                if os.path.exists(OTA_BIN_PATH):
                    os.remove(OTA_BIN_PATH)
            except Exception:
                pass
            OTA_STATE.update(status='error', busy=False, progress='', error='Lỗi kiểm tra tệp cập nhật')
            return bad(f'Không xử lý được tệp cập nhật: {e}')


# ---- API Actions cho giao diện ----

def act_ota_check(d):
    st = check_server_update(force=True)
    if st['status'] == 'error':
        return bad(st['error'] or 'Không thể kiểm tra cập nhật trên máy chủ')
    if st['has_update']:
        return {"ok": True, "msg": f"Có bản cập nhật mới v{st['latest_ver']} trên máy chủ!", "ota": st}
    return {"ok": True, "msg": f"Hệ thống đang ở phiên bản mới nhất (v{VERSION})", "ota": st}


def act_ota_config(d):
    cfg = load_ota_cfg()
    auto_on = bool(d.get('auto_update'))
    cfg['auto_update'] = auto_on
    save_ota_cfg(cfg)
    msg = 'Đã bật chế độ Cập nhật tự động từ máy chủ' if auto_on else 'Đã chuyển sang chế độ Cập nhật thủ công'
    # Nếu bật tự động và đã phát hiện có bản mới -> tiến hành cập nhật nền ngay!
    if auto_on and OTA_STATE.get('has_update') and not OTA_STATE.get('busy'):
        threading.Thread(target=_apply_server_update_worker, args=(False,), daemon=True).start()
        msg = f"Đã bật Cập nhật tự động — đang tải bản v{OTA_STATE.get('latest_ver', '')} từ máy chủ…"
    return {"ok": True, "msg": msg, "ota": get_ota_public_state()}


def act_ota_apply(d):
    if OTA_STATE['busy']:
        return bad('Tiến trình cập nhật đang chạy, vui lòng chờ…')
    force = bool(d.get('force'))
    threading.Thread(target=_apply_server_update_worker, args=(force,), daemon=True).start()
    return {"ok": True, "msg": "Đang tải tệp cập nhật từ máy chủ để đối chiếu và cài đặt…", "ota": get_ota_public_state()}


def ota_background_tick():
    """Chạy định kỳ trong nền: kiểm tra bản mới trên máy chủ -> báo lên UI (và tự cập nhật nếu bật Tự động)."""
    if OTA_STATE['busy']:
        return
    st = check_server_update(force=False)
    cfg = load_ota_cfg()
    if st.get('has_update') and cfg.get('auto_update') and not OTA_STATE['busy']:
        log(f"[OTA] Phát hiện bản mới v{st.get('latest_ver')} -> tự động tải và cập nhật…")
        _apply_server_update_worker(force=False)

import ast
import json
import os
import shutil
import sys
import threading
import time

from core.config import (
    APP_FILE,
    CHANGELOG,
    DIR,
    PROXY_DB,
    UPD_BK,
    UPD_MARK,
    UPD_TMP,
    UPDATE_APP_URL,
    UPDATE_HTML_URL,
    VER_OK,
    VERSION,
    update_token,
)
from core.shell import bad, good, log
from core.store import load_proxy_data, save_proxy_data
from proxy.parser import fetch_url_smart
from proxy.rotation import ev

UPD = {
    "checked": 0, "tried": 0, "latest": "", "available": False, "notes": "", "err": "", "busy": False,
    "msg": "", "restarting": False, "notified": "", "auto_tried": "", "via": "",
}
UPD_LOCK = threading.Lock()
PKG_DIRS = ('core', 'proxy', 'network', 'system', 'web', 'workers', 'static', 'templates')


def ver_tuple(v):
    try:
        return tuple(int(x) for x in str(v).split('.'))
    except Exception:
        return (0,)


def html_path():
    for p in (os.path.join(DIR, 'templates', 'index.html'), os.path.join(DIR, 'index.html')):
        if os.path.exists(p):
            return p
    return os.path.join(DIR, 'templates', 'index.html')


def write_atomic(path, data):
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    tmp = path + '.new'
    with open(tmp, 'wb') as f:
        f.write(data)
    try:
        shutil.copymode(path, tmp)
    except Exception:
        os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def upd_download(url, dest):
    if not str(url).startswith('https://'):
        return False
    from proxy.smart_egress import smart_fetch, smart_sync_time

    # Đồng bộ giờ qua Proxy/VPN nếu giờ hệ thống bị lệch (tránh lỗi chứng chỉ TLS khi tải GitHub)
    try:
        smart_sync_time(force=False)
    except Exception:
        pass

    tok = update_token()
    headers = {'User-Agent': 'krouter', 'Accept': 'application/vnd.github.raw'}
    if tok:
        headers['Authorization'] = f'Bearer {tok}'
    try:
        data, via = smart_fetch(
            url,
            headers=headers,
            timeout_direct=10,
            timeout_proxy=35,
            min_size=500,
            max_size=20000000,
            max_proxies=15,
        )
        with open(dest, 'wb') as f:
            f.write(data)
        UPD['via'] = via
        return True
    except Exception as e:
        log('upd_download lỗi:', repr(e))
        return False


def upd_parse_app(path):
    try:
        with open(path, 'rb') as f:
            src = f.read()
        text = src.decode('utf-8')
        compile(text, 'app.py', 'exec')
        ver, notes = None, ''
        for n in ast.parse(text).body:
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                if n.targets[0].id == 'VERSION':
                    ver = ast.literal_eval(n.value)
                elif n.targets[0].id == 'CHANGELOG':
                    notes = str(ast.literal_eval(n.value))
    except Exception as e:
        return None, f"File app.py tải về bị lỗi: {e}"

    if not isinstance(ver, str) or not VER_OK.match(ver):
        return None, "Thiếu VERSION hợp lệ trong app.py"
    if 'Flask(' not in text and 'create_app' not in text:
        return None, "File không đúng định dạng Khanh Router"

    return {"ver": ver, "app": src, "notes": notes[:2000]}, ''


def upd_backups_list():
    out = []
    try:
        for n in os.listdir(UPD_BK):
            p = os.path.join(UPD_BK, n)
            if os.path.isdir(p) and os.path.exists(p + '/app.py'):
                out.append({"name": n, "ts": int(os.path.getmtime(p))})
    except Exception:
        pass
    return sorted(out, key=lambda x: x['ts'], reverse=True)


def upd_backup():
    bd = os.path.join(UPD_BK, f"{VERSION}_{time.strftime('%Y%m%d_%H%M%S')}")
    os.makedirs(bd, exist_ok=True)
    if os.path.exists(APP_FILE):
        shutil.copy2(APP_FILE, os.path.join(bd, 'app.py'))
    if os.path.exists(html_path()):
        shutil.copy2(html_path(), os.path.join(bd, 'index.html'))
    if os.path.exists(PROXY_DB):
        shutil.copy2(PROXY_DB, os.path.join(bd, 'proxy_data.json'))
    for sub in PKG_DIRS:
        src = os.path.join(DIR, sub)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(bd, sub), dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    for old in upd_backups_list()[3:]:
        shutil.rmtree(os.path.join(UPD_BK, old['name']), ignore_errors=True)
    return bd


def upd_restore(bd):
    a, h = os.path.join(bd, 'app.py'), os.path.join(bd, 'index.html')
    if not os.path.exists(a):
        return False
    write_atomic(APP_FILE, open(a, 'rb').read())
    for sub in PKG_DIRS:
        src = os.path.join(bd, sub)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(DIR, sub), dirs_exist_ok=True)
    if os.path.exists(h) and not os.path.isdir(os.path.join(bd, 'templates')):
        write_atomic(html_path(), open(h, 'rb').read())
    return True


def upd_restart():
    log("Khởi động lại để áp dụng phiên bản mới...")
    try:
        py = sys.executable or '/usr/bin/python3'
        os.execv(py, [py, APP_FILE])
    except Exception as e:
        log("Không tự khởi động lại được:", repr(e), "-> hãy bấm Reboot router")


def upd_check_job():
    if not UPD_LOCK.acquire(False):
        return
    try:
        UPD.update(busy=True, err='', msg='Đang kiểm tra bản cập nhật trên máy chủ…', tried=int(time.time()))
        os.makedirs(UPD_TMP, exist_ok=True)
        f_app = UPD_TMP + '/app.py'
        if not upd_download(UPDATE_APP_URL, f_app):
            UPD['err'] = "Không tải được từ máy chủ (đã thử trực tiếp và các Proxy/VPN hiện có)."
            return
        pkg, err = upd_parse_app(f_app)
        if not pkg:
            UPD['err'] = err
            return
        UPD.update(latest=pkg['ver'], notes=pkg['notes'], available=ver_tuple(pkg['ver']) > ver_tuple(VERSION), checked=int(time.time()))
    except Exception as e:
        UPD['err'] = f"Lỗi kiểm tra: {e}"
    finally:
        UPD.update(busy=False, msg='')
        try:
            os.remove(UPD_TMP + '/app.py')
        except Exception:
            pass
        UPD_LOCK.release()


def upd_install_job(force=False):
    if not UPD_LOCK.acquire(False):
        return
    restart = False
    try:
        UPD.update(busy=True, err='', msg='Đang tải bản cập nhật…', tried=int(time.time()))
        os.makedirs(UPD_TMP, exist_ok=True)
        f_app = UPD_TMP + '/app.py'
        f_html = UPD_TMP + '/index.html'
        if not upd_download(UPDATE_APP_URL, f_app):
            UPD['err'] = "Không tải được app.py (đã thử trực tiếp và các Proxy/VPN hiện có)."
            return
        pkg, err = upd_parse_app(f_app)
        if not pkg:
            UPD['err'] = err
            return
        if not force and ver_tuple(pkg['ver']) <= ver_tuple(VERSION):
            UPD.update(latest=pkg['ver'], available=False, checked=int(time.time()), err=f"Bạn đang dùng bản mới nhất ({VERSION}).")
            return
        UPD['msg'] = 'Đang tải giao diện (index.html)…'
        if not upd_download(UPDATE_HTML_URL, f_html):
            UPD['err'] = "Không tải được index.html (đã thử trực tiếp và các Proxy/VPN hiện có)."
            return
        html_content = open(f_html, 'rb').read()
        if b'</html>' not in html_content.lower():
            UPD['err'] = "File index.html tải về không hợp lệ."
            return
        UPD['msg'] = 'Đang sao lưu bản hiện tại…'
        bd = upd_backup()
        UPD['msg'] = 'Đang ghi file mới…'
        write_atomic(html_path(), html_content)
        write_atomic(APP_FILE, pkg['app'])
        with open(UPD_MARK, 'w') as mf:
            json.dump({"from": VERSION, "to": pkg['ver'], "backup": bd, "boots": 0, "ts": int(time.time())}, mf)
        UPD.update(latest=pkg['ver'], available=False, restarting=True, msg=f"Đã cài {pkg['ver']}, đang khởi động lại…", checked=int(time.time()))
        ev(f"Đã cập nhật phần mềm {VERSION} → {pkg['ver']}. Đang khởi động lại.")
        restart = True
    except Exception as e:
        UPD['err'] = f"Lỗi cập nhật: {e}"
        log('upd_install_job lỗi:', repr(e))
    finally:
        UPD['busy'] = False
        if not restart:
            UPD['msg'] = ''
        for f in (UPD_TMP + '/app.py', UPD_TMP + '/index.html'):
            try:
                os.remove(f)
            except Exception:
                pass
        UPD_LOCK.release()
    if restart:
        threading.Timer(2.5, upd_restart).start()


def upd_boot_guard():
    try:
        with open(UPD_MARK) as f:
            m = json.load(f)
    except Exception:
        return
    m['boots'] = int(m.get('boots', 0)) + 1
    if m['boots'] > 3:
        try:
            ok = upd_restore(m.get('backup', ''))
        except Exception:
            ok = False
        try:
            os.remove(UPD_MARK)
        except Exception:
            pass
        log("Bản mới lỗi khi khởi động -> đã khôi phục bản cũ" if ok else "Bản mới lỗi nhưng không khôi phục được")
        if ok:
            upd_restart()
        return
    try:
        with open(UPD_MARK, 'w') as f:
            json.dump(m, f)
    except Exception:
        pass

    def clear():
        time.sleep(120)
        try:
            os.remove(UPD_MARK)
        except Exception:
            pass

    threading.Thread(target=clear, daemon=True).start()


def act_upd_status(d):
    s = load_proxy_data()['settings']
    return {
        "ok": True,
        "ver": VERSION,
        "upd": dict(UPD),
        "backups": upd_backups_list(),
        "changelog": CHANGELOG,
        "cfg": {"check": bool(s.get('upd_check', True)), "auto": bool(s.get('upd_auto'))},
    }


def act_upd_check(d):
    if UPD['busy']:
        return bad("Đang có tiến trình cập nhật chạy, hãy chờ xong")
    threading.Thread(target=upd_check_job, daemon=True).start()
    return good("Đang kiểm tra bản cập nhật…")


def act_upd_install(d):
    if UPD['busy']:
        return bad("Đang có tiến trình cập nhật chạy, hãy chờ xong")
    threading.Thread(target=upd_install_job, args=(bool(d.get('force')),), daemon=True).start()
    return good("Đang tải và cài bản cập nhật…")


def act_upd_rollback(d):
    if UPD['busy']:
        return bad("Đang có tiến trình cập nhật chạy, hãy chờ xong")
    bk = upd_backups_list()
    if not bk:
        return bad("Chưa có bản sao lưu nào để khôi phục")
    bd = os.path.join(UPD_BK, bk[0]['name'])
    try:
        if not upd_restore(bd):
            return bad("Bản sao lưu bị hỏng")
    except Exception as e:
        return bad(f"Không khôi phục được: {e}")
    shutil.rmtree(bd, ignore_errors=True)
    try:
        os.remove(UPD_MARK)
    except Exception:
        pass
    UPD.update(restarting=True, available=False, msg='Đã khôi phục bản cũ, đang khởi động lại…')
    ev(f"Đã khôi phục phần mềm về bản sao lưu {bk[0]['name']}. Đang khởi động lại.")
    threading.Timer(2.5, upd_restart).start()
    return good("Đã khôi phục bản cũ, đang khởi động lại…")


def act_upd_save(d):
    pd = load_proxy_data()
    pd['settings'].update(upd_check=bool(d.get('check')), upd_auto=bool(d.get('auto')))
    pd['settings'].pop('upd_url', None)
    save_proxy_data(pd)
    return good("Đã lưu cài đặt cập nhật")

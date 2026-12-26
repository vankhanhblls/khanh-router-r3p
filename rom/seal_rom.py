#!/usr/bin/env python3
"""Đóng gói mã hóa & ký số RSA-2048 cho KHANH OS ROM khi build.

Chức năng:
1. Mã hóa toàn bộ mã nguồn Python + giao diện Web (templates/static) vào gói nhị phân
   `root/router_ui/khanh_os.pkg` (HMAC-SHA256-CTR + Encrypt-then-MAC), xóa sạch mã nguồn
   plaintext khỏi ROM.
2. Ràng buộc khóa giải mã `K_enc` trực tiếp với mã băm SHA-256 của các tệp hệ thống ROM
   (`/etc/init.d/khanh-router`, `/etc/rc.local`, `/etc/sysctl.d/...`, `/etc/banner`, `/etc/TZ`).
3. Tạo tệp `root/router_ui/rom.manifest` chứa SHA-256 của toàn bộ tệp ROM (kể cả bộ nạp
   `app.py`, gói mã hóa `khanh_os.pkg`, và `/rom/etc/uci-defaults/99-khanh-router-os`),
   sau đó ký số bằng khóa riêng RSA-2048 (`root/router_ui/rom.sig`).
4. Khóa riêng RSA-2048 KHÔNG BAO GIỜ được đưa vào rootfs ROM. Nếu ROM bị bung ra chỉnh sửa
   dù chỉ 1 byte ở bất kỳ tệp nào, cả bộ nạp `app.py` lẫn `core/integrity.py` (nằm trong gói
   đã mã hóa) sẽ từ chối khởi chạy (exit 77).
5. Hỗ trợ ký số trực tiếp các tệp ảnh ROM `.bin` đầu ra (`--sign-bin`).
"""

import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.integrity import (  # noqa: E402
    SHA256_DER_PREFIX,
    compute_sys_digest,
    decrypt_payload,
    encrypt_payload,
    sha256_file,
    verify_rsa_sha256,
)

SYS_KEY_FILES = (
    'etc/init.d/khanh-router',
    'etc/rc.local',
    'etc/sysctl.d/99-khanh-lowlatency.conf',
    'etc/banner',
    'etc/TZ',
)

ROM_ONLY_FILES = (
    'etc/uci-defaults/99-khanh-router-os',
)

CODE_DIRS = ('core', 'proxy', 'network', 'web', 'workers')
ASSET_DIRS = ('templates', 'static')


def _find_openssl():
    w = shutil.which('openssl')
    if w:
        return w
    for p in (
        r'C:\Program Files\Git\usr\bin\openssl.exe',
        r'C:\Program Files\Git\mingw64\bin\openssl.exe',
        '/usr/bin/openssl',
        '/usr/local/bin/openssl',
    ):
        if os.path.isfile(p):
            return p
    return ''


def _miller_rabin(n, rounds=32):
    if n < 2 or n % 2 == 0:
        return n == 2
    r, d = 0, n - 1
    while d % 2 == 0:
        r += 1
        d //= 2
    for _ in range(rounds):
        a = secrets.randbelow(n - 3) + 2
        x = pow(a, d, n)
        if x == 1 or x == n - 1:
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def _gen_prime(bits):
    while True:
        c = secrets.randbits(bits) | (1 << (bits - 1)) | 1
        if _miller_rabin(c):
            return c


def _ensure_keypair(key_dir):
    """Đảm bảo có cặp khóa RSA-2048 trong `key_dir` (dùng openssl nếu có, fallback pure-Python)."""
    os.makedirs(key_dir, exist_ok=True)
    priv_pem = os.path.join(key_dir, 'rom-signing-private.pem')
    pub_pem = os.path.join(key_dir, 'rom-signing-public.pem')
    meta_json = os.path.join(key_dir, 'rom-signing-meta.json')

    env_pem = os.environ.get('ROM_SIGNING_PRIVATE_KEY', '').strip()
    if env_pem and 'PRIVATE KEY' in env_pem and not os.path.isfile(priv_pem):
        with open(priv_pem, 'w', encoding='utf-8') as f:
            f.write(env_pem + '\n')
        try:
            os.chmod(priv_pem, 0o600)
        except Exception:
            pass

    ossl = _find_openssl()
    if ossl:
        if not os.path.isfile(priv_pem):
            subprocess.check_call(
                [ossl, 'genrsa', '-out', priv_pem, '2048'],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                os.chmod(priv_pem, 0o600)
            except Exception:
                pass
        if not os.path.isfile(pub_pem):
            subprocess.check_call(
                [ossl, 'rsa', '-in', priv_pem, '-pubout', '-out', pub_pem],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        mod_out = subprocess.check_output([ossl, 'rsa', '-in', priv_pem, '-modulus', '-noout'], text=True).strip()
        m = re.search(r'Modulus=([0-9A-Fa-f]+)', mod_out)
        if not m:
            raise RuntimeError('Không đọc được modulus RSA từ openssl')
        n_hex = m.group(1).lower()
        if len(n_hex) % 2:
            n_hex = '0' + n_hex
        e_int = 65537
        txt_out = subprocess.check_output([ossl, 'rsa', '-in', priv_pem, '-text', '-noout'], text=True)
        me = re.search(r'publicExponent:\s*(\d+)', txt_out)
        if me:
            e_int = int(me.group(1))
        return {"backend": "openssl", "openssl": ossl, "priv_pem": priv_pem, "pub_pem": pub_pem, "n_hex": n_hex, "e": e_int}

    # Pure-Python fallback (khi môi trường dev không cài openssl CLI)
    if os.path.isfile(meta_json):
        info = json.loads(open(meta_json, 'r', encoding='utf-8').read())
        return {"backend": "python", "n_hex": info['n_hex'], "e": int(info['e']), "d_hex": info['d_hex'], "pub_pem": pub_pem}

    e_int = 65537
    while True:
        p = _gen_prime(1024)
        q = _gen_prime(1024)
        if p == q:
            continue
        phi = (p - 1) * (q - 1)
        if phi % e_int != 0:
            break
    n_int = p * q
    d_int = pow(e_int, -1, phi)
    n_hex = format(n_int, 'x')
    if len(n_hex) % 2:
        n_hex = '0' + n_hex
    d_hex = format(d_int, 'x')
    with open(meta_json, 'w', encoding='utf-8') as f:
        json.dump({"n_hex": n_hex, "e": e_int, "d_hex": d_hex}, f)
    with open(pub_pem, 'w', encoding='utf-8') as f:
        f.write(f"# KHANH OS RSA-2048 PUBLIC KEY\nMODULUS={n_hex}\nEXPONENT={e_int}\n")
    return {"backend": "python", "n_hex": n_hex, "e": e_int, "d_hex": d_hex, "pub_pem": pub_pem}


def _rsa_sign_sha256(key_info, message_bytes):
    if key_info['backend'] == 'openssl':
        proc = subprocess.run(
            [key_info['openssl'], 'dgst', '-sha256', '-sign', key_info['priv_pem']],
            input=message_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
        )
        sig = proc.stdout
    else:
        n_int = int(key_info['n_hex'], 16)
        d_int = int(key_info['d_hex'], 16)
        k = (n_int.bit_length() + 7) // 8
        t = SHA256_DER_PREFIX + hashlib.sha256(message_bytes).digest()
        em = b'\x00\x01' + (b'\xff' * (k - len(t) - 3)) + b'\x00' + t
        sig = pow(int.from_bytes(em, 'big'), d_int, n_int).to_bytes(k, 'big')

    if not verify_rsa_sha256(int(key_info['n_hex'], 16), int(key_info['e']), message_bytes, sig):
        raise RuntimeError('Tự kiểm tra chữ ký RSA-2048 thất bại!')
    return sig


def _build_sealed_loader(pub_n_hex, pub_e, master_secret, sys_key_files):
    """Sinh mã bộ nạp /root/router_ui/app.py tự kiểm tra chữ ký số RSA-2048,
    kiểm tra SHA-256 toàn bộ ROM (cả '/' lẫn '/rom'), và giải mã gói hệ thống trong RAM.
    """
    mask = os.urandom(32)
    masked = bytes(a ^ b for a, b in zip(master_secret, mask))
    return f'''#!/usr/bin/env python3
"""KHANH OS Sealed Bootstrap Loader — RSA-2048 Digital Signature & Anti-Tamper Guard."""
import base64
import builtins
import hashlib
import hmac
import importlib.abc
import importlib.machinery
import json
import os
import sys
import zlib

_PUB_N_HEX = {pub_n_hex!r}
_PUB_E = {int(pub_e)}
_K_MASK = bytes.fromhex({mask.hex()!r})
_K_BODY = bytes.fromhex({masked.hex()!r})
_SYS_KEY_FILES = {tuple(sys_key_files)!r}
_MAGIC = b'KHOS1'
_DER = bytes.fromhex('3031300d060960864801650304020105000420')


def _halt(reason):
    msg = f"[KHANH-SECURITY] PHAT HIEN ROM DA BI CHINH SUA HOAC CHU KY SO KHONG HOP LE: {{reason}}"
    try:
        with open('/tmp/.khanh_tamper_halt', 'w', encoding='utf-8') as f:
            f.write(msg + '\\n')
    except Exception:
        pass
    sys.stderr.write(msg + '\\n')
    sys.stderr.flush()
    os._exit(77)


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            c = f.read(65536)
            if not c:
                break
            h.update(c)
    return h.hexdigest()


def _verify_rsa(msg, sig):
    n = int(_PUB_N_HEX, 16)
    k = (n.bit_length() + 7) // 8
    if len(sig) != k:
        return False
    s = int.from_bytes(sig, 'big')
    if s <= 0 or s >= n:
        return False
    em = pow(s, _PUB_E, n).to_bytes(k, 'big')
    t = _DER + hashlib.sha256(msg).digest()
    ps = k - len(t) - 3
    if ps < 8:
        return False
    return hmac.compare_digest(em, b'\\x00\\x01' + (b'\\xff' * ps) + b'\\x00' + t)


def _decrypt(key_32, blob):
    if len(blob) < 53 or blob[:5] != _MAGIC:
        _halt('Goi ma hoa sai dinh dang')
    iv, tag, ct = blob[5:21], blob[21:53], blob[53:]
    k_enc = hmac.new(key_32, b'khanh-enc-v1:' + iv, hashlib.sha256).digest()
    k_mac = hmac.new(key_32, b'khanh-mac-v1:' + iv, hashlib.sha256).digest()
    exp = hmac.new(k_mac, _MAGIC + iv + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, exp):
        _halt('Xac thuc MAC goi ma hoa that bai (ROM da bi sua doi)')
    out = bytearray(len(ct))
    mv = memoryview(ct)
    pos = 0
    for ctr in range((len(ct) + 31) // 32):
        ks = hmac.new(k_enc, iv + ctr.to_bytes(4, 'big'), hashlib.sha256).digest()
        end = min(pos + 32, len(ct))
        for i in range(end - pos):
            out[pos + i] = mv[pos + i] ^ ks[i]
        pos = end
    return zlib.decompress(bytes(out))


def _detect_root(app_dir):
    norm = os.path.abspath(app_dir)
    sfx = os.path.join('root', 'router_ui')
    if norm.endswith(sfx):
        base = norm[:-len(sfx)]
        return base if base else '/'
    return '/'


class _KhanhSealedLoader(importlib.abc.Loader):
    def __init__(self, rel_path, src_bytes, app_dir, is_pkg):
        self._rel = rel_path
        self._src = src_bytes
        self._app_dir = app_dir
        self._is_pkg = is_pkg

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        full = os.path.join(self._app_dir, self._rel)
        module.__file__ = full
        if self._is_pkg:
            module.__path__ = [os.path.dirname(full)]
            module.__package__ = module.__name__
        code = compile(self._src, full, 'exec')
        exec(code, module.__dict__)


class _KhanhSealedFinder(importlib.abc.MetaPathFinder):
    def __init__(self, modules_map, app_dir):
        self._mods = modules_map
        self._app_dir = app_dir

    def find_spec(self, fullname, path=None, target=None):
        parts = fullname.split('.')
        pkg_rel = '/'.join(parts) + '/__init__.py'
        if pkg_rel in self._mods:
            ldr = _KhanhSealedLoader(pkg_rel, self._mods[pkg_rel], self._app_dir, True)
            spec = importlib.machinery.ModuleSpec(fullname, ldr, is_package=True)
            spec.submodule_search_locations = [os.path.join(self._app_dir, *parts)]
            return spec
        mod_rel = '/'.join(parts) + '.py'
        if mod_rel in self._mods:
            ldr = _KhanhSealedLoader(mod_rel, self._mods[mod_rel], self._app_dir, False)
            return importlib.machinery.ModuleSpec(fullname, ldr, is_package=False)
        return None


def _boot_sealed():
    app_dir = os.path.dirname(os.path.abspath(__file__))
    root_prefix = _detect_root(app_dir)
    manifest_p = os.path.join(app_dir, 'rom.manifest')
    sig_p = os.path.join(app_dir, 'rom.sig')
    pkg_p = os.path.join(app_dir, 'khanh_os.pkg')

    for req in (manifest_p, sig_p, pkg_p):
        if not os.path.isfile(req):
            _halt(f'Thieu tep bao mat {{os.path.basename(req)}}')

    m_bytes = open(manifest_p, 'rb').read()
    s_bytes = open(sig_p, 'rb').read()
    if not _verify_rsa(m_bytes, s_bytes):
        _halt('Chu ky so RSA-2048 khong hop le')

    manifest = json.loads(m_bytes.decode('utf-8'))
    rom_layer = os.path.join(root_prefix, 'rom')
    has_rom = os.path.isdir(rom_layer) and os.path.isdir(os.path.join(rom_layer, 'etc'))

    for rel, exp_h in (manifest.get('files') or {{}}).items():
        fp = os.path.join(root_prefix, rel)
        if not os.path.isfile(fp) or not hmac.compare_digest(_sha256_file(fp), exp_h):
            _halt(f'Tep he thong da bi sua doi: {{rel}}')
        if has_rom:
            rfp = os.path.join(rom_layer, rel)
            if os.path.isfile(rfp) and not hmac.compare_digest(_sha256_file(rfp), exp_h):
                _halt(f'Phan vung /rom da bi sua doi: {{rel}}')

    for rel, exp_h in (manifest.get('rom_only_files') or {{}}).items():
        if has_rom:
            rfp = os.path.join(rom_layer, rel)
            if not os.path.isfile(rfp) or not hmac.compare_digest(_sha256_file(rfp), exp_h):
                _halt(f'Tep goc /rom da bi sua doi: {{rel}}')
        else:
            fp = os.path.join(root_prefix, rel)
            if os.path.isfile(fp) and not hmac.compare_digest(_sha256_file(fp), exp_h):
                _halt(f'Tep cau hinh ROM da bi sua doi: {{rel}}')

    sys_items = []
    for rel in sorted(_SYS_KEY_FILES):
        fp = os.path.join(root_prefix, rel)
        if not os.path.isfile(fp):
            _halt(f'Thieu tep rang buoc khoa: {{rel}}')
        sys_items.append([rel, _sha256_file(fp)])
    sys_digest = hashlib.sha256(json.dumps(sys_items, separators=(',', ':')).encode('utf-8')).digest()
    master = bytes(a ^ b for a, b in zip(_K_MASK, _K_BODY))
    k_enc = hashlib.sha256(master + sys_digest + bytes.fromhex(_PUB_N_HEX)).digest()

    bundle_raw = _decrypt(k_enc, open(pkg_p, 'rb').read())
    bundle = json.loads(bundle_raw.decode('utf-8'))
    meta = bundle.get('meta') or {{}}
    if meta.get('pub_n_hex') != _PUB_N_HEX or meta.get('build_id') != manifest.get('build_id'):
        _halt('Thong tin xac thuc goi ma hoa khong khop manifest')

    modules = {{k: base64.b64decode(v) for k, v in (bundle.get('modules') or {{}}).items()}}
    assets = {{k: base64.b64decode(v) for k, v in (bundle.get('assets') or {{}}).items()}}

    builtins.__KHANH_SEALED__ = {{
        'assets': assets,
        'pub_n_hex': _PUB_N_HEX,
        'pub_e': _PUB_E,
        'root_prefix': root_prefix,
        'build_id': meta.get('build_id', ''),
    }}
    if app_dir not in sys.path:
        sys.path.insert(0, app_dir)
    sys.meta_path.insert(0, _KhanhSealedFinder(modules, app_dir))

    # Kiem tra doc lap lan 2 tu ben trong ma da giai ma
    from core.integrity import verify_runtime_integrity
    verify_runtime_integrity(app_dir=app_dir, strict=True)
    return modules.get('app_main.py', b''), app_dir


_MAIN_SRC, _APP_DIR = _boot_sealed()
_MAIN_FILE = os.path.join(_APP_DIR, 'app.py')
exec(compile(_MAIN_SRC, _MAIN_FILE, 'exec'), globals())
'''


def seal_rootfs(rootfs_dir, board, version, key_dir):
    rootfs_dir = os.path.abspath(rootfs_dir)
    app_dir = os.path.join(rootfs_dir, 'root', 'router_ui')
    if not os.path.isdir(app_dir):
        raise RuntimeError(f'Không tìm thấy thư mục ứng dụng: {app_dir}')

    key_info = _ensure_keypair(key_dir)
    pub_n_hex = key_info['n_hex']
    pub_e = int(key_info['e'])
    pub_n_bytes = bytes.fromhex(pub_n_hex)
    build_id = f"{board}-v{version}-{int(time.time())}-{secrets.token_hex(4)}"

    # 1. Thu thập & mã băm các tệp hệ thống bất biến
    sys_digest = compute_sys_digest(rootfs_dir, SYS_KEY_FILES)

    # 2. Thu thập toàn bộ mã nguồn Python + tệp tĩnh vào gói mã hóa
    modules = {}
    app_src_path = os.path.join(app_dir, 'app.py')
    if not os.path.isfile(app_src_path):
        raise RuntimeError(f'Thiếu {app_src_path}')
    with open(app_src_path, 'rb') as f:
        modules['app_main.py'] = base64.b64encode(f.read()).decode('ascii')

    for d in CODE_DIRS:
        base = os.path.join(app_dir, d)
        if not os.path.isdir(base):
            continue
        for root, _, files in os.walk(base):
            for fn in sorted(files):
                if not fn.endswith('.py'):
                    continue
                fp = os.path.join(root, fn)
                rel = os.path.relpath(fp, app_dir).replace('\\', '/')
                with open(fp, 'rb') as f:
                    raw = f.read()
                # Cấy khóa công khai RSA-2048 trực tiếp vào core/integrity.py bên trong gói mã hóa!
                if rel == 'core/integrity.py':
                    txt = raw.decode('utf-8')
                    txt = re.sub(
                        r'^SEALED_PUB_N_HEX\s*=\s*".*"$',
                        f'SEALED_PUB_N_HEX = "{pub_n_hex}"',
                        txt,
                        count=1,
                        flags=re.M,
                    )
                    txt = re.sub(
                        r'^SEALED_PUB_E\s*=\s*\d+$',
                        f'SEALED_PUB_E = {pub_e}',
                        txt,
                        count=1,
                        flags=re.M,
                    )
                    raw = txt.encode('utf-8')
                modules[rel] = base64.b64encode(raw).decode('ascii')

    assets = {}
    for d in ASSET_DIRS:
        base = os.path.join(app_dir, d)
        if not os.path.isdir(base):
            continue
        for root, _, files in os.walk(base):
            for fn in sorted(files):
                fp = os.path.join(root, fn)
                rel = os.path.relpath(fp, app_dir).replace('\\', '/')
                with open(fp, 'rb') as f:
                    assets[rel] = base64.b64encode(f.read()).decode('ascii')

    bundle = {
        "meta": {
            "version": version,
            "board": board,
            "build_id": build_id,
            "pub_n_hex": pub_n_hex,
            "pub_e": pub_e,
        },
        "modules": modules,
        "assets": assets,
    }
    bundle_bytes = json.dumps(bundle, separators=(',', ':')).encode('utf-8')

    # 3. Mã hóa gói hệ thống bằng khóa dẫn xuất ràng buộc tệp hệ thống + public key
    master_secret = os.urandom(32)
    k_enc = hashlib.sha256(master_secret + sys_digest + pub_n_bytes).digest()
    pkg_blob = encrypt_payload(k_enc, bundle_bytes)
    pkg_path = os.path.join(app_dir, 'khanh_os.pkg')
    with open(pkg_path, 'wb') as f:
        f.write(pkg_blob)
    try:
        os.chmod(pkg_path, 0o600)
    except Exception:
        pass

    # Tự kiểm tra giải mã lại gói ngay lập tức
    if decrypt_payload(k_enc, pkg_blob) != bundle_bytes:
        raise RuntimeError('Kiểm tra giải mã khanh_os.pkg thất bại!')

    # 4. Xóa sạch mã nguồn plaintext & tệp tĩnh rời khỏi rootfs ROM
    for d in CODE_DIRS + ASSET_DIRS:
        p = os.path.join(app_dir, d)
        if os.path.isdir(p):
            shutil.rmtree(p)

    # 5. Ghi bộ nạp bảo mật app.py
    loader_src = _build_sealed_loader(pub_n_hex, pub_e, master_secret, SYS_KEY_FILES)
    with open(app_src_path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(loader_src)
    try:
        os.chmod(app_src_path, 0o700)
    except Exception:
        pass

    # 6. Tạo rom.manifest chứa SHA-256 của app.py, khanh_os.pkg và toàn bộ tệp hệ thống
    files_map = {
        'root/router_ui/app.py': sha256_file(app_src_path),
        'root/router_ui/khanh_os.pkg': sha256_file(pkg_path),
    }
    for rel in SYS_KEY_FILES:
        files_map[rel] = sha256_file(os.path.join(rootfs_dir, rel))

    rom_only_map = {}
    for rel in ROM_ONLY_FILES:
        fp = os.path.join(rootfs_dir, rel)
        if os.path.isfile(fp):
            rom_only_map[rel] = sha256_file(fp)

    manifest = {
        "schema": 1,
        "version": version,
        "board": board,
        "build_id": build_id,
        "built_at": int(time.time()),
        "sig_alg": "RSA-2048-SHA256",
        "enc_alg": "HMAC-SHA256-CTR",
        "files": files_map,
        "rom_only_files": rom_only_map,
    }
    manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode('utf-8')
    manifest_path = os.path.join(app_dir, 'rom.manifest')
    with open(manifest_path, 'wb') as f:
        f.write(manifest_bytes)

    # 7. Ký số RSA-2048 SHA-256 lên rom.manifest -> rom.sig
    sig_bytes = _rsa_sign_sha256(key_info, manifest_bytes)
    sig_path = os.path.join(app_dir, 'rom.sig')
    with open(sig_path, 'wb') as f:
        f.write(sig_bytes)

    print(
        f"[SEAL-OK] Board={board} v{version} | build_id={build_id} | "
        f"modules={len(modules)} assets={len(assets)} pkg={len(pkg_blob)}B | "
        f"signed_files={len(files_map) + len(rom_only_map)} | sig={len(sig_bytes)}B (RSA-2048-SHA256)"
    )
    return {
        "build_id": build_id,
        "pkg_size": len(pkg_blob),
        "modules": len(modules),
        "assets": len(assets),
        "pub_pem": key_info['pub_pem'],
    }


def sign_binaries(bin_paths, key_dir):
    key_info = _ensure_keypair(key_dir)
    for bp in bin_paths:
        if not os.path.isfile(bp):
            raise RuntimeError(f'Không tìm thấy tệp ảnh ROM để ký: {bp}')
        with open(bp, 'rb') as f:
            data = f.read()
        sig = _rsa_sign_sha256(key_info, data)
        sp = bp + '.sig'
        with open(sp, 'wb') as f:
            f.write(sig)
        print(f"[BIN-SIGNED] {os.path.basename(bp)} -> {os.path.basename(sp)} ({len(sig)}B RSA-2048-SHA256)")


def main():
    ap = argparse.ArgumentParser(description='Mã hóa & ký số RSA-2048 cho KHANH OS ROM')
    ap.add_argument('--rootfs', help='Thư mục rootfs overlay cần đóng gói & ký số')
    ap.add_argument('--board', default='r3p', help='Mã thiết bị (r3p / r3g)')
    ap.add_argument('--version', default='15.0.0', help='Phiên bản KHANH OS')
    ap.add_argument('--key-dir', required=True, help='Thư mục lưu cặp khóa ký số (nằm NGOÀI rootfs)')
    ap.add_argument('--sign-bin', nargs='*', help='Danh sách tệp .bin cần ký số RSA-2048')
    args = ap.parse_args()

    if args.rootfs:
        seal_rootfs(args.rootfs, args.board, args.version, args.key_dir)
    if args.sign_bin:
        sign_binaries(args.sign_bin, args.key_dir)
    if not args.rootfs and not args.sign_bin:
        ap.error('Cần truyền --rootfs hoặc --sign-bin')


if __name__ == '__main__':
    main()

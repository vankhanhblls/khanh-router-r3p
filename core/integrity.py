"""Xác thực chữ ký số RSA-2048 & giải mã gói hệ điều hành KHANH OS trong bộ nhớ.

- Khi chạy trên ROM chính thức (đã đóng gói bởi rom/seal_rom.py):
  * Kiểm tra chữ ký số RSA-2048 (SHA-256, PKCS#1 v1.5) của rom.manifest + rom.sig.
  * Đối chiếu SHA-256 toàn bộ tệp hệ thống cốt lõi (cả overlay '/' và phân vùng gốc '/rom').
  * Xác minh độc lập cả bộ nạp app.py để chống vá bỏ kiểm tra chữ ký.
  * Nếu phát hiện ROM đã bị bung ra chỉnh sửa dù chỉ 1 byte -> TỪ CHỐI KHỞI CHẠY (exit 77).
- Khi chạy ở chế độ phát triển / kiểm thử cục bộ (không có khanh_os.pkg):
  * Trả về trạng thái dev (sealed=False) để phục vụ phát triển & chạy unit test.
"""

import hashlib
import hmac
import json
import os
import sys
import zlib

MAGIC = b'KHOS1'
SHA256_DER_PREFIX = bytes.fromhex('3031300d060960864801650304020105000420')

# Được rom/seal_rom.py tự động ghi khi đóng gói ROM (trống ở chế độ mã nguồn dev)
SEALED_PUB_N_HEX = ""
SEALED_PUB_E = 65537

_SECURITY_STATE = {
    "sealed": False,
    "verified": False,
    "build_id": "",
    "board": "",
    "version": "",
    "sig_alg": "RSA-2048-SHA256",
    "enc_alg": "HMAC-SHA256-CTR",
    "checked_files": 0,
    "error": "",
}


class IntegrityError(RuntimeError):
    """Ngoại lệ khi phát hiện chữ ký số sai hoặc ROM bị chỉnh sửa."""


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_rsa_sha256(pub_n_int, pub_e_int, message_bytes, sig_bytes):
    """Xác thực chữ ký số chuẩn RSA PKCS#1 v1.5 + SHA-256 bằng 100% Python stdlib."""
    if not pub_n_int or not pub_e_int or not sig_bytes:
        return False
    k = (pub_n_int.bit_length() + 7) // 8
    if k < 128 or len(sig_bytes) != k:
        return False
    s = int.from_bytes(sig_bytes, 'big')
    if s <= 0 or s >= pub_n_int:
        return False
    em = pow(s, pub_e_int, pub_n_int).to_bytes(k, 'big')
    t = SHA256_DER_PREFIX + hashlib.sha256(message_bytes).digest()
    ps_len = k - len(t) - 3
    if ps_len < 8:
        return False
    expected = b'\x00\x01' + (b'\xff' * ps_len) + b'\x00' + t
    return hmac.compare_digest(em, expected)


def _keystream_xor(key_enc, nonce, data):
    out = bytearray(len(data))
    mv = memoryview(data)
    blocks = (len(data) + 31) // 32
    pos = 0
    for ctr in range(blocks):
        ks = hmac.new(key_enc, nonce + ctr.to_bytes(4, 'big'), hashlib.sha256).digest()
        end = min(pos + 32, len(data))
        for i in range(end - pos):
            out[pos + i] = mv[pos + i] ^ ks[i]
        pos = end
    return bytes(out)


def encrypt_payload(key_32, plaintext_bytes, nonce=None):
    """Mã hóa xác thực (Compress + HMAC-SHA256-CTR + Encrypt-then-MAC)."""
    if len(key_32) != 32:
        raise ValueError("Khóa mã hóa phải dài đúng 32 byte")
    comp = zlib.compress(plaintext_bytes, 9)
    iv = nonce if nonce is not None else os.urandom(16)
    if len(iv) != 16:
        raise ValueError("Nonce phải dài đúng 16 byte")
    k_enc = hmac.new(key_32, b'khanh-enc-v1:' + iv, hashlib.sha256).digest()
    k_mac = hmac.new(key_32, b'khanh-mac-v1:' + iv, hashlib.sha256).digest()
    ct = _keystream_xor(k_enc, iv, comp)
    tag = hmac.new(k_mac, MAGIC + iv + ct, hashlib.sha256).digest()
    return MAGIC + iv + tag + ct


def decrypt_payload(key_32, blob_bytes):
    """Giải mã và xác thực MAC (nếu sai 1 bit lập tức báo IntegrityError)."""
    if len(key_32) != 32:
        raise IntegrityError("Độ dài khóa giải mã không hợp lệ")
    if len(blob_bytes) < 5 + 16 + 32 or blob_bytes[:5] != MAGIC:
        raise IntegrityError("Định dạng gói mã hóa không hợp lệ")
    iv = blob_bytes[5:21]
    tag = blob_bytes[21:53]
    ct = blob_bytes[53:]
    k_enc = hmac.new(key_32, b'khanh-enc-v1:' + iv, hashlib.sha256).digest()
    k_mac = hmac.new(key_32, b'khanh-mac-v1:' + iv, hashlib.sha256).digest()
    expected_tag = hmac.new(k_mac, MAGIC + iv + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected_tag):
        raise IntegrityError("Gói mã hóa bị thay đổi hoặc sai khóa giải mã")
    comp = _keystream_xor(k_enc, iv, ct)
    try:
        return zlib.decompress(comp)
    except Exception as e:
        raise IntegrityError(f"Lỗi giải nén gói mã hóa: {e}")


def compute_sys_digest(root_prefix, sys_files):
    """Tính mã băm hệ thống từ các tệp hệ thống bất biến để ràng buộc khóa giải mã."""
    items = []
    for rel in sorted(sys_files):
        p = os.path.join(root_prefix, rel)
        if not os.path.isfile(p):
            raise IntegrityError(f"Thiếu tệp hệ thống bắt buộc: {rel}")
        items.append([rel, sha256_file(p)])
    raw = json.dumps(items, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(raw).digest()


def _detect_root_prefix(app_dir):
    """Xác định gốc rootfs ('/' trên router thật hoặc thư mục test rootfs khi kiểm thử)."""
    norm = os.path.abspath(app_dir)
    suffix = os.path.join('root', 'router_ui')
    if norm.endswith(suffix):
        base = norm[:-len(suffix)]
        return base if base else '/'
    return '/'


def get_sealed_context():
    import builtins
    ctx = getattr(builtins, '__KHANH_SEALED__', None)
    return ctx if isinstance(ctx, dict) else None


def get_sealed_asset(rel_path):
    """Đọc tệp tĩnh / template đã giải mã trong RAM (chỉ hoạt động khi chạy ROM đã mã hóa)."""
    ctx = get_sealed_context()
    if not ctx:
        return None
    key = str(rel_path or '').replace('\\', '/').lstrip('/')
    return (ctx.get('assets') or {}).get(key)


def verify_runtime_integrity(app_dir=None, strict=True):
    """Kiểm tra độc lập chữ ký số RSA-2048 + SHA-256 toàn bộ tệp ROM ngay bên trong mã đã giải mã.
    Chống triệt để việc vá app.py để bỏ qua kiểm tra chữ ký!
    """
    ctx = get_sealed_context()
    if app_dir is None:
        from core.config import ROOT_DIR
        app_dir = ROOT_DIR

    pkg_path = os.path.join(app_dir, 'khanh_os.pkg')
    manifest_path = os.path.join(app_dir, 'rom.manifest')
    sig_path = os.path.join(app_dir, 'rom.sig')

    # Nếu không có dấu hiệu ROM đã đóng gói (chế độ dev / unit test mã nguồn mở)
    if not ctx and not os.path.exists(pkg_path) and not SEALED_PUB_N_HEX:
        _SECURITY_STATE.update(sealed=False, verified=False, error='')
        return dict(_SECURITY_STATE)

    try:
        pub_n_hex = SEALED_PUB_N_HEX or (ctx or {}).get('pub_n_hex', '')
        pub_e = SEALED_PUB_E or int((ctx or {}).get('pub_e', 65537))
        if not pub_n_hex:
            raise IntegrityError("Thiếu khóa công khai RSA-2048 xác thực ROM")
        pub_n = int(pub_n_hex, 16)

        if (ctx or {}).get('native') and (ctx or {}).get('manifest_bytes') and (ctx or {}).get('sig_bytes'):
            manifest_bytes = ctx['manifest_bytes']
            sig_bytes = ctx['sig_bytes']
        else:
            for req_p in (pkg_path, manifest_path, sig_path):
                if not os.path.isfile(req_p):
                    raise IntegrityError(f"Thiếu thành phần bảo mật ROM: {os.path.basename(req_p)}")
            manifest_bytes = open(manifest_path, 'rb').read()
            sig_bytes = open(sig_path, 'rb').read()

        if not verify_rsa_sha256(pub_n, pub_e, manifest_bytes, sig_bytes):
            raise IntegrityError("Chữ ký số RSA-2048 của ROM KHÔNG HỢP LỆ")

        manifest = json.loads(manifest_bytes.decode('utf-8'))
        root_prefix = (ctx or {}).get('root_prefix') or _detect_root_prefix(app_dir)
        rom_layer = os.path.join(root_prefix, 'rom')
        has_rom_layer = os.path.isdir(rom_layer) and os.path.isdir(os.path.join(rom_layer, 'etc'))

        checked = 0
        # 1. Đối chiếu mọi tệp bắt buộc trên overlay hiện tại (và cả /rom nếu tồn tại)
        for rel, expected_hash in (manifest.get('files') or {}).items():
            fp = os.path.join(root_prefix, rel)
            if not os.path.isfile(fp):
                raise IntegrityError(f"Tệp ROM đã bị xóa: {rel}")
            if not hmac.compare_digest(sha256_file(fp), expected_hash):
                raise IntegrityError(f"Tệp ROM đã bị chỉnh sửa: {rel}")
            if has_rom_layer:
                rfp = os.path.join(rom_layer, rel)
                if os.path.isfile(rfp) and not hmac.compare_digest(sha256_file(rfp), expected_hash):
                    raise IntegrityError(f"Phân vùng /rom đã bị chỉnh sửa: {rel}")
            checked += 1

        # 2. Đối chiếu các tệp chỉ tồn tại lâu dài trong /rom (vd: etc/uci-defaults/99-khanh-router-os)
        for rel, expected_hash in (manifest.get('rom_only_files') or {}).items():
            if has_rom_layer:
                rfp = os.path.join(rom_layer, rel)
                if not os.path.isfile(rfp):
                    raise IntegrityError(f"Thiếu tệp gốc trong /rom: {rel}")
                if not hmac.compare_digest(sha256_file(rfp), expected_hash):
                    raise IntegrityError(f"Tệp gốc trong /rom đã bị chỉnh sửa: {rel}")
                checked += 1
            else:
                fp = os.path.join(root_prefix, rel)
                if os.path.isfile(fp):
                    if not hmac.compare_digest(sha256_file(fp), expected_hash):
                        raise IntegrityError(f"Tệp cấu hình ROM đã bị chỉnh sửa: {rel}")
                    checked += 1

        _SECURITY_STATE.update(
            sealed=True,
            verified=True,
            build_id=str(manifest.get('build_id', '')),
            board=str(manifest.get('board', '')),
            version=str(manifest.get('version', '')),
            checked_files=checked,
            error='',
        )
        return dict(_SECURITY_STATE)
    except Exception as e:
        _SECURITY_STATE.update(sealed=True, verified=False, error=str(e))
        if strict:
            try:
                with open('/tmp/.khanh_tamper_halt', 'w', encoding='utf-8') as f:
                    f.write(f"TAMPER_DETECTED: {e}\n")
            except Exception:
                pass
            sys.stderr.write(f"[KHANH-SECURITY] CANH BAO TOAN VEN ROM: {e}\n")
            sys.stderr.flush()
            os._exit(77)
        raise IntegrityError(str(e))


def get_security_status():
    return dict(_SECURITY_STATE)

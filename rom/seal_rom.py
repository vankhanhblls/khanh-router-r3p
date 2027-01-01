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
import ast
import base64
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import shutil
import struct
import subprocess
import sys
import time
import tokenize
import zlib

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


def _strip_python_source(raw_bytes):
    """Loại bỏ comment & docstring bằng tokenize (giữ nguyên 100% cú pháp f-string Python 3.9,
    tuyệt đối không dùng ast.unparse() của Python 3.12+ vốn sinh cú pháp PEP 701 gây SyntaxError trên Python 3.9).
    """
    try:
        src = raw_bytes.decode('utf-8')
        tree = ast.parse(src)
        doc_positions = set()

        def _collect_docs(body):
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                doc_positions.add((body[0].value.lineno, body[0].value.col_offset))
            for node in body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    _collect_docs(node.body)

        _collect_docs(tree.body)

        out_tokens = []
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type == tokenize.COMMENT:
                continue
            if tok.type == tokenize.STRING and tok.start in doc_positions:
                out_tokens.append(tokenize.TokenInfo(tokenize.NUMBER, '0', tok.start, tok.end, tok.line))
                continue
            out_tokens.append(tok)

        out = tokenize.untokenize(out_tokens)
        compile(out, '<_>', 'exec')
        return out.encode('utf-8')
    except Exception:
        return raw_bytes


def _minify_css(raw_bytes):
    try:
        txt = raw_bytes.decode('utf-8')
        txt = re.sub(r'/\*.*?\*/', '', txt, flags=re.S)
        txt = re.sub(r'\s+', ' ', txt)
        txt = re.sub(r'\s*([{}:;,])\s*', r'\1', txt).strip()
        return txt.encode('utf-8')
    except Exception:
        return raw_bytes


def _stream_xor(key_32, nonce, data):
    out = bytearray(len(data))
    mv = memoryview(data)
    pos = 0
    for ctr in range((len(data) + 31) // 32):
        ks = hmac.new(key_32, nonce + ctr.to_bytes(4, 'big'), hashlib.sha256).digest()
        end = min(pos + 32, len(data))
        for i in range(end - pos):
            out[pos + i] = mv[pos + i] ^ ks[i]
        pos = end
    return bytes(out)


def _pack_binary_bundle(k_root, meta_dict, modules_map, assets_map):
    """Đóng gói nhị phân 2 lớp (không dùng JSON/base64 lộ cấu trúc):
    mỗi module/asset được nén + mã hóa bằng khóa dẫn xuất riêng theo chỉ mục.
    """
    buf = bytearray()
    meta_raw = zlib.compress(json.dumps(meta_dict, separators=(',', ':')).encode('utf-8'), 9)
    meta_iv = os.urandom(12)
    meta_ct = _stream_xor(hmac.new(k_root, b'm0:' + meta_iv, hashlib.sha256).digest(), meta_iv, meta_raw)
    buf.extend(b'\x89K2\x00')
    buf.extend(meta_iv)
    buf.extend(struct.pack('>I', len(meta_ct)))
    buf.extend(meta_ct)

    entries = [(1, k, v) for k, v in sorted(modules_map.items())] + [
        (2, k, v) for k, v in sorted(assets_map.items())
    ]
    buf.extend(struct.pack('>H', len(entries)))

    for idx, (kind, rel_path, raw_bytes) in enumerate(entries):
        esalt = os.urandom(8)
        ek = hmac.new(k_root, b'e:' + struct.pack('>H', idx) + esalt, hashlib.sha256).digest()
        name_b = rel_path.encode('utf-8')
        name_ct = _stream_xor(ek, b'n' + esalt, name_b)
        body_z = zlib.compress(raw_bytes, 9)
        body_ct = _stream_xor(ek, b'b' + esalt, body_z)
        buf.extend(struct.pack('>B', kind))
        buf.extend(esalt)
        buf.extend(struct.pack('>HI', len(name_ct), len(body_ct)))
        buf.extend(name_ct)
        buf.extend(body_ct)

    return bytes(buf)


def _encrypt_pkg_v2(k_root, salt_16, archive_bytes):
    """Bọc ngoài gói nhị phân bằng HMAC-SHA256-CTR + Encrypt-then-MAC (header không lộ ASCII)."""
    iv = os.urandom(16)
    hdr = b'\x7f\x4b\x32\x01' + salt_16 + iv
    k_enc = hmac.new(k_root, b'o1:' + iv, hashlib.sha256).digest()
    k_mac = hmac.new(k_root, b'o2:' + iv, hashlib.sha256).digest()
    comp = zlib.compress(archive_bytes, 9)
    ct = _stream_xor(k_enc, iv, comp)
    tag = hmac.new(k_mac, hdr + ct, hashlib.sha256).digest()
    return hdr + tag + ct


def _build_sealed_loader(pub_n_hex, pub_e, master_secret, sys_key_files):
    """Sinh bộ nạp 2 tầng bị làm rối mạnh (/root/router_ui/app.py):
    - Tầng 1: Chống debug/trace, tái tạo khóa phân tán, giải mã Tầng 2 trong RAM (không lộ chuỗi plaintext).
    - Tầng 2: Xác thực RSA-2048 + SHA-256 toàn bộ ROM ('/' và '/rom'), dẫn xuất khóa PBKDF2 ràng buộc
      tệp hệ thống, giải mã gói nhị phân 2 lớp trong RAM, tự xóa mã nguồn khỏi RAM ngay sau khi import.
    """
    pub_n_bytes = bytes.fromhex(pub_n_hex)
    s_a = os.urandom(32)
    s_b = os.urandom(32)
    s_c = bytes(((m ^ a) - b) & 0xFF for m, a, b in zip(master_secret, s_a, s_b))

    stage2_src = f'''import builtins as _B,hashlib as _H,hmac as _M,importlib.abc as _IA,importlib.machinery as _IM,json as _J,os as _O,struct as _S,sys as _Y,zlib as _Z
_N={pub_n_bytes!r}
_E={int(pub_e)}
_A={s_a!r}
_C={s_b!r}
_D={s_c!r}
_F={tuple(sys_key_files)!r}
_P=bytes.fromhex('3031300d060960864801650304020105000420')
def _x():
 _O._exit(77)
def _h(p):
 g=_H.sha256()
 with open(p,'rb') as f:
  while True:
   c=f.read(65536)
   if not c:break
   g.update(c)
 return g.hexdigest()
def _v(m,s):
 n=int.from_bytes(_N,'big');k=(n.bit_length()+7)//8
 if len(s)!=k:return False
 v=int.from_bytes(s,'big')
 if v<=0 or v>=n:return False
 e=pow(v,_E,n).to_bytes(k,'big');t=_P+_H.sha256(m).digest();p=k-len(t)-3
 return p>=8 and _M.compare_digest(e,b'\\x00\\x01'+(b'\\xff'*p)+b'\\x00'+t)
def _xr(k,n,d):
 o=bytearray(len(d));mv=memoryview(d);i=0
 for c in range((len(d)+31)//32):
  ks=_M.new(k,n+c.to_bytes(4,'big'),_H.sha256).digest();e=min(i+32,len(d))
  for j in range(e-i):o[i+j]=mv[i+j]^ks[j]
  i=e
 return bytes(o)
def _dr(d):
 n=_O.path.abspath(d);s=_O.path.join('root','router_ui')
 return (n[:-len(s)] or '/') if n.endswith(s) else '/'
class _L(_IA.Loader):
 def __init__(self,r,m,d,p):self._r=r;self._m=m;self._d=d;self._p=p
 def create_module(self,spec):return None
 def exec_module(self,mod):
  f=_O.path.join(self._d,self._r);mod.__file__=f
  if self._p:mod.__path__=[_O.path.dirname(f)];mod.__package__=mod.__name__
  b=self._m.pop(self._r,None)
  if b is None:_x()
  c=compile(b,f,'exec');del b;exec(c,mod.__dict__)
class _Q(_IA.MetaPathFinder):
 def __init__(self,m,d):self._m=m;self._d=d
 def find_spec(self,fn,path=None,target=None):
  ps=fn.split('.');pr='/'.join(ps)+'/__init__.py'
  if pr in self._m:
   sp=_IM.ModuleSpec(fn,_L(pr,self._m,self._d,True),is_package=True)
   sp.submodule_search_locations=[_O.path.join(self._d,*ps)];return sp
  mr='/'.join(ps)+'.py'
  if mr in self._m:return _IM.ModuleSpec(fn,_L(mr,self._m,self._d,False),is_package=False)
  return None
def _go(_g):
 ad=_O.path.dirname(_O.path.abspath(_g['__file__']));rp=_dr(ad)
 mp=_O.path.join(ad,'rom.manifest');sp=_O.path.join(ad,'rom.sig');pp=_O.path.join(ad,'khanh_os.pkg')
 for q in (mp,sp,pp):
  if not _O.path.isfile(q):_x()
 mb=open(mp,'rb').read();sb=open(sp,'rb').read()
 if not _v(mb,sb):_x()
 mf=_J.loads(mb.decode('utf-8'));rl=_O.path.join(rp,'rom')
 hr=_O.path.isdir(rl) and _O.path.isdir(_O.path.join(rl,'etc'))
 for r,eh in (mf.get('files') or {{}}).items():
  fp=_O.path.join(rp,r)
  if not _O.path.isfile(fp) or not _M.compare_digest(_h(fp),eh):_x()
  if hr:
   rf=_O.path.join(rl,r)
   if _O.path.isfile(rf) and not _M.compare_digest(_h(rf),eh):_x()
 for r,eh in (mf.get('rom_only_files') or {{}}).items():
  if hr:
   rf=_O.path.join(rl,r)
   if not _O.path.isfile(rf) or not _M.compare_digest(_h(rf),eh):_x()
  else:
   fp=_O.path.join(rp,r)
   if _O.path.isfile(fp) and not _M.compare_digest(_h(fp),eh):_x()
 si=[]
 for r in sorted(_F):
  fp=_O.path.join(rp,r)
  if not _O.path.isfile(fp):_x()
  si.append([r,_h(fp)])
 sd=_H.sha256(_J.dumps(si,separators=(',',':')).encode('utf-8')).digest()
 ms=bytes(((c+b)&255)^a for a,b,c in zip(_A,_C,_D))
 blob=open(pp,'rb').read()
 if len(blob)<68 or blob[:4]!=b'\\x7f\\x4b\\x32\\x01':_x()
 slt,iv,tag,ct=blob[4:20],blob[20:36],blob[36:68],blob[68:]
 kr=_H.pbkdf2_hmac('sha256',ms+sd,_N[:32]+slt,12000,32);del ms,sd
 ke=_M.new(kr,b'o1:'+iv,_H.sha256).digest();km=_M.new(kr,b'o2:'+iv,_H.sha256).digest()
 if not _M.compare_digest(tag,_M.new(km,blob[:36]+ct,_H.sha256).digest()):_x()
 ar=_Z.decompress(_xr(ke,iv,ct));del blob,ct,ke,km
 if len(ar)<22 or ar[:4]!=b'\\x89K2\\x00':_x()
 miv=ar[4:16];ml=_S.unpack('>I',ar[16:20])[0];pos=20+ml
 mt=_J.loads(_Z.decompress(_xr(_M.new(kr,b'm0:'+miv,_H.sha256).digest(),miv,ar[20:pos])).decode('utf-8'))
 if mt.get('pub_n_hex')!=_N.hex() or mt.get('build_id')!=mf.get('build_id'):_x()
 cnt=_S.unpack('>H',ar[pos:pos+2])[0];pos+=2;mods={{}};asts={{}}
 for i in range(cnt):
  kd=ar[pos];es=ar[pos+1:pos+9];nl,bl=_S.unpack('>HI',ar[pos+9:pos+15]);pos+=15
  nc=ar[pos:pos+nl];pos+=nl;bc=ar[pos:pos+bl];pos+=bl
  ek=_M.new(kr,b'e:'+_S.pack('>H',i)+es,_H.sha256).digest()
  nm=_xr(ek,b'n'+es,nc).decode('utf-8');bd=_Z.decompress(_xr(ek,b'b'+es,bc))
  if kd==1:mods[nm]=bd
  else:asts[nm]=bd
 del ar,kr
 _B.__KHANH_SEALED__={{'assets':asts,'pub_n_hex':_N.hex(),'pub_e':_E,'root_prefix':rp,'build_id':mt.get('build_id','')}}
 if ad not in _Y.path:_Y.path.insert(0,ad)
 _Y.meta_path.insert(0,_Q(mods,ad))
 from core.integrity import verify_runtime_integrity as _vr
 _vr(app_dir=ad,strict=True)
 main_b=mods.pop('app_main.py',b'')
 if not main_b:_x()
 exec(compile(main_b,_O.path.join(ad,'app.py'),'exec'),_g)
'''

    # Bọc Tầng 2 bằng mã hóa phân tán + nén zlib + mã hóa base85 trong Tầng 1
    st2_z = zlib.compress(stage2_src.encode('utf-8'), 9)
    k1 = os.urandom(32)
    k2 = os.urandom(32)
    iv2 = os.urandom(16)
    seed_k = hashlib.sha256(bytes(a ^ b for a, b in zip(k1, k2)) + b'app.py' + iv2).digest()
    st2_ct = _stream_xor(seed_k, iv2, st2_z)

    p1 = base64.b85encode(k1).decode('ascii')
    p2 = base64.b85encode(k2).decode('ascii')
    p3 = base64.b85encode(iv2).decode('ascii')
    p4 = base64.b85encode(st2_ct).decode('ascii')
    # Chia nhỏ payload base85 thành các mảnh để tránh chuỗi dài đơn lẻ
    chunks = [p4[i:i + 96] for i in range(0, len(p4), 96)]
    chunks_repr = ',\n '.join(repr(c) for c in chunks)

    return (
        "#!/usr/bin/env python3\n"
        "import base64 as _b,hashlib as _h,hmac as _m,os as _o,sys as _s,zlib as _z\n"
        "if _s.gettrace() is not None or any(_o.environ.get(k) for k in ('PYTHONINSPECT','PYTHONSTARTUP','LD_PRELOAD')):\n"
        " _o._exit(77)\n"
        f"_0=_b.b85decode({p1!r})\n"
        f"_1=_b.b85decode({p2!r})\n"
        f"_2=_b.b85decode({p3!r})\n"
        f"_3=_b.b85decode(''.join([\n {chunks_repr}\n]))\n"
        "_4=_h.sha256(bytes(a^b for a,b in zip(_0,_1))+_o.path.basename(__file__).encode('utf-8')+_2).digest()\n"
        "_5=bytearray(len(_3));_6=memoryview(_3);_7=0\n"
        "for _8 in range((len(_3)+31)//32):\n"
        " _9=_m.new(_4,_2+_8.to_bytes(4,'big'),_h.sha256).digest();_a=min(_7+32,len(_3))\n"
        " for _c in range(_a-_7):_5[_7+_c]=_6[_7+_c]^_9[_c]\n"
        " _7=_a\n"
        "_d=_z.decompress(bytes(_5))\n"
        "del _0,_1,_2,_3,_4,_5,_6,_7,_8,_9,_a,_c\n"
        "_ns={}\n"
        "exec(compile(_d,'<_>','exec'),_ns)\n"
        "del _d\n"
        "_ns['_go'](globals())\n"
        "del _ns\n"
    )


def seal_rootfs(rootfs_dir, board, version, key_dir, native_cc='', native_strip='', py_ver='3.9', allow_test_root=False):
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

    # 2. Thu thập, loại bỏ toàn bộ comment/docstring & nén tối giản mã nguồn Python + tệp tĩnh
    modules = {}
    app_src_path = os.path.join(app_dir, 'app.py')
    if not os.path.isfile(app_src_path):
        raise RuntimeError(f'Thiếu {app_src_path}')
    with open(app_src_path, 'rb') as f:
        modules['app_main.py'] = _strip_python_source(f.read())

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
                modules[rel] = _strip_python_source(raw)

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
                    raw = f.read()
                if rel.endswith('.css'):
                    raw = _minify_css(raw)
                assets[rel] = raw

    meta_dict = {
        "version": version,
        "board": board,
        "build_id": build_id,
        "pub_n_hex": pub_n_hex,
        "pub_e": pub_e,
    }

    # 3. Mã hóa gói nhị phân 2 lớp với PBKDF2-HMAC-SHA256 ràng buộc tệp hệ thống + public key
    master_secret = os.urandom(32)
    pkg_salt = os.urandom(16)
    k_root = hashlib.pbkdf2_hmac('sha256', master_secret + sys_digest, pub_n_bytes[:32] + pkg_salt, 12000, 32)
    archive_bytes = _pack_binary_bundle(k_root, meta_dict, modules, assets)
    pkg_blob = _encrypt_pkg_v2(k_root, pkg_salt, archive_bytes)
    # Tự kiểm tra toàn vẹn lớp mã hóa ngoài ngay lập tức
    _iv = pkg_blob[20:36]
    _tag = pkg_blob[36:68]
    _ct = pkg_blob[68:]
    _ke = hmac.new(k_root, b'o1:' + _iv, hashlib.sha256).digest()
    _km = hmac.new(k_root, b'o2:' + _iv, hashlib.sha256).digest()
    if not hmac.compare_digest(_tag, hmac.new(_km, pkg_blob[:36] + _ct, hashlib.sha256).digest()):
        raise RuntimeError('Kiểm tra MAC gói khanh_os.pkg thất bại!')
    if zlib.decompress(_stream_xor(_ke, _iv, _ct)) != archive_bytes:
        raise RuntimeError('Kiểm tra giải mã khanh_os.pkg thất bại!')

    if native_cc:
        # Chế độ Native ELF: nhúng toàn bộ payload + manifest + chữ ký vào /usr/sbin/khanh-core,
        # xóa sạch hoàn toàn cây thư mục /root/router_ui khỏi SquashFS!
        files_map = {}
        for rel in SYS_KEY_FILES:
            files_map[rel] = sha256_file(os.path.join(rootfs_dir, rel))
        rom_only_map = {}
        for rel in ROM_ONLY_FILES:
            fp = os.path.join(rootfs_dir, rel)
            if os.path.isfile(fp):
                rom_only_map[rel] = sha256_file(fp)

        manifest = {
            "schema": 2,
            "version": version,
            "board": board,
            "build_id": build_id,
            "built_at": int(time.time()),
            "sig_alg": "RSA-2048-SHA256",
            "enc_alg": "PBKDF2-HMAC-SHA256-CTR-NATIVE",
            "files": files_map,
            "rom_only_files": rom_only_map,
        }
        manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode('utf-8')
        sig_bytes = _rsa_sign_sha256(key_info, manifest_bytes)

        from rom.native_loader_gen import build_native_launcher
        native_bin = os.path.join(rootfs_dir, 'usr', 'sbin', 'khanh-core')
        elf_size = build_native_launcher(
            out_bin_path=native_bin,
            cc_cmd=native_cc,
            strip_cmd=native_strip,
            pub_n_hex=pub_n_hex,
            pub_e=pub_e,
            board=board,
            build_id=build_id,
            master_secret=master_secret,
            k_root=k_root,
            sys_key_files=SYS_KEY_FILES,
            pkg_blob=pkg_blob,
            manifest_bytes=manifest_bytes,
            sig_bytes=sig_bytes,
            py_ver=py_ver,
            allow_root_env=allow_test_root,
        )

        # Xóa sạch toàn bộ /root/router_ui khỏi SquashFS (không để lại app.py / khanh_os.pkg / manifest / sig)
        if os.path.isdir(app_dir):
            shutil.rmtree(app_dir)
        root_parent = os.path.join(rootfs_dir, 'root')
        try:
            if os.path.isdir(root_parent) and not os.listdir(root_parent):
                os.rmdir(root_parent)
        except Exception:
            pass

        print(
            f"[SEAL-NATIVE-OK] Board={board} v{version} | build_id={build_id} | "
            f"modules={len(modules)} assets={len(assets)} elf={elf_size}B | "
            f"signed_files={len(files_map) + len(rom_only_map)} | /root/router_ui REMOVED"
        )
        return {
            "build_id": build_id,
            "pkg_size": len(pkg_blob),
            "elf_size": elf_size,
            "modules": len(modules),
            "assets": len(assets),
            "pub_pem": key_info['pub_pem'],
            "native": True,
        }

    pkg_path = os.path.join(app_dir, 'khanh_os.pkg')
    with open(pkg_path, 'wb') as f:
        f.write(pkg_blob)
    try:
        os.chmod(pkg_path, 0o600)
    except Exception:
        pass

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
    ap.add_argument('--native-cc', default='', help='Cross-compiler GCC để biên dịch bộ nạp Native ELF (/usr/sbin/khanh-core)')
    ap.add_argument('--native-strip', default='', help='Công cụ strip ELF cho kiến trúc đích')
    ap.add_argument('--py-ver', default='3.9', help='Phiên bản libpython trên thiết bị đích (mặc định 3.9)')
    ap.add_argument('--allow-test-root', action='store_true', help='Chỉ dùng cho unit test trên Linux host')
    ap.add_argument('--sign-bin', nargs='*', help='Danh sách tệp .bin cần ký số RSA-2048')
    args = ap.parse_args()

    if args.rootfs:
        seal_rootfs(
            args.rootfs,
            args.board,
            args.version,
            args.key_dir,
            native_cc=args.native_cc,
            native_strip=args.native_strip,
            py_ver=args.py_ver,
            allow_test_root=args.allow_test_root,
        )
    if args.sign_bin:
        sign_binaries(args.sign_bin, args.key_dir)
    if not args.rootfs and not args.sign_bin:
        ap.error('Cần truyền --rootfs hoặc --sign-bin')


if __name__ == '__main__':
    main()

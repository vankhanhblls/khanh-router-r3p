#!/usr/bin/env python3
"""Trình sinh & biên dịch bộ nạp Native C (ELF stripped) cho KHANH OS.

- Biên dịch toàn bộ logic kiểm tra toàn vẹn hệ thống, dẫn xuất khóa PBKDF2-HMAC-SHA256,
  giải mã tầng ngoài HMAC-SHA256-CTR, chống debug (ptrace / TracerPid / LD_PRELOAD / PYTHON*)
  và toàn bộ gói mã hóa + manifest + chữ ký RSA-2048 trực tiếp vào file nhị phân ELF `/usr/sbin/khanh-core`.
- Loại bỏ hoàn toàn thư mục `/root/router_ui` (không còn `app.py`, `khanh_os.pkg`, `rom.manifest`,
  `rom.sig` trên phân vùng SquashFS).
- Không phụ thuộc thư viện ngoài (chỉ dùng libc + dlopen `libpython3.9.so.1.0` sẵn có của OpenWrt).
"""

import hashlib
import hmac
import os
import secrets
import struct
import subprocess
import tempfile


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


def _c_byte_array(name, data):
    lines = [f"static const unsigned char {name}[{len(data)}] = {{"]
    for i in range(0, len(data), 16):
        chunk = data[i:i + 16]
        lines.append("  " + ",".join(f"0x{b:02x}" for b in chunk) + ",")
    lines.append("};")
    return "\n".join(lines)


def _build_inmem_python_bootstrap(pub_n_hex, pub_e, board, build_id, allow_test_probe=False):
    """Mã Python khởi chạy nội bộ (được mã hóa nằm trong .rodata của ELF, KHÔNG bao giờ tồn tại trên đĩa)."""
    pub_n_bytes = bytes.fromhex(pub_n_hex)
    test_hook = (
        " if _O.environ.get('_KH_TEST_PROBE')=='1':\n"
        "  _mg={'__name__':'app','__file__':_O.path.join(ad,'app.py'),'__builtins__':_B}\n"
        "  exec(compile(main_b,_mg['__file__'],'exec'),_mg)\n"
        "  from core.integrity import get_security_status as _gs\n"
        "  _st=_gs();assert _st['sealed'] and _st['verified'],_st\n"
        "  _cl=_mg['app'].test_client()\n"
        "  assert _cl.get('/').status_code==200\n"
        "  assert _cl.get('/static/js/app.js').status_code==200\n"
        "  assert _cl.get('/static/css/main.css').status_code==200\n"
        "  print('NATIVE_SEALED_BOOT_OK');return\n"
        if allow_test_probe
        else ""
    )
    return f'''import builtins as _B,hashlib as _H,hmac as _M,importlib.abc as _IA,importlib.machinery as _IM,json as _J,os as _O,struct as _S,sys as _Y,zlib as _Z
_N={pub_n_bytes!r}
_E={int(pub_e)}
_BD={board!r}
_BI={build_id!r}
def _x():
 _O._exit(77)
def _xr(k,n,d):
 o=bytearray(len(d));mv=memoryview(d);i=0
 for c in range((len(d)+31)//32):
  ks=_M.new(k,n+c.to_bytes(4,'big'),_H.sha256).digest();e=min(i+32,len(d))
  for j in range(e-i):o[i+j]=mv[i+j]^ks[j]
  i=e
 return bytes(o)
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
def _launch(_g):
 _ar_z=_g.pop('_CA',None);_kr=_g.pop('_CK',None);_mb=_g.pop('_CM',None);_sb=_g.pop('_CS',None);_rp=_g.pop('_CR','/')
 if not (_ar_z and _kr and _mb and _sb):_x()
 _Y.argv=['/usr/sbin/khanh-core']
 for _sp in ('/usr/lib/python3.9/site-packages','/usr/lib/python3.9'):
  if _O.path.isdir(_sp) and _sp not in _Y.path:_Y.path.append(_sp)
 ar=_Z.decompress(_ar_z);del _ar_z
 if len(ar)<22 or ar[:4]!=b'\\x89K2\\x00':_x()
 miv=ar[4:16];ml=_S.unpack('>I',ar[16:20])[0];pos=20+ml
 mt=_J.loads(_Z.decompress(_xr(_M.new(_kr,b'm0:'+miv,_H.sha256).digest(),miv,ar[20:pos])).decode('utf-8'))
 if mt.get('pub_n_hex')!=_N.hex() or mt.get('build_id')!=_BI:_x()
 cnt=_S.unpack('>H',ar[pos:pos+2])[0];pos+=2;mods={{}};asts={{}}
 for i in range(cnt):
  kd=ar[pos];es=ar[pos+1:pos+9];nl,bl=_S.unpack('>HI',ar[pos+9:pos+15]);pos+=15
  nc=ar[pos:pos+nl];pos+=nl;bc=ar[pos:pos+bl];pos+=bl
  ek=_M.new(_kr,b'e:'+_S.pack('>H',i)+es,_H.sha256).digest()
  nm=_xr(ek,b'n'+es,nc).decode('utf-8');bd=_Z.decompress(_xr(ek,b'b'+es,bc))
  if kd==1:mods[nm]=bd
  else:asts[nm]=bd
 del ar,_kr
 ad=_O.path.join(_rp,'root','router_ui')
 _B.__KHANH_SEALED__={{'native':True,'assets':asts,'pub_n_hex':_N.hex(),'pub_e':_E,'root_prefix':_rp,'build_id':_BI,'board':_BD,'manifest_bytes':_mb,'sig_bytes':_sb}}
 if ad not in _Y.path:_Y.path.insert(0,ad)
 _Y.meta_path.insert(0,_Q(mods,ad))
 from core.integrity import verify_runtime_integrity as _vr
 _vr(app_dir=ad,strict=True)
 main_b=mods.pop('app_main.py',b'')
 if not main_b:_x()
{test_hook} _mg={{'__name__':'__main__','__file__':_O.path.join(ad,'app.py'),'__builtins__':_B}}
 exec(compile(main_b,_mg['__file__'],'exec'),_mg)
_launch(globals())
'''


def generate_native_c_source(
    pub_n_hex,
    pub_e,
    board,
    build_id,
    master_secret,
    sys_key_files,
    pkg_blob,
    manifest_bytes,
    sig_bytes,
    py_ver='3.9',
):
    """Sinh mã nguồn C hoàn chỉnh nhúng toàn bộ payload mã hóa & bộ nạp native."""
    pub_n_bytes = bytes.fromhex(pub_n_hex)
    # Tách master_secret thành 3 mảng byte ngẫu nhiên kết hợp số học
    s_a = os.urandom(32)
    s_b = os.urandom(32)
    s_c = bytes(((m ^ a) - b) & 0xFF for m, a, b in zip(master_secret, s_a, s_b))

    # Mã hóa manifest, sig và mã bootstrap Python bằng khóa dẫn xuất từ k_root trong C
    # Lưu ý: C sẽ tính k_root từ (master_secret + sys_digest, pub_n[:32] + pkg_salt),
    # rồi giải mã pkg_blob, manifest_enc, sig_enc, boot_enc trực tiếp trong RAM!
    # Để đồng bộ, ta cần k_root ngay lúc đóng gói -> truyền k_root qua salt/iv của pkg_blob không đủ
    # vì sys_digest phụ thuộc file trên đĩa -> do đó manifest_enc, sig_enc, boot_enc được mã hóa
    # bằng khóa tĩnh phân tán riêng (hoặc bằng k_root? -> tốt nhất bằng k_root!).
    raise NotImplementedError("Dùng build_native_launcher() trực tiếp")


def build_native_launcher(
    out_bin_path,
    cc_cmd,
    strip_cmd,
    pub_n_hex,
    pub_e,
    board,
    build_id,
    master_secret,
    k_root,
    sys_key_files,
    pkg_blob,
    manifest_bytes,
    sig_bytes,
    py_ver='3.9',
    allow_root_env=False,
):
    """Sinh mã C, biên dịch bằng cross-compiler OpenWrt và strip sạch symbol ra `out_bin_path`."""
    pub_n_bytes = bytes.fromhex(pub_n_hex)
    s_a = os.urandom(32)
    s_b = os.urandom(32)
    s_c = bytes(((m ^ a) - b) & 0xFF for m, a, b in zip(master_secret, s_a, s_b))

    # Mã hóa manifest, sig và Python bootstrap bằng khóa dẫn xuất từ k_root (ràng buộc file hệ thống!)
    aux_iv = os.urandom(16)
    k_aux = hmac.new(k_root, b'aux:' + aux_iv, hashlib.sha256).digest()
    boot_py = _build_inmem_python_bootstrap(pub_n_hex, pub_e, board, build_id, allow_test_probe=allow_root_env).encode('utf-8')
    mf_enc = _stream_xor(k_aux, b'mf:' + aux_iv, manifest_bytes)
    sg_enc = _stream_xor(k_aux, b'sg:' + aux_iv, sig_bytes)
    bt_enc = _stream_xor(k_aux, b'bt:' + aux_iv, boot_py)

    # Mã hóa tên các tệp hệ thống trong SYS_KEY_FILES để `strings khanh-core` không lộ danh sách tệp
    path_key = os.urandom(32)
    path_iv = os.urandom(16)
    sorted_sys = sorted(sys_key_files)
    paths_joined = ("\n".join(sorted_sys)).encode('utf-8')
    paths_enc = _stream_xor(path_key, path_iv, paths_joined)
    pk_a = os.urandom(32)
    pk_b = bytes(x ^ y for x, y in zip(path_key, pk_a))

    allow_root_flag = "1" if allow_root_env else "0"

    c_src = f'''#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <unistd.h>
#include <wchar.h>

static void _wipe(void *p, size_t n) {{
    volatile unsigned char *v = (volatile unsigned char *)p;
    while (n--) *v++ = 0;
}}

static int _ct_eq(const unsigned char *a, const unsigned char *b, size_t n) {{
    unsigned char d = 0;
    for (size_t i = 0; i < n; i++) d |= (unsigned char)(a[i] ^ b[i]);
    return d == 0;
}}

/* ---- Standalone SHA-256 ---- */
typedef struct {{
    uint32_t s[8];
    uint64_t bits;
    unsigned char buf[64];
    size_t len;
}} _s256_t;

static const uint32_t _K256[64] = {{
    0x428a2f98u,0x71374491u,0xb5c0fbcfu,0xe9b5dba5u,0x3956c25bu,0x59f111f1u,0x923f82a4u,0xab1c5ed5u,
    0xd807aa98u,0x12835b01u,0x243185beu,0x550c7dc3u,0x72be5d74u,0x80deb1feu,0x9bdc06a7u,0xc19bf174u,
    0xe49b69c1u,0xefbe4786u,0x0fc19dc6u,0x240ca1ccu,0x2de92c6fu,0x4a7484aau,0x5cb0a9dcu,0x76f988dau,
    0x983e5152u,0xa831c66du,0xb00327c8u,0xbf597fc7u,0xc6e00bf3u,0xd5a79147u,0x06ca6351u,0x14292967u,
    0x27b70a85u,0x2e1b2138u,0x4d2c6dfcu,0x53380d13u,0x650a7354u,0x766a0abbu,0x81c2c92eu,0x92722c85u,
    0xa2bfe8a1u,0xa81a664bu,0xc24b8b70u,0xc76c51a3u,0xd192e819u,0xd6990624u,0xf40e3585u,0x106aa070u,
    0x19a4c116u,0x1e376c08u,0x2748774cu,0x34b0bcb5u,0x391c0cb3u,0x4ed8aa4au,0x5b9cca4fu,0x682e6ff3u,
    0x748f82eeu,0x78a5636fu,0x84c87814u,0x8cc70208u,0x90befffau,0xa4506cebu,0xbef9a3f7u,0xc67178f2u
}};

static inline uint32_t _rr(uint32_t x, unsigned n) {{ return (x >> n) | (x << (32 - n)); }}

static void _s256_blk(_s256_t *c, const unsigned char b[64]) {{
    uint32_t w[64], a, bb, cc, d, e, f, g, h;
    for (int i = 0; i < 16; i++)
        w[i] = ((uint32_t)b[4*i]<<24)|((uint32_t)b[4*i+1]<<16)|((uint32_t)b[4*i+2]<<8)|(uint32_t)b[4*i+3];
    for (int i = 16; i < 64; i++) {{
        uint32_t s0 = _rr(w[i-15],7)^_rr(w[i-15],18)^(w[i-15]>>3);
        uint32_t s1 = _rr(w[i-2],17)^_rr(w[i-2],19)^(w[i-2]>>10);
        w[i] = w[i-16] + s0 + w[i-7] + s1;
    }}
    a=c->s[0]; bb=c->s[1]; cc=c->s[2]; d=c->s[3]; e=c->s[4]; f=c->s[5]; g=c->s[6]; h=c->s[7];
    for (int i = 0; i < 64; i++) {{
        uint32_t S1 = _rr(e,6)^_rr(e,11)^_rr(e,25);
        uint32_t ch = (e&f)^((~e)&g);
        uint32_t t1 = h + S1 + ch + _K256[i] + w[i];
        uint32_t S0 = _rr(a,2)^_rr(a,13)^_rr(a,22);
        uint32_t mj = (a&bb)^(a&cc)^(bb&cc);
        uint32_t t2 = S0 + mj;
        h=g; g=f; f=e; e=d+t1; d=cc; cc=bb; bb=a; a=t1+t2;
    }}
    c->s[0]+=a; c->s[1]+=bb; c->s[2]+=cc; c->s[3]+=d; c->s[4]+=e; c->s[5]+=f; c->s[6]+=g; c->s[7]+=h;
}}

static void _s256_init(_s256_t *c) {{
    c->s[0]=0x6a09e667u; c->s[1]=0xbb67ae85u; c->s[2]=0x3c6ef372u; c->s[3]=0xa54ff53au;
    c->s[4]=0x510e527fu; c->s[5]=0x9b05688cu; c->s[6]=0x1f83d9abu; c->s[7]=0x5be0cd19u;
    c->bits=0; c->len=0;
}}

static void _s256_upd(_s256_t *c, const void *data, size_t n) {{
    const unsigned char *p = (const unsigned char *)data;
    c->bits += (uint64_t)n * 8u;
    if (c->len > 0) {{
        size_t take = 64 - c->len;
        if (take > n) take = n;
        memcpy(c->buf + c->len, p, take);
        c->len += take; p += take; n -= take;
        if (c->len == 64) {{ _s256_blk(c, c->buf); c->len = 0; }}
    }}
    while (n >= 64) {{ _s256_blk(c, p); p += 64; n -= 64; }}
    if (n > 0) {{ memcpy(c->buf, p, n); c->len = n; }}
}}

static void _s256_fin(_s256_t *c, unsigned char out[32]) {{
    uint64_t b = c->bits;
    unsigned char pad = 0x80;
    _s256_upd(c, &pad, 1);
    unsigned char z = 0;
    while (c->len != 56) _s256_upd(c, &z, 1);
    unsigned char lb[8];
    for (int i = 0; i < 8; i++) lb[i] = (unsigned char)((b >> (56 - 8*i)) & 0xFF);
    _s256_upd(c, lb, 8);
    for (int i = 0; i < 8; i++) {{
        out[4*i]   = (unsigned char)(c->s[i] >> 24);
        out[4*i+1] = (unsigned char)(c->s[i] >> 16);
        out[4*i+2] = (unsigned char)(c->s[i] >> 8);
        out[4*i+3] = (unsigned char)(c->s[i]);
    }}
}}

static void _hmac256(const unsigned char *k, size_t kl, const unsigned char *m1, size_t l1,
                     const unsigned char *m2, size_t l2, unsigned char out[32]) {{
    unsigned char kb[64], ip[64], op[64], ih[32];
    memset(kb, 0, 64);
    if (kl > 64) {{ _s256_t c; _s256_init(&c); _s256_upd(&c, k, kl); _s256_fin(&c, kb); }}
    else memcpy(kb, k, kl);
    for (int i = 0; i < 64; i++) {{ ip[i] = kb[i] ^ 0x36; op[i] = kb[i] ^ 0x5c; }}
    _s256_t ci; _s256_init(&ci); _s256_upd(&ci, ip, 64);
    if (l1) _s256_upd(&ci, m1, l1);
    if (l2) _s256_upd(&ci, m2, l2);
    _s256_fin(&ci, ih);
    _s256_t co; _s256_init(&co); _s256_upd(&co, op, 64); _s256_upd(&co, ih, 32); _s256_fin(&co, out);
    _wipe(kb, 64); _wipe(ip, 64); _wipe(op, 64); _wipe(ih, 32);
}}

static void _pbkdf2_sha256(const unsigned char *pw, size_t pwl, const unsigned char *slt, size_t sltl,
                           unsigned iters, unsigned char out[32]) {{
    unsigned char u[32], t[32], be1[4] = {{0,0,0,1}};
    _hmac256(pw, pwl, slt, sltl, be1, 4, u);
    memcpy(t, u, 32);
    for (unsigned i = 1; i < iters; i++) {{
        _hmac256(pw, pwl, u, 32, NULL, 0, u);
        for (int j = 0; j < 32; j++) t[j] ^= u[j];
    }}
    memcpy(out, t, 32);
    _wipe(u, 32); _wipe(t, 32);
}}

static void _stream_xor_c(const unsigned char k[32], const unsigned char *nonce, size_t nl,
                          const unsigned char *in, unsigned char *out, size_t len) {{
    unsigned char nb[64], ks[32];
    if (nl > 56) _exit(77);
    memcpy(nb, nonce, nl);
    size_t pos = 0;
    uint32_t ctr = 0;
    while (pos < len) {{
        nb[nl]   = (unsigned char)(ctr >> 24);
        nb[nl+1] = (unsigned char)(ctr >> 16);
        nb[nl+2] = (unsigned char)(ctr >> 8);
        nb[nl+3] = (unsigned char)(ctr);
        _hmac256(k, 32, nb, nl + 4, NULL, 0, ks);
        size_t chunk = len - pos;
        if (chunk > 32) chunk = 32;
        for (size_t i = 0; i < chunk; i++) out[pos + i] = in[pos + i] ^ ks[i];
        pos += chunk;
        ctr++;
    }}
    _wipe(ks, 32);
}}

static int _sha256_file_hex(const char *path, char hex[65]) {{
    FILE *f = fopen(path, "rb");
    if (!f) return -1;
    _s256_t c; _s256_init(&c);
    unsigned char buf[16384];
    size_t r;
    while ((r = fread(buf, 1, sizeof(buf), f)) > 0) _s256_upd(&c, buf, r);
    fclose(f);
    unsigned char d[32];
    _s256_fin(&c, d);
    static const char hx[] = "0123456789abcdef";
    for (int i = 0; i < 32; i++) {{ hex[2*i] = hx[d[i]>>4]; hex[2*i+1] = hx[d[i]&15]; }}
    hex[64] = '\\0';
    return 0;
}}

static void _anti_debug(void) {{
    const char *lp = getenv("LD_PRELOAD");
    if (lp && lp[0] != '\\0' && strcmp(lp, "/lib/libsetlbf.so") != 0) _exit(77);
    const char *bad_env[] = {{
        "LD_AUDIT", "PYTHONINSPECT", "PYTHONSTARTUP",
        "PYTHONVERBOSE", "PYTHONDEBUG", "PYTHONPATH", NULL
    }};
    for (int i = 0; bad_env[i]; i++) {{
        const char *v = getenv(bad_env[i]);
        if (v && v[0] != '\\0') _exit(77);
    }}
    FILE *f = fopen("/proc/self/status", "r");
    if (f) {{
        char line[256];
        while (fgets(line, sizeof(line), f)) {{
            if (strncmp(line, "TracerPid:", 10) == 0) {{
                long pid = strtol(line + 10, NULL, 10);
                if (pid != 0) {{ fclose(f); _exit(77); }}
                break;
            }}
        }}
        fclose(f);
    }}
    prctl(PR_SET_DUMPABLE, 0, 0, 0, 0);
}}

{_c_byte_array("_N32", pub_n_bytes[:32])}
{_c_byte_array("_SA", s_a)}
{_c_byte_array("_SB", s_b)}
{_c_byte_array("_SC", s_c)}
{_c_byte_array("_PKA", pk_a)}
{_c_byte_array("_PKB", pk_b)}
{_c_byte_array("_PIV", path_iv)}
{_c_byte_array("_PEN", paths_enc)}
{_c_byte_array("_AIV", aux_iv)}
{_c_byte_array("_MFE", mf_enc)}
{_c_byte_array("_SGE", sg_enc)}
{_c_byte_array("_BTE", bt_enc)}
{_c_byte_array("_PKG", pkg_blob)}

typedef void (*fn_py_setprog)(const wchar_t *);
typedef void (*fn_py_init)(void);
typedef int  (*fn_py_fin)(void);
typedef int  (*fn_py_run)(const char *);
typedef void *(*fn_py_addmod)(const char *);
typedef void *(*fn_py_moddict)(void *);
typedef void *(*fn_py_bytes)(const char *, ssize_t);
typedef void *(*fn_py_unicode)(const char *);
typedef int  (*fn_py_dictset)(void *, const char *, void *);
typedef void (*fn_py_decref)(void *);

int main(void) {{
    _anti_debug();

    const char *root_prefix = "/";
#if {allow_root_flag}
    const char *env_rp = getenv("_KH_TEST_ROOT");
    if (env_rp && env_rp[0]) root_prefix = env_rp;
#endif

    /* 1. Giải mã danh sách tệp hệ thống & tính sys_digest giống hệt compute_sys_digest() */
    unsigned char pk[32];
    for (int i = 0; i < 32; i++) pk[i] = _PKA[i] ^ _PKB[i];
    size_t plen = sizeof(_PEN);
    char *plist = (char *)malloc(plen + 1);
    if (!plist) _exit(77);
    _stream_xor_c(pk, _PIV, sizeof(_PIV), _PEN, (unsigned char *)plist, plen);
    plist[plen] = '\\0';
    _wipe(pk, 32);

    _s256_t sd_ctx;
    _s256_init(&sd_ctx);
    _s256_upd(&sd_ctx, "[", 1);
    int first = 1;
    char *cur = plist;
    while (cur && *cur) {{
        char *nl = strchr(cur, '\\n');
        if (nl) *nl = '\\0';
        char full[512];
        size_t rpl = strlen(root_prefix);
        if (rpl > 0 && root_prefix[rpl - 1] == '/')
            snprintf(full, sizeof(full), "%s%s", root_prefix, cur);
        else
            snprintf(full, sizeof(full), "%s/%s", root_prefix, cur);
        char hex[65];
        if (_sha256_file_hex(full, hex) != 0) _exit(77);
        if (!first) _s256_upd(&sd_ctx, ",", 1);
        first = 0;
        _s256_upd(&sd_ctx, "[\\"", 2);
        _s256_upd(&sd_ctx, cur, strlen(cur));
        _s256_upd(&sd_ctx, "\\",\\"", 3);
        _s256_upd(&sd_ctx, hex, 64);
        _s256_upd(&sd_ctx, "\\"]", 2);
        cur = nl ? (nl + 1) : NULL;
    }}
    _s256_upd(&sd_ctx, "]", 1);
    _wipe(plist, plen);
    free(plist);

    unsigned char sys_digest[32];
    _s256_fin(&sd_ctx, sys_digest);

    /* 2. Tái tạo master_secret + dẫn xuất khóa PBKDF2-HMAC-SHA256 */
    if (sizeof(_PKG) < 69 || _PKG[0] != 0x7f || _PKG[1] != 0x4b || _PKG[2] != 0x32 || _PKG[3] != 0x01) _exit(77);
    unsigned char pw[64], slt_buf[48], k_root[32];
    for (int i = 0; i < 32; i++) pw[i] = (unsigned char)(((_SC[i] + _SB[i]) & 0xFF) ^ _SA[i]);
    memcpy(pw + 32, sys_digest, 32);
    memcpy(slt_buf, _N32, 32);
    memcpy(slt_buf + 32, _PKG + 4, 16);
    _pbkdf2_sha256(pw, 64, slt_buf, 48, 12000, k_root);
    _wipe(pw, 64);
    _wipe(sys_digest, 32);

    /* 3. Xác thực MAC & giải mã lớp ngoài gói _PKG */
    const unsigned char *iv = _PKG + 20;
    const unsigned char *tag = _PKG + 36;
    const unsigned char *ct = _PKG + 68;
    size_t ct_len = sizeof(_PKG) - 68;
    unsigned char k_enc[32], k_mac[32], exp_tag[32], lbl_e[19], lbl_m[19];
    memcpy(lbl_e, "o1:", 3); memcpy(lbl_e + 3, iv, 16);
    memcpy(lbl_m, "o2:", 3); memcpy(lbl_m + 3, iv, 16);
    _hmac256(k_root, 32, lbl_e, 19, NULL, 0, k_enc);
    _hmac256(k_root, 32, lbl_m, 19, NULL, 0, k_mac);
    _hmac256(k_mac, 32, _PKG, 36, ct, ct_len, exp_tag);
    if (!_ct_eq(tag, exp_tag, 32)) _exit(77);

    unsigned char *ar_z = (unsigned char *)malloc(ct_len);
    if (!ar_z) _exit(77);
    _stream_xor_c(k_enc, iv, 16, ct, ar_z, ct_len);
    _wipe(k_enc, 32); _wipe(k_mac, 32); _wipe(exp_tag, 32);

    /* 4. Giải mã manifest, sig và mã bootstrap Python nội bộ */
    unsigned char k_aux[32], lbl_a[20];
    memcpy(lbl_a, "aux:", 4); memcpy(lbl_a + 4, _AIV, 16);
    _hmac256(k_root, 32, lbl_a, 20, NULL, 0, k_aux);

    unsigned char *mf_b = (unsigned char *)malloc(sizeof(_MFE));
    unsigned char *sg_b = (unsigned char *)malloc(sizeof(_SGE));
    char *bt_s = (char *)malloc(sizeof(_BTE) + 1);
    if (!mf_b || !sg_b || !bt_s) _exit(77);

    unsigned char n_aux[19];
    memcpy(n_aux, "mf:", 3); memcpy(n_aux + 3, _AIV, 16);
    _stream_xor_c(k_aux, n_aux, 19, _MFE, mf_b, sizeof(_MFE));
    memcpy(n_aux, "sg:", 3);
    _stream_xor_c(k_aux, n_aux, 19, _SGE, sg_b, sizeof(_SGE));
    memcpy(n_aux, "bt:", 3);
    _stream_xor_c(k_aux, n_aux, 19, _BTE, (unsigned char *)bt_s, sizeof(_BTE));
    bt_s[sizeof(_BTE)] = '\\0';
    _wipe(k_aux, 32);

    /* 5. Nạp libpython3 qua dlopen (RTLD_GLOBAL) & khởi chạy hoàn toàn trong RAM */
    const char *py_libs[] = {{
        "/usr/lib/libpython{py_ver}.so.1.0",
        "libpython{py_ver}.so.1.0",
        "/usr/lib/libpython{py_ver}.so",
        "libpython{py_ver}.so",
        "/usr/lib/x86_64-linux-gnu/libpython3.12.so.1.0",
        "libpython3.12.so.1.0",
        "/usr/lib/x86_64-linux-gnu/libpython3.11.so.1.0",
        "libpython3.11.so.1.0",
        "/usr/lib/x86_64-linux-gnu/libpython3.10.so.1.0",
        "libpython3.10.so.1.0",
        "/usr/lib/libpython3.so",
        "libpython3.so",
        NULL
    }};
    void *pyh = NULL;
    for (int i = 0; py_libs[i]; i++) {{
        pyh = dlopen(py_libs[i], RTLD_NOW | RTLD_GLOBAL);
        if (pyh) break;
    }}
    if (!pyh) _exit(78);

    fn_py_setprog p_setprog = (fn_py_setprog)dlsym(pyh, "Py_SetProgramName");
    fn_py_init    p_init    = (fn_py_init)dlsym(pyh, "Py_Initialize");
    fn_py_fin     p_fin     = (fn_py_fin)dlsym(pyh, "Py_FinalizeEx");
    fn_py_run     p_run     = (fn_py_run)dlsym(pyh, "PyRun_SimpleString");
    fn_py_addmod  p_addmod  = (fn_py_addmod)dlsym(pyh, "PyImport_AddModule");
    fn_py_moddict p_moddict = (fn_py_moddict)dlsym(pyh, "PyModule_GetDict");
    fn_py_bytes   p_bytes   = (fn_py_bytes)dlsym(pyh, "PyBytes_FromStringAndSize");
    fn_py_unicode p_unicode = (fn_py_unicode)dlsym(pyh, "PyUnicode_FromString");
    fn_py_dictset p_dictset = (fn_py_dictset)dlsym(pyh, "PyDict_SetItemString");
    fn_py_decref  p_decref  = (fn_py_decref)dlsym(pyh, "Py_DecRef");

    if (!p_init || !p_run || !p_addmod || !p_moddict || !p_bytes || !p_unicode || !p_dictset || !p_decref) _exit(78);

    if (p_setprog) p_setprog(L"/usr/bin/python3");
    p_init();

    void *m = p_addmod("__main__");
    void *d = p_moddict(m);

    void *o_a = p_bytes((const char *)ar_z, (ssize_t)ct_len);
    void *o_k = p_bytes((const char *)k_root, 32);
    void *o_m = p_bytes((const char *)mf_b, (ssize_t)sizeof(_MFE));
    void *o_s = p_bytes((const char *)sg_b, (ssize_t)sizeof(_SGE));
    void *o_r = p_unicode(root_prefix);

    p_dictset(d, "_CA", o_a); p_decref(o_a);
    p_dictset(d, "_CK", o_k); p_decref(o_k);
    p_dictset(d, "_CM", o_m); p_decref(o_m);
    p_dictset(d, "_CS", o_s); p_decref(o_s);
    p_dictset(d, "_CR", o_r); p_decref(o_r);

    _wipe(ar_z, ct_len); free(ar_z);
    _wipe(k_root, 32);
    _wipe(mf_b, sizeof(_MFE)); free(mf_b);
    _wipe(sg_b, sizeof(_SGE)); free(sg_b);

    int rc = p_run(bt_s);
    _wipe(bt_s, sizeof(_BTE)); free(bt_s);

    if (p_fin) p_fin();
    return rc == 0 ? 0 : 1;
}}
'''

    os.makedirs(os.path.dirname(os.path.abspath(out_bin_path)), exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='kh_nat_') as td:
        c_path = os.path.join(td, 'kh_core.c')
        with open(c_path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(c_src)

        cmd = [
            cc_cmd,
            '-O2',
            '-s',
            '-fvisibility=hidden',
            '-fno-ident',
            '-fno-asynchronous-unwind-tables',
            '-Wl,--gc-sections',
            '-o',
            out_bin_path,
            c_path,
            '-ldl',
        ]
        subprocess.check_call(cmd)
        if strip_cmd:
            subprocess.check_call([strip_cmd, '--strip-all', '-R', '.comment', '-R', '.note', out_bin_path])
        try:
            os.chmod(out_bin_path, 0o700)
        except Exception:
            pass
    return os.path.getsize(out_bin_path)

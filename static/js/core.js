// Core UI helpers, crypto transport, navigation & state loader
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));


const IC = {
  dash: '<rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/>',
  dev: '<rect x="2" y="4" width="20" height="14" rx="2"/><path d="M8 21h8M12 18v3"/>',
  wifi: '<path d="M5 12.55a11 11 0 0 1 14.08 0"/><path d="M1.42 9a16 16 0 0 1 21.16 0"/><path d="M8.53 16.11a6 6 0 0 1 6.95 0"/><line x1="12" y1="20" x2="12.01" y2="20"/>',
  vpn: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
  srv: '<rect x="2" y="3" width="20" height="7" rx="1.5"/><rect x="2" y="14" width="20" height="7" rx="1.5"/><line x1="6" y1="6.5" x2="6.01" y2="6.5"/><line x1="6" y1="17.5" x2="6.01" y2="17.5"/>',
  route: '<polyline points="17 1 21 5 17 9"/><path d="M3 11V9a4 4 0 0 1 4-4h14"/><polyline points="7 23 3 19 7 15"/><path d="M21 13v2a4 4 0 0 1-4 4H3"/>',
  net: '<circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
  lte: '<path d="M4 20h2v-4H4zM9 20h2v-8H9zM14 20h2v-12h-2zM19 20h2V4h-2z"/>',
  sys: '<line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/>',
  help: '<circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
  more: '<circle cx="5" cy="12" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="19" cy="12" r="1.5"/>',
  sms: '<path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"/><polyline points="22,6 12,13 2,6"/>',
  lock: '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
  refresh: '<polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>',
  edit: '<path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.12 2.12 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/>',
  clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  chart: '<line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/>',
  power: '<path d="M18.36 6.64a9 9 0 1 1-12.73 0"/><line x1="12" y1="2" x2="12" y2="12"/>',
  dl: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>'
};
const ico = (n, s = 18) => `<svg viewBox="0 0 24 24" width="${s}" height="${s}" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${IC[n] || ''}</svg>`;

let PAGES = [['dash', 'dash', 'Tổng quan'], ['clients', 'dev', 'Thiết bị'], ['wifi', 'wifi', 'Wi-Fi'], ['proxy', 'vpn', 'Proxy & VPN'], ['server', 'srv', 'Proxy Server'], ['route', 'route', 'Định tuyến'],
  ['net', 'net', 'Mạng'], ['lte', 'lte', 'Card 4G'], ['sys', 'sys', 'Hệ thống'], ['guide', 'help', 'Hướng dẫn']];
const TAB_MAIN = ['dash', 'clients', 'wifi', 'proxy'];

let S = null, page = localStorage.pg || 'dash', RT = [], H = { cpu: [], ram: [], rx: [], tx: [] }, TR = {}, dirty = false;
if (!PAGES.some(p => p[0] === page)) page = 'dash';


function setTheme(t) { document.documentElement.dataset.theme = t; localStorage.th = t; const m = document.querySelector('meta[name=theme-color]'); if (m) m.content = t == 'light' ? '#f4f6f8' : '#0c0f13'; if (page == 'dash' && typeof drawAll === 'function') drawAll(); }
function toggleTheme() { setTheme(document.documentElement.dataset.theme == 'light' ? 'dark' : 'light'); }
setTheme(localStorage.th || 'dark');


function toast(m, err) {
  const d = document.createElement('div');
  d.textContent = m;
  if (err) d.className = 'e';
  $('#toast').append(d);
  setTimeout(() => d.remove(), 3800);
}

const SEC = { sid: '', kEnc: null, kMac: null, ready: false, drift: 0, busy: null };
let CSRF_TOK = '';
const _TE = new TextEncoder(), _TD = new TextDecoder();
const _SHA_K = new Uint32Array([
  0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
  0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
  0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
  0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
  0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
  0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
  0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
  0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2
]);
function _sha256(msg) {
  const len = msg.length, bitLen = len * 8;
  const padLen = ((len + 9 + 63) >> 6) << 6;
  const buf = new Uint8Array(padLen);
  buf.set(msg); buf[len] = 0x80;
  const dv = new DataView(buf.buffer);
  dv.setUint32(padLen - 8, Math.floor(bitLen / 0x100000000), false);
  dv.setUint32(padLen - 4, bitLen >>> 0, false);
  let h0 = 0x6a09e667, h1 = 0xbb67ae85, h2 = 0x3c6ef372, h3 = 0xa54ff53a;
  let h4 = 0x510e527f, h5 = 0x9b05688c, h6 = 0x1f83d9ab, h7 = 0x5be0cd19;
  const w = new Uint32Array(64);
  for (let o = 0; o < padLen; o += 64) {
    for (let i = 0; i < 16; i++) w[i] = dv.getUint32(o + i * 4, false);
    for (let i = 16; i < 64; i++) {
      const s0 = ((w[i-15] >>> 7) | (w[i-15] << 25)) ^ ((w[i-15] >>> 18) | (w[i-15] << 14)) ^ (w[i-15] >>> 3);
      const s1 = ((w[i-2] >>> 17) | (w[i-2] << 15)) ^ ((w[i-2] >>> 19) | (w[i-2] << 13)) ^ (w[i-2] >>> 10);
      w[i] = (w[i-16] + s0 + w[i-7] + s1) >>> 0;
    }
    let a = h0, b = h1, c = h2, d = h3, e = h4, f = h5, g = h6, h = h7;
    for (let i = 0; i < 64; i++) {
      const S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
      const ch = (e & f) ^ ((~e) & g);
      const t1 = (h + S1 + ch + _SHA_K[i] + w[i]) >>> 0;
      const S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const t2 = (S0 + maj) >>> 0;
      h = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    h0 = (h0 + a) >>> 0; h1 = (h1 + b) >>> 0; h2 = (h2 + c) >>> 0; h3 = (h3 + d) >>> 0;
    h4 = (h4 + e) >>> 0; h5 = (h5 + f) >>> 0; h6 = (h6 + g) >>> 0; h7 = (h7 + h) >>> 0;
  }
  const out = new Uint8Array(32), od = new DataView(out.buffer);
  [h0, h1, h2, h3, h4, h5, h6, h7].forEach((v, i) => od.setUint32(i * 4, v, false));
  return out;
}
function _hmacSha256Hex(key, msg) {
  const k = key.length > 64 ? _sha256(key) : key;
  const ipad = new Uint8Array(64 + msg.length), opad = new Uint8Array(96);
  for (let i = 0; i < 64; i++) { const b = i < k.length ? k[i] : 0; ipad[i] = b ^ 0x36; opad[i] = b ^ 0x5c; }
  ipad.set(msg, 64);
  opad.set(_sha256(ipad), 64);
  return Array.from(_sha256(opad), x => x.toString(16).padStart(2, '0')).join('');
}
function _secRand(n) {
  const b = new Uint8Array(n);
  if (window.crypto && crypto.getRandomValues) crypto.getRandomValues(b);
  else for (let i = 0; i < n; i++) b[i] = Math.floor(Math.random() * 256);
  return b;
}
function _b64Enc(bytes) {
  let s = '';
  for (let i = 0; i < bytes.length; i += 8192) s += String.fromCharCode(...bytes.subarray(i, i + 8192));
  return btoa(s);
}
function _b64Dec(str) {
  const s = atob(str), out = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
  return out;
}
function _modPow(base, exp, mod) {
  let r = 1n, b = base % mod, e = exp;
  while (e > 0n) { if (e & 1n) r = (r * b) % mod; e >>= 1n; b = (b * b) % mod; }
  return r;
}
function _secXorStream(key, iv, data) {
  const out = new Uint8Array(data.length), inp = new Uint8Array(key.length + iv.length + 4);
  inp.set(key, 0); inp.set(iv, key.length);
  const dv = new DataView(inp.buffer);
  let ctr = 0, pos = 0;
  while (pos < data.length) {
    dv.setUint32(key.length + iv.length, ctr, false);
    const blk = _sha256(inp), take = Math.min(32, data.length - pos);
    for (let i = 0; i < take; i++) out[pos + i] = data[pos + i] ^ blk[i];
    pos += take; ctr++;
  }
  return out;
}
function _secEncrypt(obj, path) {
  const raw = _TE.encode(JSON.stringify(obj));
  const iv = _secRand(16), ivB64 = _b64Enc(iv);
  const ts = Math.floor(Date.now() / 1000) + SEC.drift;
  const nonce = Array.from(_secRand(12), x => x.toString(16).padStart(2, '0')).join('');
  const ct = _secXorStream(SEC.kEnc, iv, raw), ctB64 = _b64Enc(ct);
  const mac = _hmacSha256Hex(SEC.kMac, _TE.encode(`${ivB64}|${ts}|${nonce}|${path}|${ctB64}`));
  return { _enc: 1, sid: SEC.sid, iv: ivB64, ts, nonce, ct: ctB64, mac };
}
function _secDecrypt(j, path) {
  const exp = _hmacSha256Hex(SEC.kMac, _TE.encode(`${j.iv}|${j.ts}|${j.nonce}|${path}|${j.ct}`));
  if (exp !== j.mac) throw new Error('Gói tin phản hồi không hợp lệ');
  const raw = _secXorStream(SEC.kEnc, _b64Dec(j.iv), _b64Dec(j.ct));
  return JSON.parse(_TD.decode(raw));
}
async function secEnsure() {
  if (SEC.ready) return true;
  if (typeof BigInt === 'undefined') return false;
  if (SEC.busy) return SEC.busy;
  SEC.busy = (async () => {
    try {
      const r1 = await fetch('/api/sec/handshake', { headers: { 'X-Requested-With': 'XMLHttpRequest' } });
      const h1 = await r1.json();
      if (!h1 || !h1.ok) return false;
      if (h1.csrf) CSRF_TOK = h1.csrf;
      const p = BigInt('0x' + h1.p), g = BigInt(h1.g), B = BigInt('0x' + h1.B);
      const aHex = Array.from(_secRand(32), x => x.toString(16).padStart(2, '0')).join('');
      const a = BigInt('0x' + aHex) + 2n;
      const A = _modPow(g, a, p), shared = _modPow(B, a, p);
      const sHex = shared.toString(16);
      const r2 = await fetch('/api/sec/handshake', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
        body: JSON.stringify({ sid: h1.sid, A: A.toString(16) })
      });
      const h2 = await r2.json();
      if (!h2 || !h2.ok || !h2.ready) return false;
      if (h2.csrf) CSRF_TOK = h2.csrf;
      SEC.sid = h1.sid;
      SEC.kEnc = _sha256(_TE.encode('enc|' + sHex));
      SEC.kMac = _sha256(_TE.encode('mac|' + sHex));
      SEC.drift = (h1.ts || 0) ? (h1.ts - Math.floor(Date.now() / 1000)) : 0;
      SEC.ready = true;
      return true;
    } catch (e) {
      return false;
    } finally {
      SEC.busy = null;
    }
  })();
  return SEC.busy;
}
async function call(u, b, _retry) {
  if ($('#login').style.display === 'grid' && !/^\/api\/(me|login|forgot|setup\/|sec\/)/.test(u)) throw 0;
  const useEnc = !!b && /^\/api\/(login|forgot|do)$/.test(u);
  if (useEnc) await secEnsure();
  const hdrs = { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' };
  if (CSRF_TOK) hdrs['X-CSRF-Token'] = CSRF_TOK;
  let bodyObj = b;
  if (useEnc && SEC.ready) {
    hdrs['X-Enc'] = '1';
    hdrs['X-Sec-Sid'] = SEC.sid;
    bodyObj = _secEncrypt(b, u);
  }
  const r = await fetch(u, {
    method: b ? 'POST' : 'GET',
    headers: hdrs,
    body: bodyObj ? JSON.stringify(bodyObj) : undefined
  });
  let j;
  try { j = await r.json(); } catch (e) { j = { ok: false, error: 'Máy chủ trả về dữ liệu lỗi (' + r.status + ')' }; }
  if (j && j.csrf) CSRF_TOK = j.csrf;
  if (j && j._enc === 1 && SEC.ready) {
    try { j = _secDecrypt(j, u); } catch (e) { j = { ok: false, error: 'Lỗi xác thực gói tin mã hóa' }; }
  }
  if (r.status === 400 && useEnc && !_retry && j && /Phiên mã hóa|hết hạn|lệch giờ/i.test(j.error || '')) {
    SEC.ready = false;
    return call(u, b, true);
  }
  if (u !== '/api/login' && ((r.status === 401 && j.error === 'auth') || (r.status === 403 && j.error === 'license'))) { SEC.ready = false; showLogin(); loginScreen(); throw 0; }
  return j;
}
async function go(a, d = {}, { ask, reload = true } = {}) {
  if (ask && !confirm(ask)) return;
  try {
    const r = await call('/api/do', { a, ...d });
    if (r.msg || r.error) toast(r.msg || r.error, !r.ok);
    if (r.ok && reload) { dirty = false; await load(); }
    return r;
  } catch (e) {}
}
const val = id => { const e = document.getElementById(id); return e ? (e.type === 'checkbox' ? e.checked : e.value) : ''; };
function modal(h) { $('#mbody').innerHTML = h; $('#modal').classList.add('on'); }
function closeModal() { $('#modal').classList.remove('on'); }

async function logout() { await call('/api/logout', {}); location.reload(); }

function nav() {
  $('#nav').innerHTML = PAGES.map(p => `<a class="${p[0] === page ? 'on' : ''}" onclick="setPage('${p[0]}')">${ico(p[1])}${p[2]}</a>`).join('');
  const main = PAGES.filter(p => TAB_MAIN.includes(p[0])), moreOn = !TAB_MAIN.includes(page);
  $('#tabs').innerHTML = main.map(p => `<a class="${p[0] === page ? 'on' : ''}" onclick="setPage('${p[0]}')">${ico(p[1], 22)}<span>${p[2].replace(' & VPN', '')}</span></a>`).join('')
    + `<a class="${moreOn ? 'on' : ''}" onclick="openSheet()">${ico('more', 22)}<span>Thêm</span></a>`;
  $('#sheet-grid').innerHTML = PAGES.filter(p => !TAB_MAIN.includes(p[0])).map(p => `<a class="${p[0] === page ? 'on' : ''}" onclick="setPage('${p[0]}')">${ico(p[1], 26)}${p[2]}</a>`).join('');
  $('#title').textContent = PAGES.find(p => p[0] === page)[2];
}
function openSheet() { $('#sheet').classList.add('on'); }
function closeSheet() { $('#sheet').classList.remove('on'); }
function setPage(p) { page = p; localStorage.pg = p; dirty = false; closeSheet(); nav(); render(); scrollTo(0, 0); }

function updLtePills(ld) {
  const lp = $('#ltepill'), sp = $('#smspill');
  if (!lp || !sp) return;
  if (!ld || (!ld.present && !ld.dw5821e_conflict && !ld.sms_total)) {
    lp.style.display = 'none';
    sp.style.display = 'none';
    return;
  }
  if (ld.present || ld.dw5821e_conflict) {
    lp.style.display = 'inline-flex';
    const b = ld.bars || 0;
    const bHtml = typeof bars === 'function' ? bars(b) : '';
    if (ld.dw5821e_conflict) {
      lp.className = 'pill dn';
      lp.innerHTML = 'Card DW5821e: Gỡ usb-modeswitch';
    } else {
      lp.className = 'pill ' + (ld.up ? 'up' : (b > 0 ? '' : 'dn'));
      const txt = [ld.net_type || '4G', ld.operator || '', ld.rsrp != null ? ld.rsrp + 'dBm' : (b + '/5')].filter(Boolean).join(' · ');
      lp.innerHTML = `${bHtml}${esc(txt)}`;
    }
  } else {
    lp.style.display = 'none';
  }
  if (ld.sms_unread > 0 || ld.sms_total > 0 || ld.present) {
    sp.style.display = 'inline-flex';
    if (ld.sms_unread > 0) {
      sp.className = 'pill warn';
      sp.innerHTML = `${ico('sms', 13)} ${ld.sms_unread} tin mới`;
    } else {
      sp.className = 'pill';
      sp.innerHTML = ld.sms_total ? `${ico('sms', 13)} ${ld.sms_total} SMS` : `${ico('sms', 13)} SMS`;
    }
  } else {
    sp.style.display = 'none';
  }
}

async function load() {
  S = await call('/api/state');
  nav();
  const s = S.sys, pl = $('#wanpill');
  pl.className = 'pill ' + (s.wan_up ? 'up' : 'dn');
  pl.textContent = s.wan_up ? (s.wan_name == 'wwan' ? 'WAN 4G ' : 'WAN ') + s.wan_ip : 'WAN offline';
  const xp = $('#xrpill'); xp.className = 'pill xr ' + (S.xray ? 'up' : ''); xp.textContent = 'Proxy ' + (S.xray ? 'ON' : 'OFF');
  const bv = $('#brand-ver'); if (bv && S.ver) bv.textContent = 'Khanh Router OS v' + S.ver;
  const up = $('#updpill'); if (up) { up.style.display = S.upd_av ? '' : 'none'; up.textContent = 'Có bản mới ' + (S.upd_latest || ''); }
  updLtePills(S.lte_dash);
  if (!dirty) render(); 
  
  if (S.setup_done === false && !SU.shown) { SU.shown = true; setupOpen(); }
}
function render() {
  if (!S) return;
  $('#view').innerHTML = ({ dash: vDash, clients: vClients, wifi: vWifi, proxy: vProxy, server: vServer, route: vRoute, net: vNet, lte: vLte, sys: vSys, guide: vGuide })[page]();
  if (page == 'dash') drawAll();
  if (page == 'server') psrvLoad();
  if (page == 'lte') lteInit();
  if (page == 'sys') updLoad();
  if (page == 'wifi') stnLoad();
  if (page == 'clients') { loadUsage(); updTraffic(); const v = $('#view'); v.oninput = v.onchange = e => { if (e && e.target && (e.target.id === 'c_filt' || e.target.id === 'c_mode')) return; dirty = true; }; }
  if (page == 'dash') updTop();
  if (page == 'wifi') {
    let wanHtml = '';
    if (S.wifi_wan) {
      const ww = S.wifi_wan;
      wanHtml = `
        <div class="item px" style="margin-bottom:14px; border-color:var(--sig); background:var(--card)">
          <div class="ih" style="justify-content:space-between">
            <b>Đang thu sóng: <span style="color:var(--sig)">${esc(ww.ssid)}</span></b> 
            ${ww.disabled ? '<span class="tag r">Đã tắt</span>' : '<span class="tag g">Đang chạy</span>'}
          </div>
          <div class="row acts" style="margin-top:8px">
            <button class="btn s b n" onclick="wanEditOpen()">Sửa</button>
            <button class="btn s g n" onclick="go('wifi_wan_toggle', {id: '${esc(ww.id)}', on: ${ww.disabled ? 'true' : 'false'}})">${ww.disabled ? 'Bật lại' : 'Tắt tạm thời'}</button>
            <button class="btn s r n" onclick="go('wifi_wan_del', {}, {ask: 'Bạn có chắc muốn xóa kết nối WAN ảo này?'})">Xóa kết nối</button>
          </div>
        </div>
      `;
    }

    $('#view').insertAdjacentHTML('beforeend', `
      <div class="card" style="margin-top:16px">
        <h2>Thu sóng Wi-Fi làm WAN ảo (Repeater)</h2>
        <p class="hint" style="margin-top:0">Kết nối vào mạng Wi-Fi khác để lấy Internet (tự động đồng bộ Kênh).</p>
        ${wanHtml}
        <div class="row">
          <select id="w_scan_band"><option value="2g">Băng tần 2.4 GHz</option><option value="5g">Băng tần 5 GHz</option></select>
          <button class="btn n" onclick="scanWifiWan()">Quét Wi-Fi</button>
        </div>
        <div id="w_scan_res" style="margin-top:12px"></div>
      </div>
    `);
  }
}


const subnetOf = ip => ip.substring(0, ip.lastIndexOf('.'));
const ipKey = ip => 'tf-' + String(ip).replace(/\./g, '_');
const bytes = b => { b = +b || 0; const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0; while (b >= 1024 && i < 4) { b /= 1024; i++ } return b.toFixed(i ? 1 : 0) + ' ' + u[i] };
const dur = s => { const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60); return (d ? d + 'd ' : '') + h + 'h ' + m + 'm' };
const ts2str = ts => { if (!ts) return 'Chưa rõ'; return new Date(ts * 1000).toLocaleString('vi-VN', { hour12: false }) };
const DAYS = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN'];


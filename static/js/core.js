// Core UI helpers, crypto transport, navigation & state loader
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));


const IC = {
  help: 'M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1 17h-2v-2h2v2zm2.07-7.75l-.9.92C13.45 12.9 13 13.5 13 15h-2v-.5c0-1.1.45-2.1 1.17-2.83l1.24-1.26c.37-.36.59-.86.59-1.41 0-1.1-.9-2-2-2s-2 .9-2 2H8c0-2.21 1.79-4 4-4s4 1.79 4 4c0 .88-.36 1.68-.93 2.25z',
  dash: 'M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z',
  dev: 'M20 18c1.1 0 1.99-.9 1.99-2L22 6c0-1.1-.9-2-2-2H4c-1.1 0-2 .9-2 2v10c0 1.1.9 2 2 2H0v2h24v-2h-4zM4 6h16v10H4V6z',
  wifi: 'M1 9l2 2c4.97-4.97 13.03-4.97 18 0l2-2C16.93 2.93 7.08 2.93 1 9zm8 8l3 3 3-3c-1.65-1.66-4.34-1.66-6 0zm-4-4l2 2c2.76-2.76 7.24-2.76 10 0l2-2C15.14 9.14 8.87 9.14 5 13z',
  vpn: 'M12 1L3 5v6c0 5.55 3.84 10.74 9 12 5.16-1.26 9-6.45 9-12V5l-9-4zm0 10.99h7c-.53 4.12-3.28 7.79-7 8.94V12H5V6.3l7-3.11v8.8z',
  route: 'M6.99 11L3 15l3.99 4v-3H14v-2H6.99v-3zM21 9l-3.99-4v3H10v2h7.01v3L21 9z',
  net: 'M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm-1 17.93c-3.95-.49-7-3.85-7-7.93 0-.62.08-1.21.21-1.79L9 15v1c0 1.1.9 2 2 2v1.93zm6.9-2.54c-.26-.81-1-1.39-1.9-1.39h-1v-3c0-.55-.45-1-1-1H8v-2h2c.55 0 1-.45 1-1V7h2c1.1 0 2-.9 2-2v-.41c2.93 1.19 5 4.06 5 7.41 0 2.08-.8 3.97-2.1 5.39z',
  lte: 'M17 4h3v16h-3V4zM5 14h3v6H5v-6zm6-5h3v11h-3V9z',
  sys: 'M3 17v2h6v-2H3zM3 5v2h10V5H3zm10 16v-2h8v-2h-8v-2h-2v6h2zM7 9v2H3v2h4v2h2V9H7zm14 4v-2H11v2h10zm-6-4h2V7h4V5h-4V3h-2v6z',
  more: 'M6 10c-1.1 0-2 .9-2 2s.9 2 2 2 2-.9 2-2-.9-2-2-2zm12 0c-1.1 0-2 .9-2 2s.9 2 2 2 2-.9 2-2-.9-2-2-2zm-6 0c-1.1 0-2 .9-2 2s.9 2 2 2 2-.9 2-2-.9-2-2-2z'
};
const ico = (n, s = 20) => `<svg viewBox="0 0 24 24" width="${s}" height="${s}" fill="currentColor"><path d="${IC[n]}"/></svg>`;

let PAGES = [['dash', 'dash', 'Tổng quan'], ['clients', 'dev', 'Thiết bị'], ['wifi', 'wifi', 'Wi-Fi'], ['proxy', 'vpn', 'Proxy & VPN'], ['route', 'route', 'Định tuyến'],
  ['net', 'net', 'Mạng'], ['lte', 'lte', 'Card 4G'], ['sys', 'sys', 'Hệ thống'], ['guide', 'help', 'Hướng dẫn']];
const TAB_MAIN = ['dash', 'clients', 'wifi', 'proxy'];

let S = null, page = localStorage.pg || 'dash', RT = [], H = { cpu: [], ram: [], rx: [], tx: [] }, TR = {}, dirty = false;
if (!PAGES.some(p => p[0] === page)) page = 'dash';


function setTheme(t) { document.documentElement.dataset.theme = t; localStorage.th = t; const m = document.querySelector('meta[name=theme-color]'); if (m) m.content = t == 'light' ? '#eef4f1' : '#080d0c'; if (page == 'dash' && typeof drawAll === 'function') drawAll(); }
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
      sp.className = 'pill up';
      sp.style.borderColor = '#ffb54788';
      sp.style.color = 'var(--amb)';
      sp.textContent = `✉ ${ld.sms_unread} tin mới`;
    } else {
      sp.className = 'pill';
      sp.style.borderColor = '';
      sp.style.color = '';
      sp.textContent = ld.sms_total ? `✉ ${ld.sms_total} SMS` : '✉ SMS';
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
  const xp = $('#xrpill'); xp.className = 'pill xr ' + (S.xray ? 'up' : ''); xp.textContent = 'Xray ' + (S.xray ? 'ON' : 'OFF');
  const bv = $('#brand-ver'); if (bv && S.ver) bv.textContent = 'OS v' + S.ver + ' · OpenWrt';
  const up = $('#updpill'); if (up) { up.style.display = S.upd_av ? '' : 'none'; up.textContent = 'Có bản mới ' + (S.upd_latest || ''); }
  updLtePills(S.lte_dash);
  if (!dirty) render(); 
  
  if (S.setup_done === false && !SU.shown) { SU.shown = true; setupOpen(); }
}
function render() {
  if (!S) return;
  $('#view').innerHTML = ({ dash: vDash, clients: vClients, wifi: vWifi, proxy: vProxy, route: vRoute, net: vNet, lte: vLte, sys: vSys, guide: vGuide })[page]();
  if (page == 'dash') drawAll();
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


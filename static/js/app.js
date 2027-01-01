// KHANH 4G Router OS — Core UI, Dashboard (matching reference layout), Auth & First-Run Guide

const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const val = id => { const e = document.getElementById(id); return e ? (e.type === 'checkbox' ? e.checked : e.value) : ''; };

const IC = {
  home: '<path d="M3 9.5L12 3l9 6.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1V9.5z"/>',
  lte: '<path d="M4 20h2.5v-4H4zM9 20h2.5v-8H9zM14 20h2.5v-12H14zM19 20h2.5V4H19z"/>',
  vpn: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
  lan: '<circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
  wifi: '<path d="M5 12.55a11 11 0 0 1 14.08 0"/><path d="M1.42 9a16 16 0 0 1 21.16 0"/><path d="M8.53 16.11a6 6 0 0 1 6.95 0"/><line x1="12" y1="20" x2="12.01" y2="20"/>',
  sys: '<rect x="3" y="4" width="18" height="16" rx="2"/><line x1="7" y1="9" x2="17" y2="9"/><line x1="7" y1="13" x2="17" y2="13"/><line x1="7" y1="17" x2="12" y2="17"/>',
  info: '<circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/>',
  sms: '<path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"/><polyline points="22,6 12,13 2,6"/>',
  usb: '<path d="M12 2v15m0-15l-3 3m3-3l3 3"/><circle cx="7" cy="11" r="1.5"/><rect x="15.5" y="9.5" width="3" height="3"/><circle cx="12" cy="19" r="2"/>',
  cable: '<rect x="6" y="3" width="12" height="8" rx="1.5"/><path d="M9 11v4m6-4v4M12 15v6"/>',
  refresh: '<polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>',
  power: '<path d="M18.36 6.64a9 9 0 1 1-12.73 0"/><line x1="12" y1="2" x2="12" y2="12"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
  pc: '<rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/>',
  phone: '<rect x="5" y="2" width="14" height="20" rx="2"/><line x1="12" y1="18" x2="12.01" y2="18"/>',
  copy: '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  check: '<polyline points="20 6 9 17 4 12"/>',
  bolt: '<polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>',
  chart: '<line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/>',
  router: '<rect x="2" y="14" width="20" height="7" rx="2"/><line x1="6" y1="17.5" x2="6.01" y2="17.5"/><line x1="10" y1="17.5" x2="10.01" y2="17.5"/><path d="M12 14V8"/><path d="M8.5 6.5a5 5 0 0 1 7 0"/>',
  activity: '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
  dl: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>'
};

const CONN_MODE_OPTS = [
  ['auto', 'Tự động (Ưu tiên 4G/USB · dự phòng dây WAN)'],
  ['card4g', 'Chỉ dùng Card 4G / 5G (khóa dây WAN)'],
  ['usb4g', 'Chỉ dùng USB 4G (khóa dây WAN)'],
  ['usb_tether', 'Chỉ dùng USB Tethering (khóa dây WAN)'],
  ['dhcp', 'Chỉ dùng Cáp WAN DHCP (khóa 4G/USB)'],
  ['pppoe', 'Chỉ dùng Cáp WAN PPPoE (khóa 4G/USB)']
];
const CONN_MODE_SHORT = {
  auto: 'Tự động',
  card4g: 'Card 4G / 5G',
  usb4g: 'USB 4G',
  usb_tether: 'USB Tethering',
  dhcp: 'WAN DHCP',
  pppoe: 'WAN PPPoE'
};
const ico = (n, s = 18) => `<svg viewBox="0 0 24 24" width="${s}" height="${s}" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${IC[n] || ''}</svg>`;

const PAGES = [
  ['home', 'home', 'Trang chủ'],
  ['wan', 'lte', '4G / Internet'],
  ['vpn', 'vpn', 'VPN'],
  ['lan', 'lan', 'Mạng nội bộ (LAN)'],
  ['wifi', 'wifi', 'Wi-Fi'],
  ['ping', 'activity', 'Kiểm tra Ping'],
  ['sys', 'sys', 'Hệ thống'],
  ['about', 'info', 'Thông tin']
];
const MOB_PAGES = ['home', 'wan', 'vpn', 'ping', 'sys', 'about'];

let S = null;
let RT = null;
let CSRF_TOK = '';
let HOME_VPN_PING = { busy: false, res: null };
let DEV_SPLASH_TIMERS = [];
let PENDING_DEV_SPLASH = false;
let LAST_CLICKED_BTN = null;
const BUSY_ACTIONS = new Set();
let page = localStorage.kh_pg || 'home';

document.addEventListener('click', ev => {
  const b = ev.target && ev.target.closest ? ev.target.closest('button') : null;
  if (b) LAST_CLICKED_BTN = b;
}, true);

function lockBtn(btn, loadingText) {
  if (!btn || btn.nodeType !== 1) return { blocked: false, release: () => {} };
  if (btn.dataset.busy === '1' || btn.disabled) return { blocked: true, release: () => {} };
  const origHtml = btn.innerHTML;
  btn.dataset.busy = '1';
  btn.disabled = true;
  btn.classList.add('is-loading');
  if (loadingText) {
    btn.innerHTML = `<span class="spin" aria-hidden="true"></span><span>${esc(loadingText)}</span>`;
  } else {
    btn.insertAdjacentHTML('afterbegin', '<span class="spin" aria-hidden="true"></span>');
  }
  return {
    blocked: false,
    release: () => {
      if (btn && btn.isConnected) {
        btn.innerHTML = origHtml;
        btn.classList.remove('is-loading');
        delete btn.dataset.busy;
        btn.disabled = false;
      }
    }
  };
}
if (!PAGES.some(p => p[0] === page)) page = 'home';
let guideShownOnce = false;
const HIST = { cpu: [12, 18, 15, 22, 19, 16, 20, 17, 14, 18], net: [120, 260, 190, 410, 320, 480, 360, 520, 440, 390] };

function toast(m, err) {
  const d = document.createElement('div');
  d.textContent = m;
  if (err) d.className = 'e';
  $('#toast').append(d);
  setTimeout(() => d.remove(), 3500);
}

function togglePw(id, btn) {
  const i = $('#' + id);
  if (!i) return;
  const show = i.type === 'password';
  i.type = show ? 'text' : 'password';
  btn.textContent = show ? 'Ẩn' : 'Hiện';
}

function copyText(txt, label) {
  if (!txt) return;
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(txt).then(() => toast('Đã sao chép ' + (label || txt))).catch(() => prompt(label || 'Sao chép:', txt));
  } else {
    prompt(label || 'Sao chép:', txt);
  }
}

let MODAL_LOCKED = false;
function modal(h, locked = false) {
  MODAL_LOCKED = !!locked;
  $('#mbody').innerHTML = h;
  $('#modal').classList.add('on');
}
function clearDevSplashTimers() {
  while (DEV_SPLASH_TIMERS.length) clearTimeout(DEV_SPLASH_TIMERS.pop());
}
function closeModal(force = false) {
  if (MODAL_LOCKED && !force) return;
  MODAL_LOCKED = false;
  clearDevSplashTimers();
  $('#modal').classList.remove('on');
}

const bytes = b => { b = +b || 0; const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0; while (b >= 1024 && i < 4) { b /= 1024; i++; } return b.toFixed(i ? 1 : 0) + ' ' + u[i]; };
const speedMbps = bps => { bps = +bps || 0; const mbps = (bps * 8) / 1e6; return mbps >= 0.1 ? mbps.toFixed(1) + ' Mbps' : (bps >= 1024 ? (bps / 1024).toFixed(0) + ' KB/s' : '0.0 Mbps'); };
const durLong = s => { s = Math.max(0, Math.floor(+s || 0)); const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60), sc = s % 60; const pad = n => String(n).padStart(2, '0'); return `${d} ngày ${pad(h)}:${pad(m)}:${pad(sc)}`; };
const durClock = s => { s = Math.max(0, Math.floor(+s || 0)); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), sc = s % 60; const pad = n => String(n).padStart(2, '0'); return `${pad(h)}:${pad(m)}:${pad(sc)}`; };
const ts2str = ts => { if (!ts) return 'Chưa cập nhật'; return new Date(ts * 1000).toLocaleString('vi-VN', { hour12: false }); };
const bars = n => `<span class="bars">${[4, 7, 10, 12, 15].map((h, i) => `<i style="height:${h}px" class="${i < (n || 0) ? 'on' : ''}"></i>`).join('')}</span>`;

async function call(u, body) {
  const hdrs = { 'X-Requested-With': 'XMLHttpRequest' };
  if (body) hdrs['Content-Type'] = 'application/json';
  if (CSRF_TOK) hdrs['X-CSRF-Token'] = CSRF_TOK;
  const r = await fetch(u, {
    method: body ? 'POST' : 'GET',
    headers: hdrs,
    body: body ? JSON.stringify(body) : undefined
  });
  let j = {};
  try { j = await r.json(); } catch (e) { j = { ok: false, error: 'Lỗi phản hồi máy chủ (' + r.status + ')' }; }
  if (j && j.csrf) CSRF_TOK = j.csrf;
  if (r.status === 401 && u !== '/api/login') { showLogin(); throw 0; }
  return j;
}

async function go(a, d = {}, { ask, reload = true, btn, loadingText } = {}) {
  const triggerBtn = btn || LAST_CLICKED_BTN;
  LAST_CLICKED_BTN = null;
  if (BUSY_ACTIONS.has(a)) return;
  if (ask && !confirm(ask)) return;
  const lk = lockBtn(triggerBtn, loadingText);
  if (lk.blocked) return;
  BUSY_ACTIONS.add(a);
  try {
    const r = await call('/api/do', { a, ...d });
    if (r.msg || r.error) toast(r.msg || r.error, !r.ok);
    if (r.ok && reload) await load();
    return r;
  } catch (e) {
  } finally {
    BUSY_ACTIONS.delete(a);
    lk.release();
  }
}

function showLogin() {
  $('#login').style.display = 'grid';
  setTimeout(() => { const p = $('#lpw'); if (p) p.focus(); }, 60);
}

async function checkMe() {
  try {
    const m = await call('/api/me?ts=' + Math.floor(Date.now() / 1000));
    if (m.time && $('#lclock')) $('#lclock').textContent = m.time;
    if (m.ok) { $('#login').style.display = 'none'; await load(); }
    else { if (m.user && $('#luser')) $('#luser').value = m.user; showLogin(); }
  } catch (e) { showLogin(); }
}

async function doLogin(e) {
  e.preventDefault();
  const errEl = $('#lerr'); errEl.style.display = 'none';
  const btn = $('#lbtn');
  const lk = lockBtn(btn, 'Đang đăng nhập…');
  if (lk.blocked) return false;
  try {
    const r = await call('/api/login', { user: $('#luser').value, password: $('#lpw').value, ts: Math.floor(Date.now() / 1000) });
    if (r.ok) {
      PENDING_DEV_SPLASH = true;
      $('#login').style.display = 'none';
      $('#lpw').value = '';
      await load();
    } else { errEl.textContent = r.error || 'Sai thông tin đăng nhập'; errEl.style.display = 'block'; }
  } catch (ex) { errEl.textContent = 'Không kết nối được bộ định tuyến'; errEl.style.display = 'block'; }
  finally { lk.release(); }
  return false;
}

function openDevSplash5s() {
  clearDevSplashTimers();
  modal(`
    <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:6px">
      <h2 style="margin:0">KHANH 4G Router OS v${esc((S && S.ver) || '15.7.0')}</h2>
      <span class="tag b mono" id="dev-sp-cnt">Vui lòng chờ 5s</span>
    </div>
    <p class="hint" style="margin:0 0 10px">Cảm ơn bạn đã sử dụng phần mềm! Nếu thấy hữu ích, hãy quét mã QR ủng hộ tác giả một ly cà phê để tiếp tục phát triển các bản cập nhật mới.</p>
    <div class="tbl" style="margin-bottom:10px"><table>
      <tr><td class="mute">Nhà phát triển</td><td><b>Văn Khánh</b></td></tr>
      <tr><td class="mute">Facebook</td><td><a href="https://www.facebook.com/vankhanhdigital/" target="_blank">facebook.com/vankhanhdigital</a></td></tr>
      <tr><td class="mute">Zalo / Hỗ trợ</td><td class="mono"><b>0325456250</b></td></tr>
    </table></div>
    <div class="donate-box" style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;justify-content:center">
      <div style="background:#fff;padding:6px;border-radius:10px;border:1px solid #dbe4f0;line-height:0">
        <img src="/static/img/bank_qr.jpg" alt="QR Ngân hàng MB Bank" style="width:142px;height:142px;display:block;border-radius:6px">
      </div>
      <div style="flex:1;min-width:170px;text-align:left">
        <div class="mute" style="font-size:12px;font-weight:600">Ủng hộ phát triển — MB Bank</div>
        <div class="donate-stk" style="margin:4px 0">0325456250</div>
        <div style="font-size:13px;margin-bottom:10px">Chủ tài khoản: <b>VĂN KHÁNH</b></div>
        <div class="row" style="gap:8px">
          <button class="btn s n" onclick="copyText('0325456250','STK MB Bank 0325456250')">${ico('copy', 13)} Sao chép STK</button>
          <a class="btn s b n" href="https://zalo.me/0325456250" target="_blank">Nhắn Zalo</a>
        </div>
      </div>
    </div>
    <div class="dev-splash-bar"><div class="dev-splash-fill"></div></div>
  `, true);
  [4, 3, 2, 1].forEach((sec, idx) => {
    DEV_SPLASH_TIMERS.push(setTimeout(() => {
      const e = $('#dev-sp-cnt');
      if (e) e.textContent = `Vui lòng chờ ${sec}s`;
    }, (idx + 1) * 1000));
  });
  DEV_SPLASH_TIMERS.push(setTimeout(() => closeDevSplash(true), 5000));
}

function closeDevSplash(force = false) {
  if (!force && MODAL_LOCKED) return;
  closeModal(true);
  if (S && !S.first_run_done && !guideShownOnce) {
    guideShownOnce = true;
    openGuideModal();
  }
}

async function doLogout() { await call('/api/logout', {}).catch(() => {}); location.reload(); }

function nav() {
  $('#nav').innerHTML = PAGES.map(p => `<a class="${p[0] === page ? 'on' : ''}" onclick="setPage('${p[0]}')">${ico(p[1], 18)}<span>${p[2]}</span></a>`).join('');
  $('#tabs').innerHTML = PAGES.filter(p => MOB_PAGES.includes(p[0])).map(p => `<a class="${p[0] === page ? 'on' : ''}" onclick="setPage('${p[0]}')">${ico(p[1], 19)}<span>${p[2].replace(' / Internet', '').replace('Trang chủ', 'Chủ')}</span></a>`).join('');
  $('#title').textContent = (PAGES.find(p => p[0] === page) || PAGES[0])[2];
}

function setPage(p) {
  page = p;
  localStorage.kh_pg = p;
  nav();
  render();
  scrollTo(0, 0);
}

function openSmsTab() {
  WAN_UI.mode = 'card4g';
  LTE.tab = 'sms';
  setPage('wan');
  if (!LTE.smsBusy) lteSmsLoad();
}

function openOtaPage() {
  setPage('sys');
}

function updHeader() {
  if (!S) return;
  const w = S.wan || {}, ld = S.lte_dash || {}, ota = S.ota || {};
  const online = !!w.up || !!ld.up;
  const hp = $('#health-pill');
  if (hp) {
    hp.className = 'status-pill ' + (online ? 'ok' : 'warn');
    hp.innerHTML = `<span class="sdot"></span>${online ? 'Hoạt động bình thường' : 'Chưa có kết nối Internet'}`;
  }
  const ct = $('#top-clock-txt');
  if (ct && S.time) ct.textContent = (S.time.now || '').replace(' · ', '  ').replace(' (GMT+7)', '');

  const op = $('#otapill');
  if (op) {
    if (ota.has_update && ota.latest_ver) {
      op.style.display = 'inline-flex';
      op.innerHTML = `${ico('dl', 13)} Có bản mới v${esc(ota.latest_ver)}`;
    } else if (ota.busy && (ota.status === 'downloading' || ota.status === 'verifying' || ota.status === 'flashing')) {
      op.style.display = 'inline-flex';
      op.innerHTML = `<span class="spin" aria-hidden="true"></span> Đang cập nhật…`;
    } else {
      op.style.display = 'none';
    }
  }

  const sp = $('#smspill');
  if (sp) {
    if (ld.sms_unread > 0 || ld.sms_total > 0) {
      sp.style.display = 'inline-flex';
      sp.className = 'status-pill ' + (ld.sms_unread > 0 ? 'warn' : '');
      sp.innerHTML = `${ico('sms', 13)} ${ld.sms_unread > 0 ? ld.sms_unread + ' SMS mới' : ld.sms_total + ' SMS'}`;
    } else {
      sp.style.display = 'none';
    }
  }
}

function openGuideModal() {
  const isFirst = S && !S.first_run_done;
  const lanIp = (S && S.lan && S.lan.ip) || '192.168.5.1';
  modal(`
    <h2>Hướng dẫn nhanh KHANH 4G Router</h2>
    <p class="hint" style="margin:0 0 12px">Hệ điều hành siêu nhẹ chuyên dụng cho <b>Card 4G / USB 4G</b> và <b>VPN toàn hệ thống</b> (Chặn DNS Leak &amp; Chống lộ IP gốc). Thời gian luôn tự đồng bộ <b>GMT+7</b> kể cả khi SIM 4G không có data.</p>
    <div class="onb-grid">
      <div class="onb-kv"><small>Địa chỉ quản trị</small><b>http://${esc(lanIp)}</b></div>
      <div class="onb-kv"><small>Tên Wi-Fi phát</small><b>Van Khanh (Không mật khẩu)</b></div>
      <div class="onb-kv"><small>Múi giờ hệ thống</small><b>GMT+7 (Tự động)</b></div>
    </div>
    <ol class="onb-steps">
      <li><span class="onb-num">1</span><div><b>Chọn phương thức đầu vào Internet:</b> Vào mục <b>4G / Internet</b> để chủ động chọn <b>Card 4G</b>, <b>USB 4G</b>, <b>WAN DHCP</b> hoặc <b>WAN PPPoE</b>.</div></li>
      <li><span class="onb-num">2</span><div><b>Thêm &amp; Bật VPN toàn hệ thống:</b> Vào mục <b>VPN</b> thêm <b>Link Sub VPN</b> hoặc dán link <span class="mono">vless://</span> / <span class="mono">vmess://</span>, bấm Test ping trực tiếp rồi bật <b>VPN toàn hệ thống</b>.</div></li>
      <li><span class="onb-num">3</span><div><b>Tùy chỉnh Wi-Fi &amp; Bảo mật:</b> Đổi tên Wi-Fi tại mục <b>Wi-Fi</b> và quản lý mật khẩu đăng nhập tại mục <b>Hệ thống</b>.</div></li>
    </ol>
    <div class="row">
      <button class="btn n" onclick="finishGuide()">${isFirst ? 'Bắt đầu sử dụng' : 'Đã hiểu'}</button>
      <button class="btn g n" onclick="finishGuide();setPage('wan')">Cài đặt 4G / Internet</button>
      <button class="btn g n" onclick="finishGuide();setPage('vpn')">Cài đặt VPN</button>
    </div>
  `);
}

async function finishGuide() {
  closeModal();
  if (S && !S.first_run_done) {
    S.first_run_done = true;
    await call('/api/do', { a: 'first_run_done' }).catch(() => {});
  }
}

async function load() {
  S = await call('/api/state');
  if (S && S.wan && S.wan.mode && typeof WAN_UI !== 'undefined' && !WAN_UI.userPicked) {
    WAN_UI.mode = (S.wan.mode === 'auto' ? (S.wan.actual_kind === 'dhcp' || S.wan.actual_kind === 'pppoe' ? S.wan.actual_kind : 'card4g') : S.wan.mode);
  }
  nav();
  updHeader();
  render();
  if (PENDING_DEV_SPLASH) {
    PENDING_DEV_SPLASH = false;
    openDevSplash5s();
  } else if (!S.first_run_done && !guideShownOnce) {
    guideShownOnce = true;
    openGuideModal();
  }
}

function render() {
  if (!S) return;
  const views = { home: vHome, wan: vWanLte, vpn: vVpn, lan: vLan, wifi: vWifi, ping: vPing, sys: vSys, about: vAbout };
  $('#view').innerHTML = (views[page] || vHome)();
  if (page === 'home') drawHomeCharts();
  if (page === 'wan' && (WAN_UI.mode === 'card4g' || WAN_UI.mode === 'usb4g' || WAN_UI.mode === 'usb_tether')) lteInit();
}

// ---- Sparkline charts for Homepage (Traffic Wave + CPU Wave) ----
function drawWave(id, data, stroke, fillTop, maxVal) {
  const c = document.getElementById(id);
  if (!c || !data || data.length < 2) return;
  const dpr = devicePixelRatio || 1;
  const w = c.clientWidth || 260, h = c.clientHeight || 76;
  c.width = w * dpr; c.height = h * dpr;
  const ctx = c.getContext('2d');
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, w, h);

  const mx = maxVal || Math.max(10, ...data) * 1.15;
  const pts = data.map((v, i) => [
    (i / (data.length - 1)) * w,
    h - 6 - Math.min(1, v / mx) * (h - 14)
  ]);

  ctx.beginPath();
  ctx.moveTo(pts[0][0], pts[0][1]);
  for (let i = 1; i < pts.length; i++) {
    const cx = (pts[i - 1][0] + pts[i][0]) / 2;
    ctx.quadraticCurveTo(pts[i - 1][0], pts[i - 1][1], cx, (pts[i - 1][1] + pts[i][1]) / 2);
  }
  ctx.lineTo(pts[pts.length - 1][0], pts[pts.length - 1][1]);
  ctx.strokeStyle = stroke;
  ctx.lineWidth = 2.2;
  ctx.stroke();

  ctx.lineTo(w, h);
  ctx.lineTo(0, h);
  ctx.closePath();
  const grad = ctx.createLinearGradient(0, 0, 0, h);
  grad.addColorStop(0, fillTop);
  grad.addColorStop(1, 'rgba(255,255,255,0)');
  ctx.fillStyle = grad;
  ctx.fill();
}

function drawHomeCharts() {
  drawWave('ch-net', HIST.net, '#1677ff', 'rgba(22,119,255,0.22)');
  drawWave('ch-cpu', HIST.cpu, '#16a34a', 'rgba(22,163,74,0.20)', 100);
}

// ---- TRANG CHỦ (Hero + Sơ đồ giao diện realtime + Thống kê) ----
function renderHomePingBox(activeVpn) {
  const st = HOME_VPN_PING;
  if (st.busy) {
    return `<div class="vpn-ping-res" id="h-vpn-ping-box"><span>Đang đo độ trễ TCP, ICMP và đường hầm VPN…</span></div>`;
  }
  const r = st.res;
  if (r) {
    if (r.ok) {
      const icmpTxt = (r.icmp != null && r.icmp >= 0) ? ` · ICMP: <b>${r.icmp}ms</b>` : '';
      const tcpTxt = (r.tcp != null && r.tcp >= 0) ? ` · TCP: <b>${r.tcp}ms</b>` : '';
      return `<div class="vpn-ping-res ok" id="h-vpn-ping-box">
        <span>VPN: <b>${esc(r.ping)}</b>${tcpTxt}${icmpTxt}</span>
        <span class="mono">${esc(r.ip_out || '')}${r.country ? ' (' + esc(r.country) + ')' : ''}</span>
      </div>`;
    }
    const tcpPart = (r.tcp != null && r.tcp >= 0) ? ` (TCP ${r.tcp}ms)` : '';
    return `<div class="vpn-ping-res err" id="h-vpn-ping-box"><span>${esc(r.error || 'Không ping được máy chủ VPN')}${tcpPart}</span></div>`;
  }
  if (activeVpn && activeVpn.status === 'Live' && activeVpn.ping) {
    return `<div class="vpn-ping-res ok" id="h-vpn-ping-box">
      <span>Ping gần nhất: <b>${esc(activeVpn.ping)}</b>${activeVpn.tcp > 0 ? ' · TCP: <b>' + activeVpn.tcp + 'ms</b>' : ''}</span>
      <span class="mono">${esc(activeVpn.ip_out || '')}${activeVpn.country ? ' (' + esc(activeVpn.country) + ')' : ''}</span>
    </div>`;
  }
  return `<div id="h-vpn-ping-box"></div>`;
}

function vHome() {
  const w = S.wan || {}, ld = S.lte_dash || {}, rt = RT || {}, sy = S.sys || {};
  const d = S.data || {}, st = d.settings || {}, pxs = d.proxies || [];
  const activeVpn = pxs.find(p => p.id === st.global_proxy) || (S.vpn_server ? pxs.find(p => p.id === S.vpn_server.id) : null) || pxs[0] || null;
  const curMode = (rt.wan_mode || w.mode || st.internet_mode || 'auto');
  const actualKind = rt.wan_actual_kind || w.actual_kind || (w.up ? (w.active_name === 'wan' ? (w.proto === 'pppoe' ? 'pppoe' : 'dhcp') : 'card4g') : 'none');
  const actualLabel = rt.wan_actual_label || w.actual_label || (actualKind === 'none' ? 'Chưa có kết nối' : (CONN_MODE_SHORT[actualKind] || actualKind));
  const using4g = (actualKind === 'card4g' || actualKind === 'usb4g') || (actualKind === 'none' && (curMode === 'card4g' || curMode === 'usb4g' || curMode === 'usb_tether'));
  const online = !!w.up || !!ld.up;
  const vpnOn = !!S.vpn_running;
  const vpnUpSec = (rt.vpn_uptime != null ? rt.vpn_uptime : S.vpn_uptime) || 0;
  const rxS = rt.rx != null ? rt.rx : 0;
  const txS = rt.tx != null ? rt.tx : 0;
  const totalRate = rxS + txS;
  const rxTot = rt.rx_total != null ? rt.rx_total : (sy.rx_total || 0);
  const txTot = rt.tx_total != null ? rt.tx_total : (sy.tx_total || 0);
  const cpuVal = rt.cpu != null ? Math.round(rt.cpu) : 15;
  const ramVal = rt.ram != null ? rt.ram : (sy.ram || 0);
  const tempVal = rt.temp != null ? rt.temp : sy.temp;
  const uptimeVal = rt.uptime != null ? rt.uptime : (sy.uptime || 0);
  const connsVal = rt.conns != null ? rt.conns : 0;
  const boardModel = rt.model || sy.model || 'KHANH 4G Router';
  const wanDev = rt.wan_dev || w.dev || (using4g ? 'wwan0' : 'eth0');
  const wanPing = (rt.ping != null ? rt.ping : w.ping);
  const wanPingTxt = (wanPing != null && wanPing >= 0) ? (wanPing + ' ms') : '—';
  const ota = S.ota || {};

  const devs = S.clients || [];
  const devCount = rt.clients != null ? rt.clients : devs.length;
  const devItems = devs.slice(0, 3).map(c => {
    const isPhone = /iphone|android|galaxy|xiaomi|oppo|pixel|redmi/i.test(c.name || '');
    return `<div class="dev-row">
      <div class="dev-ic">${ico(isPhone ? 'phone' : 'pc', 17)}</div>
      <div class="dn"><b>${esc(c.name || 'Thiết bị')}</b><small>${esc(c.ip)}</small></div>
      <span class="dev-dot">${ico('wifi', 16)}<span class="sdot"></span></span>
    </div>`;
  }).join('');

  const pubIp = (vpnOn && activeVpn && activeVpn.ip_out) ? activeVpn.ip_out : (w.ip || ld.ip || '—');
  const dnsTxt = vpnOn && st.anti_dns_leak ? 'Qua VPN (Chống rò rỉ)' : ((w.dns || []).join(' / ') || 'Tự động');
  const wifiOn = (S.wifi || []).filter(x => !x.disabled).map(x => x.ssid).join(' / ') || 'Van Khanh';
  const flowCls = totalRate > 200000 ? 'fast' : (online ? 'moving' : '');
  const vpnPingDisp = (HOME_VPN_PING.res && HOME_VPN_PING.res.ok)
    ? HOME_VPN_PING.res.ping
    : (activeVpn && activeVpn.status === 'Live' ? (activeVpn.ping || (activeVpn.tcp > 0 ? activeVpn.tcp + 'ms' : 'Live')) : (activeVpn && activeVpn.tcp > 0 ? 'TCP ' + activeVpn.tcp + 'ms' : 'Chưa đo'));
  const bigModeTag = actualKind === 'dhcp' || actualKind === 'pppoe'
    ? 'WAN'
    : (actualKind === 'usb4g' || curMode === 'usb4g' ? 'USB' : (curMode === 'usb_tether' ? 'TETH' : (using4g ? (ld.net_type && ld.net_type.includes('5G') ? '5G' : '4G') : 'WAN')));
  const heroWanTitle = online ? actualLabel : (CONN_MODE_SHORT[curMode] || 'Trạng thái Internet');

  const svgLink = (id, cls, lblId, lblTxt) => `
    <div class="tp-link ${cls}" id="${id}">
      <svg viewBox="0 0 64 24" preserveAspectRatio="none" aria-hidden="true">
        <line x1="2" y1="12" x2="58" y2="12" class="tp-line-bg"/>
        <line x1="2" y1="12" x2="58" y2="12" class="tp-line-flow"/>
        <polyline points="53,7 60,12 53,17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" opacity="0.55"/>
      </svg>
      <span class="tp-lbl" id="${lblId}">${esc(lblTxt)}</span>
    </div>`;

  return `
  ${ota.has_update && ota.latest_ver ? `<div class="note ok" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
    <span><b>Có bản cập nhật hệ thống mới v${esc(ota.latest_ver)}</b> từ máy chủ (phiên bản hiện tại: v${esc(S.ver || '')}).</span>
    <button class="btn s ok n" onclick="openOtaPage()">${ico('dl', 13)} Mở cập nhật hệ thống</button>
  </div>` : ''}
  <!-- HERO BLUE BANNER: ĐẦU VÀO INTERNET (COMBOBOX) + VPN (TEST PING NGAY TẠI ĐÂY) -->
  <section class="hero">
    <div class="hero-col">
      <div class="hero-art">
        <svg viewBox="0 0 64 64" width="66" height="66" fill="none" stroke="#53d6ff" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
          <path d="M16 14a22 22 0 0 0 0 28"/><path d="M48 14a22 22 0 0 1 0 28"/>
          <path d="M22 20a14 14 0 0 0 0 16"/><path d="M42 20a14 14 0 0 1 0 16"/>
          <circle cx="32" cy="28" r="3" fill="#ffffff" stroke="#ffffff"/>
          <path d="M22 56L32 31l10 25M25 48h14M27.5 41h9" stroke="#ffffff"/>
        </svg>
        <span class="big-4g">${bigModeTag}</span>
      </div>
      <div class="hero-info">
        <div class="hero-title">
          <h2 id="h-wan-title">${esc(heroWanTitle)}</h2>
          <span class="hbadge ${online ? '' : 'warn'}" id="h-wan-badge">${online ? 'Đã kết nối' : 'Chưa kết nối'}</span>
        </div>
        ${using4g ? `
          <div class="hrow">Nhà mạng: <b>${esc(ld.operator || (curMode === 'usb_tether' ? 'USB Tethering' : 'Đang nhận diện'))}</b></div>
          <div class="hrow">Cường độ sóng: ${bars(ld.bars || 0)} <b>${ld.rsrp != null ? ld.rsrp + ' dBm' : ((ld.bars || 0) + '/5 vạch')}</b></div>
        ` : `
          <div class="hrow">Chế độ: <b>${esc((w.proto || 'dhcp').toUpperCase())}</b></div>
          <div class="hrow">Địa chỉ IP: <b class="mono">${esc(w.cable_ip || w.ip || '—')}</b></div>
        `}
        <div class="hrow">Tốc độ: <b class="mono" id="h-rx">↓ ${speedMbps(rxS)}</b> <span style="opacity:.6">·</span> <b class="mono" id="h-tx">↑ ${speedMbps(txS)}</b></div>
        <div class="hero-sel-wrap">
          <label for="home-wan-mode">Loại kết nối:</label>
          <select id="home-wan-mode" class="hero-sel" onchange="changeHomeWanMode(this.value)" aria-label="Chọn loại kết nối Internet">
            ${CONN_MODE_OPTS.map(o => `<option value="${o[0]}" ${curMode === o[0] ? 'selected' : ''}>${esc(o[1])}</option>`).join('')}
          </select>
        </div>
      </div>
    </div>

    <div class="hero-div"></div>

    <div class="hero-col">
      <div class="hero-art">
        <svg viewBox="0 0 64 64" width="66" height="66" fill="none">
          <path d="M32 6L10 15v16c0 15 9.5 26 22 30 12.5-4 22-15 22-30V15L32 6z" fill="${vpnOn ? '#22c55e' : 'rgba(255,255,255,0.22)'}" stroke="${vpnOn ? '#86efac' : 'rgba(255,255,255,0.45)'}" stroke-width="2.5"/>
          <rect x="23" y="29" width="18" height="14" rx="3" fill="#ffffff"/>
          <path d="M27 29v-4a5 5 0 0 1 10 0v4" stroke="#ffffff" stroke-width="2.8" stroke-linecap="round"/>
          <circle cx="32" cy="36" r="2" fill="${vpnOn ? '#16a34a' : '#475569'}"/>
        </svg>
      </div>
      <div class="hero-info">
        <div class="hero-title">
          <h2>VPN</h2>
          <span class="hbadge ${vpnOn ? '' : 'off'}" id="h-vpn-badge">${vpnOn ? 'Đang kết nối' : 'Đang tắt'}</span>
        </div>
        <div class="hrow">Loại VPN: <b>${activeVpn ? esc(activeVpn.type.toUpperCase()) : 'Toàn hệ thống'}</b></div>
        <div class="hrow">Máy chủ: <b style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(activeVpn ? activeVpn.name : 'Chưa có máy chủ')}</b></div>
        <div class="hrow">Thời gian kết nối: <b class="mono" id="h-vup">${vpnOn ? durClock(vpnUpSec) : '00:00:00'}</b></div>
        <div class="hero-acts">
          <button class="hbtn ${vpnOn ? 'stop' : 'start'}" onclick="toggleWholeVpn(${!vpnOn})">
            ${vpnOn ? '<span style="width:10px;height:10px;border-radius:2px;background:#fff;display:inline-block"></span> Ngắt VPN' : 'Bật VPN toàn hệ thống'}
          </button>
          <button class="hbtn ping" id="h-vpn-ping-btn" ${HOME_VPN_PING.busy ? 'disabled' : ''} onclick="testHomeVpnPing()">
            ${ico('activity', 15)} ${HOME_VPN_PING.busy ? 'Đang đo ping…' : 'Test Ping VPN'}
          </button>
        </div>
        ${renderHomePingBox(activeVpn)}
      </div>
    </div>
  </section>

  <!-- REALTIME VISUAL INTERFACE TOPOLOGY DIAGRAM -->
  <section class="card topo-card" aria-label="Sơ đồ trực quan giao diện mạng thời gian thực">
    <div class="topo-head">
      <h2><span class="ch-ic">${ico('activity', 18)} Sơ đồ trực quan giao diện mạng (Realtime)</span></h2>
      <div class="topo-meta">
        <span class="tag b mono" id="tp-iface-tag">${esc(wanDev)} · ${esc(online ? actualLabel : (CONN_MODE_SHORT[curMode] || curMode))}</span>
        <span class="live-badge"><span class="live-pulse"></span>Thời gian thực</span>
      </div>
    </div>

    <div class="topo-stage">
      <!-- NODE 1: LAN / WI-FI CLIENTS -->
      <div class="tp-node ${devCount > 0 ? 'active' : ''}" id="tp-n-lan" onclick="setPage('lan')" title="Nhấn để xem thiết bị LAN & Wi-Fi">
        <div class="tp-top">
          <div class="tp-ic">${ico('wifi', 18)}</div>
          <div class="tp-ttl">
            <b>Thiết bị LAN / Wi-Fi</b>
            <small>${esc(wifiOn)}</small>
          </div>
        </div>
        <div class="tp-stats">
          <div class="tp-kv"><span>Đang kết nối</span><b class="mono" id="tp-devs">${devCount} thiết bị</b></div>
          <div class="tp-kv"><span>Gateway LAN</span><b class="mono">${esc((S.lan && S.lan.ip) || '192.168.5.1')}</b></div>
        </div>
      </div>

      ${svgLink('tp-l1', (devCount > 0 ? 'ok ' : '') + flowCls, 'tp-conns', connsVal + ' phiên')}

      <!-- NODE 2: ROUTER CORE -->
      <div class="tp-node active" id="tp-n-rtr" onclick="setPage('sys')" title="Nhấn để xem hệ thống">
        <div class="tp-top">
          <div class="tp-ic">${ico('router', 18)}</div>
          <div class="tp-ttl">
            <b>${esc(boardModel)}</b>
            <small>KHANH OS v${esc(S.ver || '15.0.0')}</small>
          </div>
        </div>
        <div class="tp-stats">
          <div class="tp-kv"><span>CPU / RAM</span><b class="mono" id="tp-cpuram">${cpuVal}% · ${ramVal}%</b></div>
          <div class="tp-kv"><span>Nhiệt độ</span><b class="mono" id="tp-temp">${tempVal != null ? tempVal + '°C' : 'Ổn định'}</b></div>
        </div>
      </div>

      ${svgLink('tp-l2', (vpnOn ? 'vpn ' + flowCls : 'bypass'), 'tp-vpn-state', vpnOn ? 'Mã hóa' : 'Trực tiếp')}

      <!-- NODE 3: VPN / PROXY TUNNEL -->
      <div class="tp-node ${vpnOn ? 'vpn-on' : 'bypass'}" id="tp-n-vpn" onclick="setPage('vpn')" title="Nhấn để cấu hình VPN">
        <div class="tp-top">
          <div class="tp-ic">${ico('vpn', 18)}</div>
          <div class="tp-ttl">
            <b>${vpnOn ? 'Đường hầm VPN' : 'VPN (Đang tắt)'}</b>
            <small id="tp-vpn-name">${esc(activeVpn ? activeVpn.name : 'Chưa chọn máy chủ')}</small>
          </div>
        </div>
        <div class="tp-stats">
          <div class="tp-kv"><span>Độ trễ VPN</span><b class="mono" id="tp-vpn-ping">${esc(vpnPingDisp)}</b></div>
          <div class="tp-kv"><span>Chống rò rỉ</span><b>${vpnOn && st.anti_dns_leak && st.anti_ip_leak ? 'DNS + IP: BẬT' : (vpnOn ? 'Đang bật' : 'Tạm nghỉ')}</b></div>
        </div>
      </div>

      ${svgLink('tp-l3', (online ? 'ok ' + flowCls : 'err'), 'tp-speed', speedMbps(rxS))}

      <!-- NODE 4: WAN / 4G / USB INTERFACE -->
      <div class="tp-node ${online ? 'active' : 'off'}" id="tp-n-wan" onclick="setPage('wan')" title="Nhấn để cài đặt 4G / USB / WAN">
        <div class="tp-top">
          <div class="tp-ic">${ico(actualKind === 'usb4g' || curMode === 'usb4g' || curMode === 'usb_tether' ? 'usb' : (using4g ? 'lte' : 'cable'), 18)}</div>
          <div class="tp-ttl">
            <b id="tp-wan-title">${esc(online ? actualLabel : (CONN_MODE_SHORT[curMode] || 'Internet'))}</b>
            <small class="mono" id="tp-wan-dev">${esc(wanDev)} · ${online ? 'Trực tuyến' : 'Ngoại tuyến'}</small>
          </div>
        </div>
        <div class="tp-stats">
          <div class="tp-kv"><span>IP thoát</span><b class="mono" id="tp-pub-ip">${esc(pubIp)}</b></div>
          <div class="tp-kv"><span>Ping WAN</span><b class="mono" id="tp-wan-ping">${esc(wanPingTxt)}</b></div>
        </div>
      </div>
    </div>
  </section>

  <!-- MIDDLE ROW: 3 CARDS -->
  <div class="grid g3">
    <div class="card">
      <h2><span class="ch-ic">${ico('lan', 18)} Kết nối Internet</span></h2>
      <div class="inet-st">
        <div class="ok-circ ${online ? '' : 'off'}">${ico(online ? 'check' : 'power', 24)}</div>
        <div>
          <b class="${online ? '' : 'off'}">${online ? 'Đang truy cập Internet' : 'Chưa có Internet'}</b>
          <small>${online ? (using4g ? 'Đầu vào ' + esc(CONN_MODE_SHORT[curMode] || '4G') + ' hoạt động ổn định' : 'Kết nối cáp WAN ổn định') : 'Kiểm tra SIM 4G, cổng USB hoặc cáp WAN'}</small>
        </div>
      </div>
      <div class="kv-list">
        <div class="kv"><span class="k">IP công cộng:</span><span class="v mono">${esc(pubIp)}${pubIp !== '—' ? ` <button class="tb-btn" style="padding:2px 4px" onclick="copyText('${esc(pubIp)}','IP')" title="Sao chép IP">${ico('copy', 14)}</button>` : ''}</span></div>
        <div class="kv"><span class="k">DNS:</span><span class="v mono">${esc(dnsTxt)}</span></div>
        <div class="kv"><span class="k">Chống rò rỉ:</span><span class="v">${st.anti_dns_leak && st.anti_ip_leak ? '<span class="tag g">DNS &amp; IP Leak: BẬT</span>' : '<span class="tag a">Tùy chỉnh</span>'}</span></div>
      </div>
    </div>

    <div class="card">
      <h2><span class="ch-ic">${ico('chart', 18)} Thống kê lưu lượng</span><span class="tag">Phiên hiện tại</span></h2>
      <div class="tf-nums">
        <div class="tf-col">
          <div class="tf-lbl"><span style="color:var(--blue);font-weight:800">↓</span> Tải xuống</div>
          <div class="tf-val" id="m-rxtot">${bytes(rxTot)}</div>
        </div>
        <div class="tf-col">
          <div class="tf-lbl"><span style="color:var(--vio);font-weight:800">↑</span> Tải lên</div>
          <div class="tf-val" id="m-txtot">${bytes(txTot)}</div>
        </div>
      </div>
      <canvas class="spark" id="ch-net"></canvas>
    </div>

    <div class="card">
      <h2><span class="ch-ic">${ico('pc', 18)} Thiết bị đang kết nối</span><span class="tag b">${devs.length} thiết bị</span></h2>
      <div class="dev-mini">
        ${devItems || '<span class="mute" style="font-size:13px">Chưa có thiết bị kết nối.</span>'}
      </div>
      <button class="btn-full-soft" onclick="setPage('lan')">Xem chi tiết →</button>
    </div>
  </div>

  <!-- BOTTOM ROW: QUICK ACTIONS + SYSTEM INFO -->
  <div class="grid g2">
    <div class="card">
      <h2><span class="ch-ic">${ico('bolt', 18)} Thao tác nhanh</span></h2>
      <div class="qa-grid">
        <button class="qa-tile t1" onclick="setPage('wifi')">${ico('wifi', 26)}<span>Quản lý Wi-Fi</span></button>
        <button class="qa-tile t2" onclick="go('lte_rotate_ip',{},{reload:false})">${ico('refresh', 26)}<span>Đổi IP / Modem 4G</span></button>
        <button class="qa-tile t3" onclick="go('reboot',{},{ask:'Khởi động lại bộ định tuyến?'})">${ico('power', 26)}<span>Khởi động lại Router</span></button>
        <button class="qa-tile t4" onclick="testHomeVpnPing()">${ico('activity', 26)}<span>Test Ping VPN</span></button>
      </div>
    </div>

    <div class="card">
      <h2><span class="ch-ic">${ico('info', 18)} Thông tin hệ thống</span></h2>
      <div class="sys-split">
        <div class="kv-list" style="border:0;padding:0">
          <div class="kv"><span class="k">Phần cứng:</span><span class="v">${esc(boardModel)}</span></div>
          <div class="kv"><span class="k">Phiên bản Firmware:</span><span class="v mono">v${esc(S.ver || '15.0.0')}</span></div>
          <div class="kv"><span class="k">Thời gian hoạt động:</span><span class="v mono" id="s-up">${durLong(uptimeVal)}</span></div>
          <div class="kv"><span class="k">Nhiệt độ / RAM:</span><span class="v mono"><span id="s-temp">${tempVal != null ? tempVal + '°C' : 'Ổn định'}</span> · <span id="s-ram">${ramVal}%</span></span></div>
        </div>
        <div class="cpu-box">
          <div class="cpu-hd" id="s-cpu-lbl">CPU ${cpuVal}%</div>
          <canvas class="spark" id="ch-cpu" style="height:68px"></canvas>
        </div>
      </div>
    </div>
  </div>`;
}

async function changeHomeWanMode(mode) {
  if (!mode) return;
  if (typeof WAN_UI !== 'undefined' && mode !== 'auto') {
    WAN_UI.mode = (mode === 'usb_tether' ? 'usb4g' : mode);
    WAN_UI.userPicked = true;
  }
  const r = await go('wan_mode', { mode });
  if (mode === 'pppoe' && r && r.ok && S && S.wan && !S.wan.user) {
    setPage('wan');
  }
}

async function testHomeVpnPing() {
  if (HOME_VPN_PING.busy) return;
  const trigger = LAST_CLICKED_BTN;
  LAST_CLICKED_BTN = null;
  HOME_VPN_PING.busy = true;
  const btn = $('#h-vpn-ping-btn');
  const lk = lockBtn(btn || trigger, 'Đang đo ping…');
  if (btn && trigger && trigger !== btn) trigger.disabled = true;
  const box = $('#h-vpn-ping-box');
  if (box) box.outerHTML = renderHomePingBox(null);
  try {
    const r = await call('/api/ping_vpn', {});
    HOME_VPN_PING.res = r;
    if (r && r.ok) {
      toast(`Ping VPN ${r.name || ''}: ${r.ping} (${r.country || 'Online'})`);
      const p = ((S && S.data && S.data.proxies) || []).find(x => x.id === r.id);
      if (p) Object.assign(p, { status: 'Live', ping: r.ping, tcp: r.tcp, icmp: r.icmp, ip_out: r.ip_out, country: r.country, dns_match: r.dns_match });
      const tp = $('#tp-vpn-ping'); if (tp) tp.textContent = r.ping;
      const ti = $('#tp-pub-ip'); if (ti && S && S.vpn_running && r.ip_out) ti.textContent = r.ip_out;
    } else {
      toast((r && r.error) || 'Không ping được máy chủ VPN', true);
      const tp = $('#tp-vpn-ping'); if (tp) tp.textContent = 'Timeout';
    }
  } catch (e) {
    HOME_VPN_PING.res = { ok: false, error: 'Lỗi kết nối khi đo ping VPN' };
  } finally {
    HOME_VPN_PING.busy = false;
    lk.release();
    if (trigger && trigger !== btn && trigger.isConnected) trigger.disabled = false;
    if (page === 'home') {
      const bx = $('#h-vpn-ping-box');
      if (bx) bx.outerHTML = renderHomePingBox(null);
    }
  }
}

async function toggleWholeVpn(on) {
  await go('vpn_toggle', { on: !!on });
}

async function pollRealtime() {
  if (!S || document.hidden) return;
  try {
    const r = await call('/api/realtime');
    RT = r;
    if (r.lte_dash) S.lte_dash = r.lte_dash;
    if (r.time && S.time) { S.time.now = r.time; S.time.source = r.time_source || S.time.source; }
    S.vpn_running = r.vpn_running;
    S.vpn_uptime = r.vpn_uptime;
    if (r.vpn_server) S.vpn_server = r.vpn_server;
    if (r.ota) S.ota = r.ota;
    if (S.wan) {
      S.wan.up = r.wan_up;
      S.wan.active_name = r.wan_name;
      S.wan.dev = r.wan_dev || S.wan.dev;
      S.wan.mode = r.wan_mode || S.wan.mode;
      S.wan.actual_kind = r.wan_actual_kind || S.wan.actual_kind;
      S.wan.actual_label = r.wan_actual_label || S.wan.actual_label;
      S.wan.ip = r.wan_ip;
      S.wan.ping = r.ping;
    }

    HIST.cpu.push(Math.round(r.cpu || 0)); if (HIST.cpu.length > 20) HIST.cpu.shift();
    HIST.net.push(Math.round(((r.rx || 0) + (r.tx || 0)) / 1024)); if (HIST.net.length > 20) HIST.net.shift();
    updHeader();

    if (page === 'home') {
      const hr = $('#h-rx'); if (hr) hr.textContent = '↓ ' + speedMbps(r.rx);
      const ht = $('#h-tx'); if (ht) ht.textContent = '↑ ' + speedMbps(r.tx);
      const hv = $('#h-vup'); if (hv) hv.textContent = r.vpn_running ? durClock(r.vpn_uptime) : '00:00:00';
      const mr = $('#m-rxtot'); if (mr) mr.textContent = bytes(r.rx_total);
      const mt = $('#m-txtot'); if (mt) mt.textContent = bytes(r.tx_total);
      const su = $('#s-up'); if (su) su.textContent = durLong(r.uptime);
      const stp = $('#s-temp'); if (stp) stp.textContent = r.temp != null ? r.temp + '°C' : 'Ổn định';
      const sr = $('#s-ram'); if (sr) sr.textContent = r.ram + '%';
      const sc = $('#s-cpu-lbl'); if (sc) sc.textContent = 'CPU ' + Math.round(r.cpu) + '%';

      // Cập nhật sơ đồ giao diện realtime tại chỗ (không giật DOM)
      const online = !!r.wan_up || !!(r.lte_dash && r.lte_dash.up);
      const rate = (r.rx || 0) + (r.tx || 0);
      const flow = rate > 200000 ? 'fast' : (online ? 'moving' : '');
      const td = $('#tp-devs'); if (td && r.clients != null) td.textContent = r.clients + ' thiết bị';
      const tc = $('#tp-conns'); if (tc && r.conns != null) tc.textContent = r.conns + ' phiên';
      const tcr = $('#tp-cpuram'); if (tcr) tcr.textContent = Math.round(r.cpu || 0) + '% · ' + r.ram + '%';
      const ttp = $('#tp-temp'); if (ttp) ttp.textContent = r.temp != null ? r.temp + '°C' : 'Ổn định';
      const tsp = $('#tp-speed'); if (tsp) tsp.textContent = speedMbps(r.rx);
      const twp = $('#tp-wan-ping'); if (twp) twp.textContent = (r.ping != null && r.ping >= 0) ? (r.ping + ' ms') : '—';
      const twd = $('#tp-wan-dev'); if (twd) twd.textContent = (r.wan_dev || 'wwan0') + ' · ' + (online ? 'Trực tuyến' : 'Ngoại tuyến');
      const twt = $('#tp-wan-title'); if (twt && r.wan_actual_label) twt.textContent = online ? r.wan_actual_label : (CONN_MODE_SHORT[r.wan_mode] || 'Internet');
      const tit = $('#tp-iface-tag'); if (tit && r.wan_actual_label) tit.textContent = (r.wan_dev || 'wwan0') + ' · ' + (online ? r.wan_actual_label : (CONN_MODE_SHORT[r.wan_mode] || ''));
      const hwt = $('#h-wan-title'); if (hwt && r.wan_actual_label) hwt.textContent = online ? r.wan_actual_label : (CONN_MODE_SHORT[r.wan_mode] || 'Trạng thái Internet');
      const l1 = $('#tp-l1'); if (l1) l1.className = 'tp-link ' + ((r.clients || 0) > 0 ? 'ok ' : '') + flow;
      const l2 = $('#tp-l2'); if (l2) l2.className = 'tp-link ' + (r.vpn_running ? ('vpn ' + flow) : 'bypass');
      const l3 = $('#tp-l3'); if (l3) l3.className = 'tp-link ' + (online ? ('ok ' + flow) : 'err');
      const vs = $('#tp-vpn-state'); if (vs) vs.textContent = r.vpn_running ? 'Mã hóa' : 'Trực tiếp';
      const nw = $('#tp-n-wan'); if (nw) nw.className = 'tp-node ' + (online ? 'active' : 'off');
      const nv = $('#tp-n-vpn'); if (nv) nv.className = 'tp-node ' + (r.vpn_running ? 'vpn-on' : 'bypass');

      drawHomeCharts();
    } else if (page === 'sys' && r.ota) {
      const ob = $('#ota-status-wrap');
      if (ob && typeof renderOtaStatusHTML === 'function') ob.innerHTML = renderOtaStatusHTML(r.ota);
    }
  } catch (e) {}
}

setInterval(pollRealtime, 4000);
nav();
checkMe();

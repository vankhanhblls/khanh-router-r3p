// KHANH OS Core UI — Auth, GMT+7 Auto-Sync, First-Run Quick Guide & Interactive Topology Homepage

const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const val = id => { const e = document.getElementById(id); return e ? (e.type === 'checkbox' ? e.checked : e.value) : ''; };

const IC = {
  topo: '<circle cx="12" cy="12" r="3"/><circle cx="4" cy="12" r="2"/><circle cx="20" cy="6" r="2"/><circle cx="20" cy="18" r="2"/><line x1="6" y1="12" x2="9" y2="12"/><line x1="14.7" y1="10.5" x2="18.2" y2="7.2"/><line x1="14.7" y1="13.5" x2="18.2" y2="16.8"/>',
  wan: '<circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
  lte: '<path d="M4 20h2v-4H4zM9 20h2v-8H9zM14 20h2v-12h-2zM19 20h2V4h-2z"/>',
  vpn: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
  wifi: '<path d="M5 12.55a11 11 0 0 1 14.08 0"/><path d="M1.42 9a16 16 0 0 1 21.16 0"/><path d="M8.53 16.11a6 6 0 0 1 6.95 0"/><line x1="12" y1="20" x2="12.01" y2="20"/>',
  lan: '<rect x="2" y="4" width="20" height="14" rx="2"/><path d="M8 21h8M12 18v3"/>',
  sms: '<path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"/><polyline points="22,6 12,13 2,6"/>',
  usb: '<path d="M12 2v15m0-15l-3 3m3-3l3 3"/><circle cx="7" cy="11" r="1.5"/><rect x="15.5" y="9.5" width="3" height="3"/><circle cx="12" cy="19" r="2"/>',
  cable: '<rect x="6" y="3" width="12" height="8" rx="1.5"/><path d="M9 11v4m6-4v4M12 15v6"/>',
  refresh: '<polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>',
  power: '<path d="M18.36 6.64a9 9 0 1 1-12.73 0"/><line x1="12" y1="2" x2="12" y2="12"/>',
  clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>'
};
const ico = (n, s = 18) => `<svg viewBox="0 0 24 24" width="${s}" height="${s}" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${IC[n] || ''}</svg>`;

const PAGES = [
  ['topo', 'topo', 'Sơ đồ kết nối'],
  ['wan', 'lte', 'Internet & 4G'],
  ['vpn', 'vpn', 'VPN'],
  ['wifi', 'wifi', 'Wi-Fi'],
  ['lan', 'lan', 'LAN & Hệ thống']
];

let S = null;
let RT = null;
let CSRF_TOK = '';
let page = localStorage.kh_pg || 'topo';
if (!PAGES.some(p => p[0] === page)) page = 'topo';
let guideShownOnce = false;

function setTheme(t) {
  document.documentElement.dataset.theme = t;
  localStorage.kh_th = t;
  const m = document.querySelector('meta[name=theme-color]');
  if (m) m.content = t === 'light' ? '#f3f5f8' : '#0d1117';
}
function toggleTheme() { setTheme(document.documentElement.dataset.theme === 'light' ? 'dark' : 'light'); }
setTheme(localStorage.kh_th || 'dark');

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

function modal(h) { $('#mbody').innerHTML = h; $('#modal').classList.add('on'); }
function closeModal() { $('#modal').classList.remove('on'); }

const bytes = b => { b = +b || 0; const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0; while (b >= 1024 && i < 4) { b /= 1024; i++; } return b.toFixed(i ? 1 : 0) + ' ' + u[i]; };
const dur = s => { s = +s || 0; const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60); return (d ? d + 'd ' : '') + h + 'h ' + m + 'm'; };
const bars = n => `<span class="bars">${[4, 7, 10, 12, 14].map((h, i) => `<i style="height:${h}px" class="${i < (n || 0) ? 'on' : ''}"></i>`).join('')}</span>`;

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
  if (r.status === 401 && u !== '/api/login') {
    showLogin();
    throw 0;
  }
  return j;
}

async function go(a, d = {}, { ask, reload = true } = {}) {
  if (ask && !confirm(ask)) return;
  try {
    const r = await call('/api/do', { a, ...d });
    if (r.msg || r.error) toast(r.msg || r.error, !r.ok);
    if (r.ok && reload) await load();
    return r;
  } catch (e) {}
}

function showLogin(isDefaultPw) {
  $('#login').style.display = 'grid';
  if (isDefaultPw) $('#ldef-hint').style.display = 'block';
  setTimeout(() => { const p = $('#lpw'); if (p) p.focus(); }, 60);
}

async function checkMe() {
  try {
    const ts = Math.floor(Date.now() / 1000);
    const m = await call('/api/me?ts=' + ts);
    if (m.time && $('#lclock')) $('#lclock').textContent = m.time;
    if (m.ok) {
      $('#login').style.display = 'none';
      await load();
    } else {
      if (m.user && $('#luser')) $('#luser').value = m.user;
      showLogin(m.is_default_pw);
    }
  } catch (e) {
    showLogin(true);
  }
}

async function doLogin(e) {
  e.preventDefault();
  const errEl = $('#lerr');
  errEl.style.display = 'none';
  const btn = $('#lbtn');
  btn.disabled = true; btn.textContent = 'Đang đăng nhập…';
  try {
    const r = await call('/api/login', {
      user: $('#luser').value,
      password: $('#lpw').value,
      ts: Math.floor(Date.now() / 1000)
    });
    if (r.ok) {
      $('#login').style.display = 'none';
      $('#lpw').value = '';
      await load();
    } else {
      errEl.textContent = r.error || 'Sai thông tin đăng nhập';
      errEl.style.display = 'block';
    }
  } catch (ex) {
    errEl.textContent = 'Không kết nối được router';
    errEl.style.display = 'block';
  } finally {
    btn.disabled = false; btn.textContent = 'Đăng nhập';
  }
  return false;
}

async function doLogout() {
  await call('/api/logout', {}).catch(() => {});
  location.reload();
}

function nav() {
  $('#nav').innerHTML = PAGES.map(p => `<a class="${p[0] === page ? 'on' : ''}" onclick="setPage('${p[0]}')">${ico(p[1])}${p[2]}</a>`).join('');
  $('#tabs').innerHTML = PAGES.map(p => `<a class="${p[0] === page ? 'on' : ''}" onclick="setPage('${p[0]}')">${ico(p[1], 20)}<span>${p[2].replace(' & Hệ thống', '').replace(' & 4G', '/4G').replace('Sơ đồ kết nối', 'Sơ đồ')}</span></a>`).join('');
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

function updTopPills() {
  if (!S) return;
  const w = S.wan || {}, ld = S.lte_dash || {};
  const wp = $('#wanpill');
  wp.className = 'pill ' + (w.up ? 'up' : 'dn');
  wp.textContent = w.up ? (w.active_name === 'wwan' ? '4G ' : 'WAN ') + (w.ip || 'OK') : 'WAN Offline';

  const vp = $('#vpnpill');
  const gs = (S.data && S.data.settings) || {};
  vp.className = 'pill ' + (S.vpn_running ? 'acc' : '');
  vp.textContent = S.vpn_running ? (gs.global_on ? 'VPN Toàn mạng' : 'VPN Bật') : 'VPN Tắt';

  const lp = $('#ltepill'), sp = $('#smspill');
  if (ld.present || ld.dw5821e_conflict) {
    lp.style.display = 'inline-flex';
    if (ld.dw5821e_conflict) {
      lp.className = 'pill dn';
      lp.textContent = 'DW5821e: Cần khắc phục';
    } else {
      lp.className = 'pill ' + (ld.up ? 'up' : (ld.bars > 0 ? '' : 'dn'));
      const txt = [ld.net_type || '4G', ld.operator || '', ld.rsrp != null ? ld.rsrp + 'dBm' : ((ld.bars || 0) + '/5')].filter(Boolean).join(' · ');
      lp.innerHTML = `${bars(ld.bars || 0)}${esc(txt)}`;
    }
  } else {
    lp.style.display = 'none';
  }
  if (ld.present || ld.sms_total > 0 || ld.sms_unread > 0) {
    sp.style.display = 'inline-flex';
    sp.className = 'pill ' + (ld.sms_unread > 0 ? 'warn' : '');
    sp.innerHTML = `${ico('sms', 13)} ${ld.sms_unread > 0 ? ld.sms_unread + ' tin mới' : (ld.sms_total ? ld.sms_total + ' SMS' : 'SMS')}`;
  } else {
    sp.style.display = 'none';
  }

  const bv = $('#brand-ver');
  if (bv && S.ver) bv.textContent = 'KHANH OS v' + S.ver;
  const sc = $('#side-clock');
  if (sc && S.time) sc.textContent = S.time.now || 'GMT+7';
}

function openGuideModal() {
  const df = (S && S.defaults) || { user: 'admin', pass: 'admin', wifi: 'KHANH', wifi_pass: '12345678', ip: '192.168.5.1' };
  const isFirst = S && !S.first_run_done;
  modal(`
    <h2>Hướng dẫn nhanh KHANH OS</h2>
    <p class="hint" style="margin:0 0 12px">Hệ điều hành bộ định tuyến siêu nhẹ chuyên dụng cho <b>Card 4G / USB 4G</b> và <b>VPN</b>. Thời gian luôn cố định <b>GMT+7</b> và tự động lấy giờ kể cả khi SIM 4G không có data.</p>
    <div class="onb-grid">
      <div class="onb-kv"><small>Tài khoản mặc định</small><b>${esc(df.user)} / ${esc(df.pass)}</b></div>
      <div class="onb-kv"><small>Wi-Fi mặc định</small><b>${esc(df.wifi)} (${esc(df.wifi_pass)})</b></div>
      <div class="onb-kv"><small>Địa chỉ quản trị</small><b>http://${esc(df.ip)}</b></div>
    </div>
    <ol class="onb-steps">
      <li><span class="onb-num">1</span><div><b>Chọn đầu vào Internet:</b> Vào mục <b>Internet &amp; 4G</b> chọn <b>Card 4G</b>, <b>USB 4G</b>, <b>WAN DHCP</b> hoặc <b>PPPoE</b>. Nếu dùng Card 4G, router tự nhận diện sóng, IMEI và hộp thư SMS.</div></li>
      <li><span class="onb-num">2</span><div><b>Thêm &amp; Bật VPN:</b> Vào mục <b>VPN</b> dán link <span class="mono">vless://</span> hoặc <span class="mono">vmess://</span>, bấm Test ping rồi bật <b>VPN Toàn mạng</b> (hoặc gán riêng từng thiết bị ngay trên Trang chủ).</div></li>
      <li><span class="onb-num">3</span><div><b>Đổi mật khẩu Wi-Fi &amp; quản trị:</b> Đổi tên/mật khẩu Wi-Fi tại mục <b>Wi-Fi</b> và đổi mật khẩu mặc định <span class="mono">admin/admin</span> tại mục <b>LAN &amp; Hệ thống</b>.</div></li>
    </ol>
    <div class="row">
      <button class="btn n" onclick="finishGuide()">${isFirst ? 'Bắt đầu sử dụng' : 'Đã hiểu'}</button>
      <button class="btn g n" onclick="finishGuide();setPage('wan')">Cấu hình 4G / Internet</button>
      <button class="btn g n" onclick="finishGuide();setPage('vpn')">Thêm VPN ngay</button>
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
  nav();
  updTopPills();
  render();
  if (!S.first_run_done && !guideShownOnce) {
    guideShownOnce = true;
    openGuideModal();
  }
}

function render() {
  if (!S) return;
  const views = { topo: vTopo, wan: vWanLte, vpn: vVpn, wifi: vWifi, lan: vLanSys };
  $('#view').innerHTML = (views[page] || vTopo)();
  if (page === 'wan' && (WAN_UI.mode === 'card4g' || WAN_UI.mode === 'usb4g')) lteInit();
}

// ---- Trang chủ: SƠ ĐỒ KẾT NỐI TRỰC QUAN ----
function vTopo() {
  const w = S.wan || {}, ld = S.lte_dash || {}, rt = RT || {};
  const d = S.data || {}, st = d.settings || {}, pxs = d.proxies || [];
  const activeVpn = pxs.find(p => p.id === st.global_proxy);
  const using4g = w.active_name === 'wwan' || (!w.cable_up && ld.present);
  const wanOnline = !!w.up || !!ld.up;

  // Node 1: Đầu vào Internet
  const wanTitle = using4g ? (ld.operator ? `4G · ${ld.operator}` : 'Card / USB 4G') : (w.proto === 'pppoe' ? 'WAN PPPoE' : 'WAN DHCP');
  const wanSub = using4g
    ? (ld.up ? `${ld.ip || w.ip || 'Đã kết nối'}` : (ld.present ? 'Đang chờ kết nối 4G' : 'Chưa gắn Card 4G'))
    : (w.cable_up ? `${w.cable_ip || w.ip}` : 'Chưa cắm dây mạng');
  const wanMeta = using4g
    ? `${bars(ld.bars || 0)}<span class="tag ${ld.up ? 'g' : 'a'}">${ld.net_type || '4G'}${ld.band ? ' ' + esc(ld.band) : ''}</span>${ld.rsrp != null ? `<span class="tag">${ld.rsrp} dBm</span>` : ''}`
    : `<span class="tag ${w.cable_up ? 'g' : 'r'}">${w.cable_up ? 'Online' : 'Offline'}</span><span class="tag">${esc((w.proto || 'dhcp').toUpperCase())}</span>`;

  // Node 2: Trung tâm KHANH Router + VPN
  const vpnOn = !!S.vpn_running;
  const vpnSub = st.global_on && activeVpn
    ? `${activeVpn.name}${activeVpn.ping ? ' · ' + activeVpn.ping : ''}`
    : (vpnOn ? 'Đang chạy theo từng thiết bị' : 'VPN đang tắt (đi thẳng)');

  // Node 3a: Wi-Fi
  const wfs = S.wifi || [];
  const wfOn = wfs.filter(x => !x.disabled);
  const wfTitle = wfOn.length ? wfOn.map(x => x.ssid).join(' / ') : 'Wi-Fi đang tắt';

  // Node 3b: LAN & Thiết bị
  const lanIp = (S.lan && S.lan.ip) || '192.168.5.1';
  const devs = S.clients || [];

  // Danh sách thiết bị đổi VPN nhanh
  const devRows = devs.map((c, i) => {
    const rule = (d.rules || {})[c.mac] || {};
    const blk = (d.blocked || []).includes(c.mac);
    const gl = !!st.global_on;
    const sel = gl ? (rule.ip ? (rule.use_proxy ? '1' : '0') : '2') : (rule.use_proxy ? '1' : '0');
    return `<tr>
      <td><b>${esc(c.name || 'Thiết bị')}</b><div class="mono mute" style="font-size:11px">${esc(c.ip)} · ${esc(c.mac)}</div></td>
      <td>
        <div class="row" style="gap:6px;flex-wrap:nowrap">
          <select id="tr_u_${i}" style="min-width:130px" onchange="topoRuleChg(${i})">
            ${gl ? `<option value="2" ${sel === '2' ? 'selected' : ''}>Theo toàn mạng</option><option value="0" ${sel === '0' ? 'selected' : ''}>Mạng gốc</option>` : `<option value="0" ${sel === '0' ? 'selected' : ''}>Mạng gốc</option>`}
            <option value="1" ${sel === '1' ? 'selected' : ''}>Qua VPN riêng</option>
          </select>
          <select id="tr_p_${i}" style="min-width:140px" ${sel === '1' ? '' : 'disabled'}>
            <option value="">— Chọn VPN —</option>
            ${pxs.map(p => `<option value="${p.id}" ${p.id === rule.proxy_id ? 'selected' : ''}>${esc(p.name)}</option>`).join('')}
          </select>
        </div>
      </td>
      <td>
        <div class="row n" style="gap:6px;flex-wrap:nowrap">
          <button class="btn s n" onclick="topoSaveRule(${i})">Áp dụng</button>
          <button class="btn s ${blk ? 'g' : 'r'} n" onclick="go('block',{mac:'${c.mac}'})">${blk ? 'Mở' : 'Chặn'}</button>
        </div>
      </td>
    </tr>`;
  }).join('');

  const smsStrip = (ld.present || ld.sms_total > 0)
    ? `<div class="card" style="padding:14px 18px;cursor:pointer" onclick="openSmsTab()">
        <div class="row" style="justify-content:space-between;align-items:center">
          <div class="row n" style="gap:10px;align-items:center">
            <span class="tnode-ic" style="width:32px;height:32px">${ico('sms', 16)}</span>
            <div>
              <b style="font-size:13.5px">${ld.sms_latest ? esc(ld.sms_latest.sender || 'SMS') : 'Hộp thư SMS 4G'}</b>
              ${ld.sms_unread > 0 ? `<span class="tag a" style="margin-left:6px">${ld.sms_unread} tin mới</span>` : `<span class="tag" style="margin-left:6px">${ld.sms_total || 0} tin</span>`}
              <div class="mute" style="font-size:12.5px">${ld.sms_latest ? esc(ld.sms_latest.text || '') : 'Bấm để xem hộp thư, gửi SMS hoặc kiểm tra tài khoản USSD'}</div>
            </div>
          </div>
          <span class="btn s g n">Mở SMS</span>
        </div>
      </div>` : '';

  return `
  ${S.is_default_pw ? `<div class="note" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
    <span>Bạn đang dùng mật khẩu mặc định <b class="mono">admin / admin</b>. Nên đổi mật khẩu mới để bảo mật thiết bị.</span>
    <button class="btn s a n" onclick="setPage('lan')">Đổi mật khẩu ngay</button>
  </div>` : ''}

  <div class="topo-wrap">
    <div class="topo-head">
      <h2>Sơ đồ kết nối mạng</h2>
      <div class="row n" style="gap:8px">
        <span class="tag t">${ico('clock', 12)} <span id="topo-clock">${esc((S.time && S.time.now) || 'GMT+7')}</span></span>
        <button class="btn s g n" onclick="go('time_sync',{})" title="Đồng bộ lại giờ GMT+7 từ trạm 4G / mạng">Đồng bộ giờ</button>
      </div>
    </div>

    <div class="topo-grid">
      <div class="tnode ${wanOnline ? 'active' : 'off'}" onclick="setPage('wan')">
        <div class="tnode-top">
          <div class="tnode-ic">${ico(using4g ? 'lte' : 'wan', 18)}</div>
          <span class="tag ${wanOnline ? 'g' : 'r'}">${wanOnline ? 'Đã kết nối' : 'Chưa có mạng'}</span>
        </div>
        <div class="tnode-title">${esc(wanTitle)}</div>
        <div class="tnode-sub">${esc(wanSub)}</div>
        <div class="tnode-meta">${wanMeta}</div>
      </div>

      <div class="tlink">
        <div class="tline ${wanOnline ? 'up' : 'dn'}"></div>
        <div class="tlink-lbl" id="topo-spd">${rt.rx != null ? `↓${bytes(rt.rx)}/s` : (w.ping != null && w.ping >= 0 ? w.ping + ' ms' : 'WAN')}</div>
      </div>

      <div class="tnode core" onclick="setPage('vpn')">
        <div class="tnode-top">
          <div class="tnode-ic">${ico('vpn', 18)}</div>
          <span class="tag ${vpnOn ? 't' : ''}">${vpnOn ? 'VPN ĐANG BẬT' : 'VPN ĐANG TẮT'}</span>
        </div>
        <div class="tnode-title">KHANH ROUTER</div>
        <div class="tnode-sub">${esc(vpnSub)}</div>
        <div class="tnode-meta">
          <span class="tag">${esc(lanIp)}</span>
          <span class="tag">${pxs.length} máy chủ VPN</span>
          ${activeVpn && activeVpn.ip_out ? `<span class="tag t">${esc(activeVpn.ip_out)}</span>` : ''}
        </div>
      </div>

      <div class="tlink">
        <div class="tline ${vpnOn ? 'vpn' : 'up'}"></div>
        <div class="tlink-lbl">${vpnOn ? 'Mã hóa' : 'Trực tiếp'}</div>
      </div>

      <div class="tnode-stack">
        <div class="tnode ${wfOn.length ? 'active' : 'off'}" onclick="setPage('wifi')">
          <div class="tnode-top" style="margin-bottom:4px">
            <div class="tnode-ic">${ico('wifi', 17)}</div>
            <span class="tag ${wfOn.length ? 'g' : 'r'}">${wfOn.length ? 'Đang phát' : 'Đã tắt'}</span>
          </div>
          <div class="tnode-title">${esc(wfTitle)}</div>
          <div class="tnode-sub">${S.wifi_clients || 0} thiết bị Wi-Fi · 2.4G / 5G</div>
        </div>

        <div class="tnode active" onclick="setPage('lan')">
          <div class="tnode-top" style="margin-bottom:4px">
            <div class="tnode-ic">${ico('lan', 17)}</div>
            <span class="tag g">${devs.length} thiết bị</span>
          </div>
          <div class="tnode-title">Mạng LAN nội bộ</div>
          <div class="tnode-sub">Gateway ${esc(lanIp)} / 24</div>
        </div>
      </div>
    </div>

    <div class="tstrip">
      <div class="tmetric"><div class="k">Độ trễ Internet</div><div class="v" id="tm-ping">${w.ping != null && w.ping >= 0 ? w.ping + ' ms' : '—'}</div><div class="s">Đo trực tiếp</div></div>
      <div class="tmetric"><div class="k">CPU / RAM</div><div class="v" id="tm-cpu">${rt.cpu != null ? rt.cpu + '% · ' + rt.ram + '%' : '—'}</div><div class="s" id="tm-ram">${rt.ram_t || 'Tải hệ thống'}</div></div>
      <div class="tmetric"><div class="k">Hoạt động / Nhiệt</div><div class="v" id="tm-up">${rt.uptime ? dur(rt.uptime) : '—'}</div><div class="s" id="tm-temp">${rt.temp != null ? rt.temp + '°C' : 'Ổn định'}</div></div>
      <div class="tmetric"><div class="k">Nguồn đồng bộ giờ</div><div class="v" style="font-size:13px">${esc((S.time && S.time.synced) ? 'Đã khớp GMT+7' : 'Đang đồng bộ…')}</div><div class="s" id="tm-tsrc">${esc((S.time && S.time.source) || 'Tự động')}</div></div>
    </div>
  </div>

  ${smsStrip}

  <div class="card">
    <h2>Thiết bị đang kết nối (${devs.length})
      <span class="row n" style="gap:6px">
        <button class="btn s g n" onclick="load()">Làm mới</button>
      </span>
    </h2>
    <div class="tbl"><table>
      <tr><th>Thiết bị</th><th>Định tuyến VPN</th><th></th></tr>
      ${devRows || '<tr><td colspan=3 class="mute">Chưa có thiết bị nào kết nối.</td></tr>'}
    </table></div>
  </div>`;
}

function topoRuleChg(i) {
  const u = val('tr_u_' + i), p = $('#tr_p_' + i);
  if (p) { p.disabled = u !== '1'; if (p.disabled) p.value = ''; }
}

async function topoSaveRule(i) {
  const c = (S.clients || [])[i];
  if (!c) return;
  const u = val('tr_u_' + i);
  if (u === '2') {
    await go('vpn_rule_del', { mac: c.mac });
  } else {
    await go('vpn_rule', { mac: c.mac, ip: c.ip, use_proxy: u === '1', proxy_id: u === '1' ? val('tr_p_' + i) : '', webrtc: true });
  }
}

async function pollRealtime() {
  if (!S || document.hidden) return;
  try {
    const r = await call('/api/realtime');
    RT = r;
    if (r.lte_dash) S.lte_dash = r.lte_dash;
    if (r.time && S.time) { S.time.now = r.time; S.time.source = r.time_source || S.time.source; }
    S.vpn_running = r.vpn_running;
    if (S.wan) { S.wan.up = r.wan_up; S.wan.active_name = r.wan_name; S.wan.ip = r.wan_ip; S.wan.ping = r.ping; }
    updTopPills();
    if (page === 'topo') {
      const tc = $('#topo-clock'); if (tc && r.time) tc.textContent = r.time;
      const sp = $('#topo-spd'); if (sp) sp.textContent = `↓${bytes(r.rx)}/s ↑${bytes(r.tx)}/s`;
      const pg = $('#tm-ping'); if (pg) pg.textContent = r.ping != null && r.ping >= 0 ? r.ping + ' ms' : 'Mất mạng';
      const cp = $('#tm-cpu'); if (cp) cp.textContent = `${r.cpu}% · ${r.ram}%`;
      const rm = $('#tm-ram'); if (rm) rm.textContent = r.ram_t || '';
      const up = $('#tm-up'); if (up) up.textContent = dur(r.uptime);
      const tp = $('#tm-temp'); if (tp) tp.textContent = r.temp != null ? r.temp + '°C' : 'Ổn định';
      const ts = $('#tm-tsrc'); if (ts && r.time_source) ts.textContent = r.time_source;
    }
  } catch (e) {}
}

setInterval(pollRealtime, 4500);
nav();
checkMe();

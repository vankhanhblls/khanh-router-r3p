// Authentication, registration, license check & pre-login Wi-Fi connect
function showLogin() { $('#login').style.display = 'grid'; $('#lpw').focus(); }
let IS_REG = false;
function forgotToggle(on) {
  $('#forgot').style.display = on ? 'block' : 'none';
  $('#lforgot-link').style.display = on || IS_REG ? 'none' : 'block';
  $('#lbtn').style.display = on ? 'none' : '';
  ['luser', 'lpw'].forEach(i => $('#' + i).closest('.f').style.display = on ? 'none' : '');
  if (on) $('#fphone').focus();
}
async function forgotReq() {
  const r = await call('/api/forgot', { step: 'request', phone: val('fphone') }).catch(() => ({}));
  toast(r.msg || r.error || 'Lỗi xử lý, vui lòng thử lại!', !r.ok);
}
async function forgotVerify() {
  const r = await call('/api/forgot', { step: 'verify', phone: val('fphone'), code: val('fcode'), password: val('fpw') }).catch(() => ({}));
  toast(r.msg || r.error || 'Lỗi xử lý, vui lòng thử lại!', !r.ok);
  if (r.ok) { $('#fcode').value = ''; $('#fpw').value = ''; forgotToggle(false); }
}

function togglePw(id, btn) {
  const i = $('#' + id), show = i.type === 'password';
  i.type = show ? 'text' : 'password';
  btn.textContent = show ? 'Ẩn' : 'Hiện';
}
function loginErr(m) {
  const e = $('#lerr'); e.textContent = m || ''; e.style.display = m ? 'block' : 'none';
}

function setBlocked(on, msg) {
  ['luser', 'lpw'].forEach(i => $('#' + i).closest('.f').style.display = on ? 'none' : '');
  $('#lbtn').style.display = on ? 'none' : '';
  $('#lblock').style.display = on ? 'block' : 'none';
  if (on) {
    $('#forgot').style.display = 'none';
    $('#lforgot-link').style.display = 'none';
    $('#lerr').style.display = 'none';
    $('#lblock-msg').textContent = msg || 'Chưa có bản quyền hợp lệ';
  } else {
    $('#lforgot-link').style.display = IS_REG ? 'none' : 'block';
  }
}
let LIC_TIMER = null, LS_BUSY = false, WAS_BLOCKED = false;
async function loginScreen(manual) {
  if (LS_BUSY) return;
  clearTimeout(LIC_TIMER);
  if (document.hidden && !manual) { LIC_TIMER = setTimeout(loginScreen, 30000); return; }
  LS_BUSY = true;
  try {
    const m = await call('/api/me');
    if (m.ok) { $('#login').style.display = 'none'; if (!S) boot(false); return; }
    IS_REG = !m.registered;
    const blocked = !IS_REG && !!m.lic && m.lic.ok === false;
    let licText = '';
    if (IS_REG) {
      $('#lh1').textContent = 'ĐĂNG KÝ BẢN QUYỀN';
      $('#lhint').textContent = 'Nhập thông tin đăng ký tài khoản. Admin sẽ duyệt sau đó.';
      $('#f-phone').style.display = 'block';
      $('#lbtn').textContent = 'Gửi đăng ký';
      licText = esc(m.lic_text || '');
    } else {
      $('#lh1').textContent = 'KHANH ROUTER';
      $('#lhint').textContent = blocked ? 'Chưa thể đăng nhập.' : 'Đăng nhập vào bảng điều khiển.';
      $('#f-phone').style.display = 'none';
      $('#lbtn').textContent = 'Đăng nhập';
      licText = esc(m.lic_text || '');
    }
    $('#setup-wifi').style.display = IS_REG ? 'block' : 'none';
    if (IS_REG) swStatus();
    $('#lic-box').innerHTML = `<div class="note" style="margin-top:16px;text-align:center">Bản quyền: <b style="color:${blocked ? 'var(--red)' : 'var(--sig)'}">${licText}</b></div>`;
    setBlocked(blocked, blocked ? m.lic.msg : '');
    if (blocked) {
      $('#lblock-sub').textContent = 'Tự động kiểm tra lại sau mỗi 30 giây';
      LIC_TIMER = setTimeout(loginScreen, 30000);
      if (manual) toast(m.lic.msg, true);
    } else if (WAS_BLOCKED) {
      toast('Bản quyền hợp lệ, mời bạn đăng nhập');
    }
    WAS_BLOCKED = blocked;
    showLogin();
  } catch (e) { showLogin(); }
  finally { LS_BUSY = false; }
}
async function login(e) {
  e.preventDefault();
  loginErr('');
  const req = { user: $('#luser').value, password: $('#lpw').value };
  if (IS_REG) {
    req.action = 'register';
    req.phone = $('#lphone').value.trim();
    if (!/^0\d{9}$/.test(req.phone)) {
      const msg = 'Số điện thoại phải gồm đúng 10 chữ số và bắt đầu bằng số 0';
      loginErr(msg); toast(msg, true);
      return;
    }
  }
  
  const btn = $('#lbtn');
  const oldText = btn.textContent;
  btn.textContent = 'Đang xử lý...';
  btn.disabled = true;

  const r = await call('/api/login', req).catch(() => ({}));
  btn.textContent = oldText;
  btn.disabled = false;
  
  if (r.ok) {
    SEC.ready = false;
    CSRF_TOK = '';
    $('#login').style.display = 'none';
    $('#lpw').value = '';
    if (r.msg) toast(r.msg); else toast('Đăng nhập thành công');
    $('#lpw').type = 'password';
    S = null;
    await secEnsure();
    boot(false);
  } else {
    const msg = r.error || 'Lỗi xử lý, vui lòng thử lại!';
    loginErr(msg);
    toast(msg, true);
    if (r.lic) loginScreen();      
    if (!IS_REG && (r.error || '').includes("mật khẩu")) {
      $('#lpw').value = '';
      $('#lpw').focus();
    }
  }
  return false;
}


const SW = { aps: [], sel: null, poll: 0 };
function swToggle() { const b = $('#sw-box'), on = b.style.display === 'none'; b.style.display = on ? 'block' : 'none'; if (on) swStatus(); }
async function swStatus() {
  const e = $('#sw-st'); if (!e) return null;
  const r = await call('/api/setup/wifi_status').catch(() => null);
  if (!r || !r.ok) return null;
  const net = r.wan_up && r.ping != null && r.ping >= 0;
  e.innerHTML = `<span class="pill ${net ? 'up' : 'dn'}">${net ? 'Có Internet · ' + esc(r.wan_ip || '') + (r.wan_name == 'wwan' ? ' (Wi-Fi)' : '') : 'Chưa có Internet'}</span>`;
  const c = $('#sw-cur');
  if (c) c.innerHTML = r.wifi ? `<div class="note" style="margin:0">Đang cấu hình: <b>${esc(r.wifi.ssid)}</b> ${r.wifi_up ? '— đã kết nối' : '— đang kết nối / chưa kết nối được'} <button type="button" class="btn s r n" onclick="swDel()">Xóa</button></div>` : '';
  return net;
}
async function swScan() {
  const btn = $('#sw-scanbtn'), l = $('#sw-list');
  btn.disabled = true; btn.textContent = 'Đang quét…'; l.innerHTML = '<span class="mute">Đang quét Wi-Fi xung quanh (có thể mất 10 giây)…</span>';
  const r = await call('/api/setup/wifi_scan', { band: val('sw-band') }).catch(() => null);
  btn.disabled = false; btn.textContent = 'Quét Wi-Fi';
  if (!r || !r.ok) { l.innerHTML = `<span style="color:var(--red)">${esc((r && r.error) || 'Không quét được')}</span>`; return; }
  SW.aps = r.aps.sort((a, b) => (b.signal || -100) - (a.signal || -100));
  l.innerHTML = SW.aps.length ? SW.aps.map((ap, i) => `<div class="item" style="padding:10px 12px;margin-bottom:6px;display:flex;justify-content:space-between;align-items:center;gap:8px">
    <div style="min-width:0"><b style="display:flex;align-items:center;gap:6px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${ap.enc ? `<span class="ic mute">${ico('lock', 13)}</span>` : ''}${esc(ap.ssid)}</b><span class="mute" style="font-size:12px">${ap.signal != null ? ap.signal + ' dBm' : ''}${ap.channel ? ' · kênh ' + ap.channel : ''}</span></div>
    <button type="button" class="btn s g n" onclick="swPick(${i})">Chọn</button></div>`).join('') : '<span class="mute">Không thấy Wi-Fi nào. Thử băng tần khác hoặc quét lại.</span>';
}
function swPick(i) {
  SW.sel = SW.aps[i]; if (!SW.sel) return;
  $('#sw-pick').style.display = 'block'; $('#sw-pick-n').textContent = 'Kết nối vào: ' + SW.sel.ssid;
  const pw = $('#sw-pwd'); pw.value = ''; pw.parentElement.style.display = SW.sel.enc ? '' : 'none';
  if (SW.sel.enc) pw.focus();
}
async function swConnect() {
  if (!SW.sel) return;
  if (SW.sel.enc && ($('#sw-pwd').value || '').length < 8) return toast('Mật khẩu Wi-Fi tối thiểu 8 ký tự', true);
  const btn = $('#sw-conbtn'); btn.disabled = true; btn.textContent = 'Đang kết nối…';
  const r = await call('/api/setup/wifi_connect', { ssid: SW.sel.ssid, pwd: SW.sel.enc ? $('#sw-pwd').value : '', band: val('sw-band') }).catch(() => null);
  btn.disabled = false; btn.textContent = 'Kết nối';
  if (!r || !r.ok) return toast((r && r.error) || 'Không gửi được lệnh kết nối', true);
  toast(r.msg || 'Đang kết nối…'); $('#sw-pick').style.display = 'none';
  const id = ++SW.poll; $('#sw-st').innerHTML = '<span class="pill">Đang kết nối, vui lòng chờ…</span>';
  for (let t = 0; t < 25 && SW.poll === id; t++) {
    await new Promise(x => setTimeout(x, 3000));
    const ok = await swStatus();
    if (ok) { toast('Đã có Internet, bạn có thể đăng ký ngay'); return; }
  }
  if (SW.poll === id) toast('Chưa có Internet. Kiểm tra lại mật khẩu Wi-Fi hoặc thử mạng khác.', true);
}
async function swDel() {
  if (!confirm('Xóa kết nối Wi-Fi thu sóng này?')) return;
  SW.poll++;
  const r = await call('/api/setup/wifi_del', {}).catch(() => null);
  toast((r && (r.msg || r.error)) || 'Lỗi', !(r && r.ok)); setTimeout(swStatus, 1500);
}
setInterval(() => { if (IS_REG && $('#login').style.display === 'grid' && $('#sw-box').style.display !== 'none' && !document.hidden) swStatus(); }, 6000);



// 4G / Đầu vào Internet: Card 4G, USB 4G, WAN DHCP, WAN PPPoE & SMS/USSD

const WAN_UI = { mode: 'card4g', userPicked: false }; // 'card4g' | 'usb4g' | 'dhcp' | 'pppoe'

let LTE = {
  scan: null, st: null, cfg: null, loaded: false, installing: false,
  tab: 'overview', sms: null, sent: [], smsBox: 'inbox', smsErr: '', smsBusy: false, smsStorage: null,
  diag: null, diagBusy: false, ussdOut: '', ussdBusy: false,
  connWatch: null, connState: null
};

const LTE_MODES = [
  ['mbim', 'MBIM — Dell DW5821e, Fibocom, Sierra, 5G (/dev/cdc-wdm0)'],
  ['qmi', 'QMI — Quectel, Sierra, SIMCom (/dev/cdc-wdm0)'],
  ['dhcp', 'USB 4G HiLink / RNDIS / ECM — cắm là chạy (usb0, eth1…)'],
  ['ncm', 'NCM — USB Huawei Stick / ME909s'],
  ['3g', '3G / PPP Serial (/dev/ttyUSB0)']
];
const APNS = [
  ['Tự nhập', ''], ['Viettel', 'v-internet'], ['Vinaphone', 'm3-world'],
  ['MobiFone', 'm-wap'], ['Vietnamobile', 'internet'], ['Wintel', 'internet']
];

function pickWanMode(m) {
  WAN_UI.mode = m;
  WAN_UI.userPicked = true;
  render();
  if (m === 'card4g' || m === 'usb4g') lteInit();
}

async function applyWanMode(m) {
  WAN_UI.mode = m;
  WAN_UI.userPicked = true;
  await go('wan_mode', { mode: m });
}

function vWanLte() {
  const w = S.wan || {};
  const activeMode = w.mode || 'auto';
  const actualLabel = w.actual_label || (w.up ? 'Đã kết nối' : 'Chưa kết nối');
  const m = WAN_UI.mode;
  const MODE_NAMES = {
    auto: 'Tự động (4G/USB/WAN)',
    card4g: 'Chỉ dùng Card 4G / 5G',
    usb4g: 'Chỉ dùng USB 4G',
    usb_tether: 'Chỉ dùng USB Tethering',
    dhcp: 'Chỉ dùng WAN DHCP',
    pppoe: 'Chỉ dùng WAN PPPoE'
  };
  const cardBtn = (id, icon, title, sub) => `
    <button type="button" class="wmode ${m === id ? 'on' : ''}" onclick="pickWanMode('${id}')">
      <span class="wic">${ico(icon, 18)}</span>
      <span style="min-width:0;flex:1">
        <b>${title} ${activeMode === id ? '<span class="tag g">Đang khóa</span>' : ''}</b>
        <small>${sub}</small>
      </span>
    </button>`;

  const body = (m === 'card4g' || m === 'usb4g' || m === 'usb_tether') ? vLtePanel(m === 'usb4g' || m === 'usb_tether') : vCableWanPanel(m);

  return `
  <div class="card" style="padding:14px 16px;margin-bottom:12px">
    <div class="row" style="justify-content:space-between;align-items:center;gap:12px">
      <div style="flex:1;min-width:220px">
        <label for="wan-mode-sel" style="margin-bottom:4px">Chọn loại kết nối đầu vào Internet</label>
        <select id="wan-mode-sel" onchange="applyWanMode(this.value)">
          <option value="auto" ${activeMode === 'auto' ? 'selected' : ''}>Tự động (Ưu tiên 4G/USB · dự phòng dây WAN)</option>
          <option value="card4g" ${activeMode === 'card4g' ? 'selected' : ''}>Chỉ dùng Card 4G / 5G — khóa cổng dây WAN</option>
          <option value="usb4g" ${activeMode === 'usb4g' ? 'selected' : ''}>Chỉ dùng USB 4G — khóa cổng dây WAN</option>
          <option value="usb_tether" ${activeMode === 'usb_tether' ? 'selected' : ''}>Chỉ dùng USB Tethering — khóa cổng dây WAN</option>
          <option value="dhcp" ${activeMode === 'dhcp' ? 'selected' : ''}>Chỉ dùng Cáp WAN DHCP — khóa 4G/USB</option>
          <option value="pppoe" ${activeMode === 'pppoe' ? 'selected' : ''}>Chỉ dùng Cáp WAN PPPoE — khóa 4G/USB</option>
        </select>
      </div>
      <div class="n" style="align-self:flex-end;display:flex;gap:6px;flex-wrap:wrap">
        <span class="tag b">Chế độ: ${esc(MODE_NAMES[activeMode] || activeMode)}</span>
        <span class="tag ${w.up ? 'g' : 'a'}">Thực tế: ${esc(actualLabel)}</span>
      </div>
    </div>
  </div>
  <div class="wan-modes">
    ${cardBtn('card4g', 'lte', 'Card 4G', 'M.2 / Mini PCIe (DW5821e, Quectel, Fibocom)')}
    ${cardBtn('usb4g', 'usb', 'USB 4G / Tethering', 'USB Dongle HiLink / RNDIS / NCM / Điện thoại')}
    ${cardBtn('dhcp', 'cable', 'WAN DHCP', 'Cắm dây từ modem nhà mạng tự nhận IP')}
    ${cardBtn('pppoe', 'lan', 'WAN PPPoE', 'Quay số tài khoản cáp quang trực tiếp')}
  </div>
  ${body}`;
}

function vCableWanPanel(mode) {
  const w = S.wan || {};
  if (mode === 'dhcp') {
    return `<div class="card">
      <h2>Đầu vào cáp WAN — DHCP tự động
        <span class="tag ${w.cable_up && w.proto === 'dhcp' ? 'g' : ''}">${w.cable_up && w.proto === 'dhcp' ? 'Đang kết nối · ' + esc(w.cable_ip) : 'Chế độ DHCP'}</span>
      </h2>
      <p class="hint" style="margin:0 0 14px">Cắm dây mạng vào cổng <b>WAN</b> của router, hệ thống tự động nhận IP từ modem chính.</p>
      <div class="tbl" style="margin-bottom:14px"><table>
        <tr><td class="mute">Giao thức hiện tại</td><td class="mono">${esc((w.proto || 'dhcp').toUpperCase())}</td></tr>
        <tr><td class="mute">Địa chỉ IP WAN</td><td class="mono">${esc(w.cable_ip || '—')}</td></tr>
        <tr><td class="mute">Gateway</td><td class="mono">${esc(w.gw || '—')}</td></tr>
        <tr><td class="mute">DNS</td><td class="mono">${esc((w.dns || []).join(', ') || '—')}</td></tr>
      </table></div>
      <button class="btn" onclick="go('wan',{proto:'dhcp'})">Kích hoạt WAN DHCP</button>
    </div>`;
  }
  return `<div class="card">
    <h2>Đầu vào cáp WAN — Quay số PPPoE
      <span class="tag ${w.cable_up && w.proto === 'pppoe' ? 'g' : ''}">${w.cable_up && w.proto === 'pppoe' ? 'Đã lên mạng · ' + esc(w.cable_ip) : 'Chế độ PPPoE'}</span>
    </h2>
    <p class="hint" style="margin:0 0 14px">Nhập tài khoản và mật khẩu PPPoE do nhà mạng cấp khi modem chính đang ở chế độ Bridge.</p>
    <div class="grid g3" style="margin-bottom:0">
      <div><label>Tài khoản PPPoE</label><input id="wan_u" value="${esc(w.user || '')}" placeholder="vd: ftth_tennguoidung"></div>
      <div><label>Mật khẩu PPPoE</label>
        <div class="pw-wrap"><input id="wan_p" type="password" placeholder="Nhập mật khẩu PPPoE"><button type="button" class="pw-btn" onclick="togglePw('wan_p',this)">Hiện</button></div>
      </div>
      <div><label>VLAN ID (tùy chọn)</label><input id="wan_v" type="number" inputmode="numeric" min="1" max="4094" placeholder="Trống = mặc định"></div>
    </div>
    <div class="row" style="margin-top:14px">
      <button class="btn n" onclick="go('wan',{proto:'pppoe',user:val('wan_u'),pass:val('wan_p'),vlan:val('wan_v')})">Lưu &amp; Quay PPPoE</button>
    </div>
  </div>`;
}

// ---- Card 4G / USB 4G Panel ----
function lteVal(isUsb) {
  const c = LTE.cfg || {};
  return {
    mode: c.mode || (isUsb ? 'dhcp' : 'mbim'),
    device: c.device || '', apn: c.apn || '',
    user: c.user || '', pass: c.pass || '', pin: c.pin || '',
    auth: c.auth || 'none', pdp: c.pdptype || 'ipv4',
    role: c.role || 'primary', fo: !!c.failover
  };
}

function lteTab(t) {
  LTE.tab = t;
  if (page === 'wan') {
    render();
    if (t === 'sms' && LTE.sms === null && !LTE.smsBusy) lteSmsLoad();
  }
}

function sigQuality(n) {
  if (n >= 5) return '<span class="tag g">Rất tốt</span>';
  if (n === 4) return '<span class="tag g">Tốt</span>';
  if (n === 3) return '<span class="tag b">Khá</span>';
  if (n === 2) return '<span class="tag a">Trung bình</span>';
  if (n === 1) return '<span class="tag r">Yếu</span>';
  return '<span class="tag">Không có sóng</span>';
}

function vLtePanel(isUsb) {
  const miss = (LTE.scan && LTE.scan.missing_pkgs) ? LTE.scan.missing_pkgs.length : 0;
  const conf = (LTE.scan && LTE.scan.conflict_pkgs) ? LTE.scan.conflict_pkgs.length : 0;
  const smsCnt = Array.isArray(LTE.sms) ? LTE.sms.length : 0;
  const tbtn = (id, lbl) => `<button class="btn s ${LTE.tab === id ? '' : 'g'} n" onclick="lteTab('${id}')">${lbl}</button>`;

  let inner = '';
  if (LTE.tab === 'overview') inner = lteOverviewHTML();
  else if (LTE.tab === 'sms') inner = lteSmsHTML();
  else if (LTE.tab === 'detect') inner = lteDetectHTML();
  else inner = lteConfigHTML(isUsb);

  return `<div class="card" style="padding:12px 16px">
    <div class="row" style="justify-content:space-between;align-items:center">
      <div class="tabs" style="margin:0">
        ${tbtn('overview', 'Sóng & Trạng thái')}
        ${tbtn('sms', 'SMS & USSD' + (smsCnt ? ` (${smsCnt})` : ''))}
        ${tbtn('detect', 'Nhận diện & Driver' + (miss + conf ? ` (${miss + conf})` : ''))}
        ${tbtn('config', isUsb ? 'Cấu hình USB 4G' : 'Cấu hình Card 4G')}
      </div>
      <div class="row n" style="gap:6px">
        <button class="btn s b n" onclick="lteRotateIp()">${ico('refresh', 13)} Đổi IP 4G</button>
        <button class="btn s g n" onclick="lteRefreshAll()">Làm mới</button>
      </div>
    </div>
  </div>
  ${conf ? `<div class="note err" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
    <span><b>Phát hiện xung đột Card Dell DW5821e:</b> cần gỡ gói chuyển chế độ USB để nhận đúng cổng kết nối.</span>
    <button class="btn s r n" onclick="lteFixDw5821e()">Khắc phục ngay</button>
  </div>` : ''}
  ${inner}`;
}

function lteOverviewHTML() {
  const dg = LTE.diag;
  const diagBox = dg ? `<div class="card">
    <h2>Kết quả kiểm tra 4G &amp; SMS</h2>
    ${(dg.issues && dg.issues.length)
      ? `<div class="note err"><b>Phát hiện ${dg.issues.length} vấn đề:</b><ul style="margin:6px 0 0;padding-left:18px">${dg.issues.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>`
      : `<div class="note ok">Modem, SIM và tín hiệu di động đang hoạt động bình thường.</div>`}
  </div>` : '';

  return `<div class="card">
    <h2>Trạng thái kết nối 4G
      <span class="row n" style="gap:6px">
        <button class="btn s a n" onclick="lteFixConn()">Sửa lỗi 4G &amp; SMS</button>
        <button class="btn s b n" ${LTE.diagBusy ? 'disabled' : ''} onclick="lteDiag()">${LTE.diagBusy ? 'Đang kiểm tra…' : 'Kiểm tra'}</button>
        <button class="btn s g n" onclick="lteCtl('up')">Kết nối</button>
        <button class="btn s g n" onclick="lteCtl('restart')">Kết nối lại</button>
        <button class="btn s r n" onclick="lteCtl('down')">Ngắt</button>
      </span>
    </h2>
    <div id="lte-st">${lteStHTML()}</div>
  </div>
  ${diagBox}
  <div class="card">
    <h2>Điều khiển nhanh Modem 4G</h2>
    <div class="row">
      <button class="btn b s n" onclick="lteRotateIp()">${ico('refresh', 13)} Đổi IP 4G</button>
      <button class="btn g s n" onclick="lteNetMode('auto')">Tự động</button>
      <button class="btn g s n" onclick="lteNetMode('4g')">Chỉ 4G LTE</button>
      <button class="btn g s n" onclick="lteNetMode('5g')">Ưu tiên 5G</button>
      <button class="btn g s n" onclick="lteNetMode('3g')">Chỉ 3G</button>
      <button class="btn r s n" onclick="lteModemReboot()">${ico('power', 13)} Khởi động lại Modem</button>
    </div>
  </div>`;
}

function lteStHTML() {
  const r = LTE.st;
  if (!r) return '<span class="mute">Đang đọc thông tin thiết bị 4G…</span>';
  const m = r.modem || {};
  const bCount = m.bars != null ? m.bars : 0;

  let h = `<div class="row" style="margin-bottom:12px">
    <span class="tag ${r.up ? 'g' : 'r'}">${r.up ? '4G đã kết nối' : (r.pending ? 'Đang kết nối…' : (r.configured ? '4G chưa kết nối' : 'Chưa cấu hình 4G'))}</span>
    ${r.proto ? `<span class="tag">${esc((r.proto || '').toUpperCase())}</span>` : ''}
    ${m.net_type ? `<span class="tag b">${esc(m.net_type)}${m.band ? ' · ' + esc(m.band) : ''}</span>` : ''}
  </div>`;

  if (r.conflict) h += `<div class="note">IP của USB 4G (${esc(r.ip)}) trùng dải LAN router — hãy đổi IP LAN ở mục Mạng nội bộ.</div>`;
  if (m.cfun != null && m.cfun !== 1) h += `<div class="note err">Modem đang ở chế độ khóa sóng — bấm <b>Sửa lỗi 4G &amp; SMS</b> ở trên để kích hoạt lại.</div>`;
  if (r.errors && r.errors.length) h += `<div class="note err">Lỗi kết nối: <b class="mono">${esc(r.errors.join(', '))}</b></div>`;
  h += lteConnBoxHTML(r);

  h += `<div class="grid g4" style="margin-bottom:14px">
    <div class="item" style="margin:0"><div class="mute" style="font-size:12px">Mức sóng</div><div style="font:700 17px var(--mono);margin:3px 0">${bars(bCount)} ${bCount}/5</div><div>${sigQuality(bCount)} ${esc(m.operator || '')}</div></div>
    <div class="item" style="margin:0"><div class="mute" style="font-size:12px">RSRP / RSSI</div><div style="font:700 17px var(--mono);margin:3px 0">${m.rsrp != null ? m.rsrp + ' dBm' : (m.rssi != null ? m.rssi + ' dBm' : '—')}</div><div class="mute mono" style="font-size:11.5px">CSQ: ${m.csq != null ? m.csq + '/31' : '—'}</div></div>
    <div class="item" style="margin:0"><div class="mute" style="font-size:12px">SINR / Band</div><div style="font:700 17px var(--mono);margin:3px 0">${m.sinr != null ? m.sinr + ' dB' : (m.band || '—')}</div><div class="mute mono" style="font-size:11.5px">${m.band ? 'Band ' + esc(m.band) : '—'}</div></div>
    <div class="item" style="margin:0"><div class="mute" style="font-size:12px">IP 4G</div><div style="font:700 15px var(--mono);margin:3px 0">${esc(r.ip || '—')}</div><div class="mute mono" style="font-size:11.5px">↓ ${bytes(r.rx)} · ↑ ${bytes(r.tx)}</div></div>
  </div>
  <div class="grid g2" style="margin-bottom:0">
    <div class="tbl"><table>
      <tr><th colspan="2">Thông tin Card 4G &amp; SIM</th></tr>
      <tr><td class="mute">IMEI</td><td class="mono">${m.imei ? `<b>${esc(m.imei)}</b> <button class="btn s g n" style="margin-left:6px" onclick="copyText('${esc(m.imei)}','IMEI')">Chép</button>` : '—'}</td></tr>
      <tr><td class="mute">ICCID (Số SIM)</td><td class="mono">${m.iccid ? `${esc(m.iccid)} <button class="btn s g n" style="margin-left:6px" onclick="copyText('${esc(m.iccid)}','ICCID')">Chép</button>` : '—'}</td></tr>
      <tr><td class="mute">Trạng thái SIM</td><td>${m.sim_status ? `<span class="tag ${/ready|sẵn/i.test(m.sim_status) ? 'g' : 'a'}">${esc(m.sim_status)}</span>` : '—'}</td></tr>
      <tr><td class="mute">Hãng / Model</td><td>${esc([m.manufacturer, m.model].filter(Boolean).join(' ') || '—')}</td></tr>
    </table></div>
    <div class="tbl"><table>
      <tr><th colspan="2">Thông tin mạng di động</th></tr>
      <tr><td class="mute">Nhà mạng</td><td><b>${esc(m.operator || '—')}</b></td></tr>
      <tr><td class="mute">Loại mạng / Band</td><td class="mono">${esc(m.net_type || '—')} ${m.band ? '· ' + esc(m.band) : ''}</td></tr>
      <tr><td class="mute">Gateway / DNS</td><td class="mono">${esc(r.gw || '—')} · ${esc((r.dns || []).join(', ') || '—')}</td></tr>
      <tr><td class="mute">Thời gian kết nối</td><td class="mono">${r.uptime ? durLong(r.uptime) : '—'}</td></tr>
    </table></div>
  </div>`;
  return h;
}

function lteSmsHTML() {
  const inbox = Array.isArray(LTE.sms) ? LTE.sms : [];
  const sent = Array.isArray(LTE.sent) ? LTE.sent : [];
  const isSent = LTE.smsBox === 'sent';
  const stg = LTE.smsStorage;
  const stgNote = !isSent && stg && (stg.max1 || stg.smsc)
    ? `<div class="note ${stg.full_warn ? 'err' : 'info'}" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
         <span>${stg.full_warn ? '<b>Bộ nhớ SMS ĐẦY — xóa bớt tin cũ để nhận tin mới.</b> · ' : ''}Bộ nhớ: <b>${esc(stg.mem1 || 'SIM')} (${stg.used1}/${stg.max1})</b>${stg.smsc ? ` · SMSC: <b class="mono">${esc(stg.smsc)}</b>` : ''}</span>
         <button class="btn s a n" onclick="lteFixSms()">Sửa lỗi SMS</button>
       </div>` : '';
  const inboxItems = inbox.map(m => `<div class="item">
    <div class="ih" style="justify-content:space-between">
      <div><b>${esc(m.sender || 'Không rõ')}</b> ${m.unread ? '<span class="tag g">Mới</span>' : ''} <span class="mono mute" style="font-size:11.5px;margin-left:6px">${esc(m.time || '')}</span></div>
      <button class="btn s r n" onclick="lteSmsDel('${esc(m.index)}','${esc(m.storage || '')}')">Xóa</button>
    </div>
    <div style="white-space:pre-wrap;word-break:break-word;font-size:13.5px">${esc(m.text || '')}</div>
  </div>`).join('');

  const sentItems = sent.map(m => `<div class="item">
    <div class="ih" style="justify-content:space-between">
      <div><span class="mute">Tới:</span> <b>${esc(m.to || 'Không rõ')}</b> <span class="tag b">${esc(m.status || 'Đã gửi')}</span> <span class="mono mute" style="font-size:11.5px;margin-left:6px">${esc(m.time || '')}</span></div>
      <button class="btn s r n" onclick="lteSmsSentDel('${esc(m.id || '')}')">Xóa</button>
    </div>
    <div style="white-space:pre-wrap;word-break:break-word;font-size:13.5px">${esc(m.text || '')}</div>
  </div>`).join('');

  return `<div class="grid g2">
    <div class="card">
      <h2>Gửi tin nhắn SMS <button class="btn s a n" onclick="lteFixSms()">Sửa lỗi SMS 4G</button></h2>
      <div class="f"><label>Số điện thoại nhận</label><input id="sms_to" placeholder="09xxxxxxxx hoặc 191, 888…"></div>
      <div class="f"><label>Nội dung tin nhắn</label><textarea id="sms_txt" rows="3" maxlength="480" placeholder="Nhập nội dung…"></textarea></div>
      <button class="btn" onclick="lteSmsSend()">${ico('sms', 14)} Gửi SMS</button>
    </div>
    <div class="card">
      <h2>Kiểm tra tài khoản (USSD)</h2>
      <div class="row" style="margin-bottom:10px">
        <input id="ussd_code" value="*101#" placeholder="*101#">
        <button class="btn n" ${LTE.ussdBusy ? 'disabled' : ''} onclick="lteUssd()">${LTE.ussdBusy ? 'Đang gửi…' : 'Gửi USSD'}</button>
      </div>
      <div class="row">
        <button class="btn s g n" onclick="$('#ussd_code').value='*101#';lteUssd()">*101#</button>
        <button class="btn s g n" onclick="$('#ussd_code').value='*102#';lteUssd()">*102#</button>
        <button class="btn s g n" onclick="$('#ussd_code').value='*098#';lteUssd()">*098#</button>
      </div>
      <pre id="ussd_out" ${LTE.ussdOut ? '' : 'hidden'}>${esc(LTE.ussdOut)}</pre>
    </div>
  </div>
  <div class="card">
    <h2>
      <span class="row n" style="gap:6px">
        <button class="btn s ${!isSent ? '' : 'g'} n" onclick="LTE.smsBox='inbox';render()">Hộp thư đến (${inbox.length})</button>
        <button class="btn s ${isSent ? '' : 'g'} n" onclick="LTE.smsBox='sent';render()">Hộp thư đi (${sent.length})</button>
      </span>
      <span class="row n" style="gap:6px">
        <button class="btn s b n" ${LTE.smsBusy ? 'disabled' : ''} onclick="lteSmsLoad()">${LTE.smsBusy ? 'Đang tải…' : 'Tải lại'}</button>
        ${!isSent && inbox.length ? `<button class="btn s r n" onclick="lteSmsDel('all')">Xóa thư đến</button>` : ''}
        ${isSent && sent.length ? `<button class="btn s r n" onclick="lteSmsSentDel('all')">Xóa thư đi</button>` : ''}
      </span>
    </h2>
    ${stgNote}
    ${!isSent && LTE.smsErr ? `<div class="note">${esc(LTE.smsErr)}</div>` : ''}
    ${isSent
      ? (sentItems || '<span class="mute">Chưa có tin nhắn đã gửi nào.</span>')
      : (inboxItems || '<span class="mute">Chưa có tin nhắn đến nào (bấm Tải lại).</span>')}
  </div>`;
}

function lteDetectHTML() {
  const sc = LTE.scan;
  const miss = (sc && sc.missing_pkgs) || [];
  const conf = (sc && sc.conflict_pkgs) || [];
  return `<div class="card">
    <h2>Nhận diện phần cứng Card 4G / USB 4G
      <span class="row n" style="gap:6px">
        ${sc && sc.has_dw5821e ? `<button class="btn s r n" onclick="lteFixDw5821e()">Sửa lỗi nhận DW5821e</button>` : ''}
        <button class="btn s n" onclick="lteScan()">Quét lại thiết bị</button>
      </span>
    </h2>
    ${!sc ? '<span class="mute">Đang quét…</span>' : (!sc.devices.length
      ? '<div class="note info">Chưa thấy Card 4G hoặc USB 4G. Kiểm tra khe cắm rồi bấm Quét lại thiết bị.</div>'
      : `<div class="tbl"><table><tr><th>ID</th><th>Hãng</th><th>Thiết bị</th><th>Trạng thái</th></tr>
          ${sc.devices.map(d => `<tr><td class="mono">${esc(d.vid)}:${esc(d.pid)}</td><td>${esc(d.vendor)}</td><td><b>${esc(d.hint || d.prod || '—')}</b></td><td>${d.nodriver ? '<span class="tag r">Thiếu driver</span>' : '<span class="tag g">Sẵn sàng</span>'}</td></tr>`).join('')}
        </table></div>`)}
    ${sc && (sc.suggest || []).length ? `<div style="margin-top:12px"><label>Gợi ý cấu hình nhanh (bấm để tự điền)</label><div class="row">${sc.suggest.map((x, i) => `<button class="btn a s n" onclick="lteUse(${i})">${esc(x.mode.toUpperCase())} · ${esc(x.device)}</button>`).join('')}</div></div>` : ''}
    ${miss.length ? `<div class="sep"></div><div class="note">Thiếu ${miss.length} gói driver cho thiết bị đang cắm.</div><button class="btn s" onclick="lteInstall('auto')">Tự động cài driver còn thiếu</button>` : (sc && !conf.length ? '<div class="sep"></div><div class="note ok" style="margin:0">Đã cài đủ driver 4G &amp; SMS tích hợp sẵn.</div>' : '')}
  </div>`;
}

function lteConfigHTML(isUsb) {
  const v = lteVal(isUsb);
  const sc = LTE.scan;
  const devs = sc ? [...(sc.nets || []).map(n => n.name), ...(sc.wdm || []).map(w => w.dev), ...(sc.wwan || []), ...(sc.serial || [])] : [];
  return `<div class="card">
    <h2>${isUsb ? 'Cấu hình USB 4G (Dongle / HiLink / RNDIS)' : 'Cấu hình Card 4G (MBIM / QMI)'}</h2>
    <div class="grid g3" style="margin-bottom:0">
      <div><label>Chế độ kết nối</label><select id="lm" onchange="lteModeChg()">${LTE_MODES.map(m => `<option value="${m[0]}" ${m[0] === v.mode ? 'selected' : ''}>${m[1]}</option>`).join('')}</select></div>
      <div><label id="ldlab">${v.mode === 'dhcp' ? 'Giao diện mạng (usb0, eth1…)' : 'Cổng modem (/dev/cdc-wdm0…)'}</label><input id="ld" list="ldl" value="${esc(v.device)}" placeholder="${v.mode === 'dhcp' ? 'usb0' : '/dev/cdc-wdm0'}"><datalist id="ldl">${devs.map(x => `<option value="${esc(x)}">`).join('')}</datalist></div>
      <div><label>Vai trò</label><select id="lrole"><option value="primary" ${v.role === 'primary' ? 'selected' : ''}>Đường mạng chính (ưu tiên 4G)</option><option value="backup" ${v.role === 'backup' ? 'selected' : ''}>Dự phòng (ưu tiên dây WAN)</option></select></div>
    </div>
    <div id="lte-apn" style="margin-top:12px"><div class="grid g3" style="margin-bottom:0">
      <div><label>Chọn nhanh nhà mạng</label><select onchange="if(this.value)$('#la').value=this.value">${APNS.map(a => `<option value="${a[1]}">${a[0]}${a[1] ? ' — ' + a[1] : ''}</option>`).join('')}</select></div>
      <div><label>APN</label><input id="la" value="${esc(v.apn)}" placeholder="v-internet / m3-world / m-wap"></div>
      <div><label>PIN SIM (nếu có)</label><input id="lpin" value="${esc(v.pin)}" placeholder="trống = không PIN"></div>
      <div><label>Tài khoản APN</label><input id="lu" value="${esc(v.user)}"></div>
      <div><label>Mật khẩu APN</label><input id="lpw2" type="password" value="${esc(v.pass)}"></div>
      <div><label>Kiểu IP</label><select id="lpd">${['ipv4', 'ipv4v6', 'ipv6'].map(x => `<option ${x === v.pdp ? 'selected' : ''}>${x}</option>`).join('')}</select></div>
    </div></div>
    <label class="chk" style="margin-top:12px"><input type="checkbox" id="lfo" ${v.fo ? 'checked' : ''}>Tự chuyển sang 4G khi mất dây WAN (tự quay lại khi dây có mạng)</label>
    <div class="row" style="margin-top:10px">
      <button class="btn n" onclick="lteSave()">Lưu &amp; Kết nối 4G</button>
      <button class="btn r n" onclick="lteRemove()">Xóa cấu hình 4G</button>
    </div>
  </div>`;
}

function lteModeChg() {
  const m = val('lm'), dhcp = m === 'dhcp';
  const l = $('#ldlab'); if (l) l.textContent = dhcp ? 'Giao diện mạng (usb0, eth1…)' : 'Cổng modem (/dev/cdc-wdm0…)';
  const d = $('#ld'); if (d) d.placeholder = dhcp ? 'usb0' : '/dev/cdc-wdm0';
  const a = $('#lte-apn'); if (a) a.style.opacity = dhcp ? .45 : 1;
}

function lteUse(i) {
  const x = LTE.scan.suggest[i]; if (!x) return;
  LTE.cfg = { ...(LTE.cfg || {}), mode: x.mode, device: x.device };
  LTE.tab = 'config';
  render();
  lteModeChg();
  toast('Đã điền gợi ý: ' + x.mode.toUpperCase());
}

function lteConnBoxHTML(r) {
  const cs = LTE.connState;
  if (cs) {
    const cls = cs.status === 'ok' ? 'ok' : (cs.status === 'err' ? 'err' : '');
    const title = cs.status === 'ok' ? `Đã kết nối 4G${cs.ip ? ' · IP: ' + cs.ip : ''}`
      : (cs.status === 'err' ? `Không kết nối được 4G: ${cs.reason || 'Hết thời gian chờ'}` : `Đang kết nối 4G… (${cs.elapsed || 0}s / 30s)`);
    return `<div id="lte-conn-box" class="note ${cls}"><div class="row" style="justify-content:space-between"><b>${esc(title)}</b>${cs.status !== 'connecting' ? `<button class="btn s g n" onclick="LTE.connState=null;render()">Ẩn</button>` : ''}</div></div>`;
  }
  if (r && r.configured && !r.up && r.conn_reason) {
    return `<div id="lte-conn-box" class="note err"><b>4G chưa kết nối:</b> ${esc(r.conn_reason)}</div>`;
  }
  return '';
}

function lteWatchConn(maxSec = 30) {
  if (LTE.connWatch) clearInterval(LTE.connWatch);
  const t0 = Date.now();
  LTE.connState = { status: 'connecting', elapsed: 0, reason: '', ip: '' };
  if (page === 'wan') render();
  const tick = async () => {
    if (page !== 'wan') { clearInterval(LTE.connWatch); return; }
    const sec = Math.min(maxSec, Math.round((Date.now() - t0) / 1000));
    const r = await call('/api/do', { a: 'lte_conn_log' }).catch(() => null);
    if (!r || !r.ok) return;
    if (r.up) {
      clearInterval(LTE.connWatch);
      LTE.connState = { status: 'ok', elapsed: sec, reason: '', ip: r.ip || '' };
      toast('Đã kết nối 4G thành công');
      await lteStatus();
      return;
    }
    if ((r.failed && !r.pending && sec >= 10) || sec >= maxSec) {
      clearInterval(LTE.connWatch);
      LTE.connState = { status: 'err', elapsed: sec, reason: r.reason || 'Kiểm tra lại APN, SIM và sóng', ip: '' };
      await lteStatus();
      return;
    }
    LTE.connState = { status: 'connecting', elapsed: sec, reason: r.reason || '', ip: '' };
    const box = $('#lte-conn-box'); if (box) box.outerHTML = lteConnBoxHTML(LTE.st);
  };
  LTE.connWatch = setInterval(tick, 2000);
}

async function lteScan() {
  const lk = lockBtn(LAST_CLICKED_BTN, 'Đang quét…'); LAST_CLICKED_BTN = null;
  if (lk.blocked) return;
  try { const r = await call('/api/do', { a: 'lte_scan' }).catch(() => null); if (r && r.ok) { LTE.scan = r; if (page === 'wan') render(); } }
  finally { lk.release(); }
}
async function lteStatus() { const r = await call('/api/do', { a: 'lte_status' }).catch(() => null); if (r && r.ok) { LTE.st = r.st; LTE.cfg = r.cfg; const e = $('#lte-st'); if (e) e.innerHTML = lteStHTML(); } }
async function lteRefreshAll() {
  const lk = lockBtn(LAST_CLICKED_BTN, 'Đang làm mới…'); LAST_CLICKED_BTN = null;
  if (lk.blocked) return;
  try { toast('Đang cập nhật thông tin 4G…'); await Promise.all([lteStatus(), lteScan()]); if (page === 'wan') render(); }
  finally { lk.release(); }
}
async function lteInit() {
  lteModeChg();
  if (!LTE.loaded) { LTE.loaded = true; await Promise.all([lteStatus(), lteScan()]); if (page === 'wan') render(); }
  else lteStatus();
}
async function lteSave() {
  const r = await go('lte_save', { mode: val('lm'), device: val('ld'), apn: val('la'), user: val('lu'), pass: val('lpw2'), pin: val('lpin'), auth: 'none', pdptype: val('lpd'), role: val('lrole'), failover: val('lfo') }, { reload: false });
  if (r && r.ok) { LTE.tab = 'overview'; lteWatchConn(28); }
}
async function lteCtl(op) {
  const r = await go('lte_ctl', { op }, { reload: false });
  if (r && r.ok && (op === 'up' || op === 'restart')) lteWatchConn(26);
  else { LTE.connState = null; setTimeout(lteStatus, 2500); }
}
async function lteRemove() { if (!confirm('Xóa cấu hình 4G?')) return; await go('lte_ctl', { op: 'remove' }, { reload: false }); LTE.cfg = null; LTE.st = null; LTE.loaded = false; render(); }
async function lteInstall(kind) { const r = await go('lte_install', { kind }, { reload: false }); if (r && r.ok) setTimeout(lteScan, 8000); }
async function lteSmsLoad() {
  if (LTE.smsBusy) return;
  const lk = lockBtn(LAST_CLICKED_BTN, 'Đang tải…'); LAST_CLICKED_BTN = null;
  LTE.smsBusy = true; LTE.smsErr = ''; if (page === 'wan') render();
  try {
    const r = await call('/api/do', { a: 'lte_sms_list' }).catch(() => null);
    if (r && r.ok) { LTE.sms = r.messages || []; LTE.sent = r.sent || []; LTE.smsStorage = r.storage || null; }
    else { LTE.sms = []; LTE.sent = (r && r.sent) || LTE.sent || []; LTE.smsErr = (r && r.error) || 'Không đọc được SMS'; }
  } finally {
    LTE.smsBusy = false; lk.release(); if (page === 'wan') render();
  }
}
async function lteSmsSend() {
  const phone = val('sms_to'), text = val('sms_txt');
  if (!phone || !text) return toast('Nhập đủ số điện thoại và nội dung', true);
  const r = await go('lte_sms_send', { phone, text }, { reload: false, loadingText: 'Đang gửi…' });
  if (r && r.ok) {
    if ($('#sms_txt')) $('#sms_txt').value = '';
    LTE.smsBox = 'sent';
    lteSmsLoad();
  }
}
async function lteSmsDel(index, storage = '') { const r = await go('lte_sms_del', { index, storage }, { ask: index === 'all' ? 'Xóa toàn bộ tin nhắn đến?' : 'Xóa tin nhắn này?', reload: false }); if (r && r.ok) lteSmsLoad(); }
async function lteSmsSentDel(id) { const r = await go('lte_sms_sent_del', { id }, { ask: id === 'all' ? 'Xóa toàn bộ hộp thư đi?' : 'Xóa tin nhắn này khỏi hộp thư đi?', reload: false }); if (r && r.ok) lteSmsLoad(); }
async function lteDiag() {
  if (LTE.diagBusy) return;
  const lk = lockBtn(LAST_CLICKED_BTN, 'Đang kiểm tra…'); LAST_CLICKED_BTN = null;
  LTE.diagBusy = true; render();
  try { const r = await call('/api/do', { a: 'lte_diag' }).catch(() => null); if (r && r.ok) LTE.diag = r; }
  finally { LTE.diagBusy = false; lk.release(); render(); }
}
async function lteFixConn() { const r = await go('lte_fix_conn', {}, { reload: false }); if (r && r.ok) lteWatchConn(26); }
async function lteFixSms() { const r = await go('lte_fix_sms', {}, { reload: false }); if (r && r.ok) setTimeout(lteSmsLoad, 3500); }
async function lteUssd() {
  if (LTE.ussdBusy) return;
  const code = val('ussd_code'); if (!code) return;
  const lk = lockBtn(LAST_CLICKED_BTN, 'Đang gửi…'); LAST_CLICKED_BTN = null;
  LTE.ussdBusy = true; render();
  try {
    const r = await call('/api/do', { a: 'lte_ussd', code }).catch(() => null);
    LTE.ussdOut = (r && r.ok) ? (r.out || '(trống)') : '';
    if (!r || !r.ok) toast((r && r.error) || 'Lỗi USSD', true);
  } finally {
    LTE.ussdBusy = false; lk.release(); render();
  }
}
async function lteRotateIp() { const r = await go('lte_rotate_ip', {}, { reload: false }); if (r && r.ok) { setTimeout(lteStatus, 5000); setTimeout(lteStatus, 13000); } }
async function lteModemReboot() { const r = await go('lte_modem_reboot', {}, { ask: 'Khởi động lại Modem 4G?', reload: false }); if (r && r.ok) setTimeout(lteRefreshAll, 14000); }
async function lteNetMode(mode) { const r = await go('lte_netmode', { mode }, { reload: false }); if (r && r.ok) setTimeout(lteStatus, 4500); }
async function lteFixDw5821e() { const r = await go('lte_fix_dw5821e', {}, { ask: 'Khắc phục xung đột driver Dell DW5821e?', reload: false }); if (r && r.ok) setTimeout(lteRefreshAll, 3000); }

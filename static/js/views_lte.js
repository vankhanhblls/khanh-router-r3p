// Card 4G/5G Manager: auto-detection, missing-driver installer, signal metrics, IMEI/SIM, SMS, USSD & AT console

let LTE = {
  scan: null, st: null, cfg: null, loaded: false, installing: false,
  tab: 'overview', sms: null, smsErr: '', smsBusy: false, smsStorage: null,
  diag: null, diagBusy: false, ussdOut: '', ussdBusy: false, atOut: '',
  connWatch: null, connState: null
};

const LTE_MODES = [
  ['dhcp', 'RNDIS / ECM / HiLink — cắm là chạy (usb0, eth1, wwan0…)'],
  ['qmi', 'QMI — Quectel, Sierra, SIMCom, Fibocom (/dev/cdc-wdm0)'],
  ['mbim', 'MBIM — Fibocom, Dell DW5821e, Sierra, 5G (/dev/cdc-wdm0)'],
  ['ncm', 'NCM — Huawei stick / ME909s (/dev/cdc-wdm0 hoặc ttyUSB)'],
  ['3g', '3G/PPP serial — modem đời cũ (/dev/ttyUSB0)']
];
const APNS = [
  ['Tự nhập', ''], ['Viettel', 'v-internet'], ['Vinaphone', 'm3-world'], ['MobiFone', 'm-wap'],
  ['Vietnamobile', 'internet'], ['Wintel / Reddi', 'internet'], ['Gmobile', 'internet'], ['Quốc tế', 'internet']
];
const LTE_CATALOG = [
  ['Quectel EC25, EC21, EG25-G, EM05, EM06, EP06, EM12-G, EM160R', 'QMI / MBIM + AT', 'qmi / mbim', 'Hỗ trợ đầy đủ IMEI, RSRP/SINR/Band, SMS, USSD, đổi IP qua AT'],
  ['Quectel RM500Q, RM520N, RG500Q (5G M.2)', 'QMI / MBIM + AT', 'qmi / mbim', 'Cài thêm kmod-mhi-bus/kmod-wwan nếu cắm khe PCIe M.2'],
  ['Sierra Wireless EM7455, MC7455, EM7430, EM7565, EM9190', 'QMI / MBIM + AT', 'qmi / mbim', 'Hỗ trợ đọc IMEI, sóng, SMS, đổi chế độ mạng'],
  ['Fibocom L850-GL, L860-GL, FM150, NL668 · Dell DW5821e', 'MBIM / QMI', 'mbim', 'Cần kmod-usb-net-cdc-mbim + umbim + sms-tool'],
  ['SIMCom SIM7600, A7600, SIM8200', 'QMI / RNDIS + AT', 'qmi / dhcp', 'Hỗ trợ đầy đủ IMEI, sóng, SMS, USSD qua cổng AT'],
  ['Huawei E3372, E8372, E5573, E5577 (HiLink)', 'RNDIS/ECM (HiLink)', 'dhcp', 'Đọc IMEI, sóng, SMS, USSD, đổi IP trực tiếp qua HiLink API (192.168.8.1)'],
  ['Huawei ME909s, ME906s, E3372 Stick', 'NCM / PPP + AT', 'ncm', 'Cần usb-modeswitch, kmod-usb-net-huawei-cdc-ncm, sms-tool'],
  ['ZTE MF79U, MF823, MF833, ME3630', 'RNDIS / QMI', 'dhcp / qmi', 'Kiểm tra dải IP dongle tránh trùng IP LAN router'],
  ['Điện thoại Android / iPhone USB Tethering', 'RNDIS / ipheth', 'dhcp', 'Android bật USB tethering; iPhone cài kmod-usb-net-ipheth + usbmuxd']
];

function lteVal() {
  const c = LTE.cfg || {};
  return {
    mode: c.mode || 'dhcp', device: c.device || '', apn: c.apn || '',
    user: c.user || '', pass: c.pass || '', pin: c.pin || '',
    auth: c.auth || 'none', pdp: c.pdptype || 'ipv4', role: c.role || 'backup', fo: !!c.failover
  };
}

function openLteSms() {
  LTE.tab = 'sms';
  if (page !== 'lte') setPage('lte');
  else render();
  if (!LTE.smsBusy) lteSmsLoad();
}

function lteTab(t) {
  LTE.tab = t;
  if (page === 'lte') {
    render();
    if (t === 'sms' && LTE.sms === null && !LTE.smsBusy) lteSmsLoad();
  }
}

function lteStrength(rsrp) {
  return rsrp == null ? 0 : rsrp >= -80 ? 5 : rsrp >= -90 ? 4 : rsrp >= -100 ? 3 : rsrp >= -110 ? 2 : 1;
}
function bars(n) {
  return `<span class="bars">${[4, 7, 10, 13, 16].map((h, i) => `<i style="height:${h}px" class="${i < n ? 'on' : ''}"></i>`).join('')}</span>`;
}
function sigQuality(n) {
  if (n >= 5) return '<span class="tag g">Rất tốt</span>';
  if (n === 4) return '<span class="tag g">Tốt</span>';
  if (n === 3) return '<span class="tag b">Khá</span>';
  if (n === 2) return '<span class="tag a">Trung bình</span>';
  if (n === 1) return '<span class="tag r">Yếu</span>';
  return '<span class="tag">Không có sóng</span>';
}
function copyText(txt, label) {
  if (!txt) return;
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(txt).then(() => toast('Đã sao chép ' + (label || txt))).catch(() => prompt(label || 'Sao chép:', txt));
  } else {
    prompt(label || 'Sao chép:', txt);
  }
}

function vLte() {
  const miss = (LTE.scan && LTE.scan.missing_pkgs) ? LTE.scan.missing_pkgs.length : 0;
  const conf = (LTE.scan && LTE.scan.conflict_pkgs) ? LTE.scan.conflict_pkgs.length : 0;
  const smsCnt = Array.isArray(LTE.sms) ? LTE.sms.length : 0;
  const tabBtn = (id, label) => `<button class="btn s ${LTE.tab === id ? '' : 'g'} n" onclick="lteTab('${id}')">${label}</button>`;

  let body = '';
  if (LTE.tab === 'overview') body = lteOverviewHTML();
  else if (LTE.tab === 'sms') body = lteSmsHTML();
  else if (LTE.tab === 'detect') body = lteDetectHTML();
  else body = lteConfigHTML();

  return `<div class="card" style="padding:14px 18px">
    <div class="row" style="justify-content:space-between;align-items:center">
      <div class="tabs" style="margin:0">
        ${tabBtn('overview', '📶 Tổng quan & Sóng')}
        ${tabBtn('sms', '💬 SMS & USSD' + (smsCnt ? ` (${smsCnt})` : ''))}
        ${tabBtn('detect', '🔌 Card 4G & Driver' + (miss + conf ? ` · ${miss + conf} cần xử lý` : ''))}
        ${tabBtn('config', '⚙️ Cấu hình & AT')}
      </div>
      <div class="row n" style="gap:6px">
        <button class="btn s b n" onclick="lteRotateIp()" title="Tắt/bật sóng 4G để lấy IP mới">🔄 Đổi IP 4G</button>
        <button class="btn s g n" onclick="lteRefreshAll()">↻ Làm mới</button>
      </div>
    </div>
  </div>
  ${conf ? `<div class="note" style="border-color:var(--red);color:var(--red);display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
    <span>⚠️ <b>Phát hiện xung đột Card Dell DW5821e:</b> đang cài <b>usb-modeswitch</b> khiến card không nhận cổng MBIM/QMI/AT!</span>
    <button class="btn s r n" onclick="lteFixDw5821e()">🔧 Gỡ usb-modeswitch ngay</button>
  </div>` : ''}
  ${miss && LTE.tab !== 'detect' ? `<div class="note" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
    <span>Phát hiện còn thiếu <b>${miss} gói driver/công cụ</b> cho card 4G đang cắm (${esc(LTE.scan.missing_pkgs.slice(0, 4).join(', '))}${miss > 4 ? '…' : ''}).</span>
    <button class="btn s a n" onclick="lteTab('detect');setTimeout(()=>lteInstall('auto'),150)">⚡ Tự động cài driver còn thiếu</button>
  </div>` : ''}
  ${body}`;
}

function lteOverviewHTML() {
  const dg = LTE.diag;
  const diagBox = dg ? `<div class="card">
    <h2>Kết quả chẩn đoán 4G &amp; SMS</h2>
    ${(dg.issues && dg.issues.length)
      ? `<div class="note" style="border-color:var(--red);color:var(--red)"><b>Phát hiện ${dg.issues.length} vấn đề:</b><ul style="margin:6px 0 0;padding-left:18px">${dg.issues.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>`
      : `<div class="item" style="border-color:var(--sig)"><b style="color:var(--sig)">✓ Thông số modem &amp; SIM bình thường!</b></div>`}
    <pre style="margin-top:8px;max-height:240px">${esc(Object.entries(dg.details || {}).map(([k, v]) => `${k}: ${v}`).join('\n'))}</pre>
  </div>` : '';
  return `<div class="card">
    <h2>Trạng thái kết nối &amp; Mức sóng
      <span class="row n" style="gap:6px">
        <button class="btn s a n" onclick="lteFixConn()">🔧 Sửa lỗi 4G &amp; SMS</button>
        <button class="btn s b n" ${LTE.diagBusy ? 'disabled' : ''} onclick="lteDiag()">${LTE.diagBusy ? 'Đang kiểm tra…' : '🩺 Chẩn đoán'}</button>
        <button class="btn s g n" onclick="lteCtl('up')">Kết nối</button>
        <button class="btn s g n" onclick="lteCtl('restart')">Kết nối lại</button>
        <button class="btn s r n" onclick="lteCtl('down')">Ngắt</button>
      </span>
    </h2>
    <div id="lte-st">${lteStHTML()}</div>
  </div>
  ${diagBox}
  <div class="card">
    <h2>Điều khiển nhanh Card 4G</h2>
    <div class="row">
      <button class="btn b s n" onclick="lteRotateIp()">🔄 Đổi IP 4G (Chế độ máy bay)</button>
      <button class="btn g s n" onclick="lteNetMode('auto')">Mạng: Tự động</button>
      <button class="btn g s n" onclick="lteNetMode('4g')">Chỉ 4G LTE</button>
      <button class="btn g s n" onclick="lteNetMode('5g')">Ưu tiên 5G</button>
      <button class="btn g s n" onclick="lteNetMode('3g')">Chỉ 3G</button>
      <button class="btn r s n" onclick="lteModemReboot()">⏻ Khởi động lại Card 4G</button>
    </div>
    <p class="hint">Đổi IP 4G bật/tắt sóng (AT+CFUN=0→1 hoặc HiLink dataswitch) để nhà mạng cấp địa chỉ IP mới sạch sẽ mà không cần khởi động lại router.</p>
  </div>`;
}

function lteStHTML() {
  const r = LTE.st;
  if (!r) return '<span class="mute">Đang đọc thông tin card 4G…</span>';
  const m = r.modem || {};
  const bCount = m.bars != null ? m.bars : lteStrength(m.rsrp);
  const hasModem = !!(m.imei || m.model || m.operator || m.at_port || (m.sources && m.sources.length));

  let h = `<div class="row" style="margin-bottom:12px">
    <span class="pill n ${r.up ? 'up' : 'dn'}">${r.up ? '4G đã kết nối' : (r.pending ? 'Đang kết nối…' : (r.configured ? '4G chưa kết nối' : 'Chưa cấu hình WAN 4G'))}</span>
    <span class="pill n ${r.active ? 'up' : ''}">${r.active ? 'Đang là đường ra Internet' : 'Dự phòng / Không phải đường chính'}</span>
    ${r.failover_active ? '<span class="pill n dn">Failover: WAN cáp mất mạng → đang dùng 4G</span>' : ''}
    ${r.proto ? `<span class="pill n">${esc((r.proto || '').toUpperCase())} · ${esc(r.device || '')}</span>` : ''}
    ${m.net_type ? `<span class="pill n up">${esc(m.net_type)}${m.band ? ' · ' + esc(m.band) : ''}</span>` : ''}
  </div>`;

  if (r.conflict) {
    h += `<div class="note">IP của card/dongle (${esc(r.ip)}) trùng dải LAN của router. Hãy đổi IP LAN router (trang Mạng) sang dải khác, ví dụ 192.168.50.1.</div>`;
  }
  if (m.cfun != null && m.cfun !== 1) {
    h += `<div class="note" style="border-color:var(--red);color:var(--red)">⚠️ Modem đang ở chế độ <b>CFUN=${esc(m.cfun)}</b> (chế độ máy bay / FCC Lock) nên chưa kết nối mạng &amp; SMS được! Hãy bấm <b>🔧 Sửa lỗi 4G &amp; SMS</b> ở góc trên.</div>`;
  }
  if (r.errors && r.errors.length) {
    h += `<div class="note" style="border-color:var(--red);color:var(--red)">⚠️ Lỗi kết nối 4G từ hệ thống: <b class="mono">${esc(r.errors.join(', '))}</b> — bấm <b>🩺 Chẩn đoán</b> hoặc <b>🔧 Sửa lỗi 4G &amp; SMS</b> để kiểm tra APN/MBIM/SIM.</div>`;
  }
  h += lteConnBoxHTML(r);

  // Thẻ chỉ số sóng trực quan
  h += `<div class="grid g4" style="margin-bottom:14px">
    <div class="card stat" style="margin:0"><div class="k">Mức sóng</div><div class="v" style="font-size:19px">${bars(bCount)} ${bCount}/5</div><div class="s">${sigQuality(bCount)} ${m.operator ? '· ' + esc(m.operator) : ''}</div></div>
    <div class="card stat" style="margin:0"><div class="k">RSRP / RSSI</div><div class="v" style="font-size:19px">${m.rsrp != null ? m.rsrp + ' dBm' : (m.rssi != null ? m.rssi + ' dBm' : '—')}</div><div class="s">CSQ: ${m.csq != null ? m.csq + '/31' : '—'} · RSRQ: ${m.rsrq != null ? m.rsrq + ' dB' : '—'}</div></div>
    <div class="card stat" style="margin:0"><div class="k">SINR / Band</div><div class="v" style="font-size:19px">${m.sinr != null ? m.sinr + ' dB' : (m.band || '—')}</div><div class="s">${m.band ? 'Band ' + esc(m.band) : 'Band: —'}${m.cell_id ? ' · Cell ' + esc(m.cell_id) : ''}</div></div>
    <div class="card stat" style="margin:0"><div class="k">IP 4G / Lưu lượng</div><div class="v" style="font-size:17px">${esc(r.ip || '—')}</div><div class="s">↓ ${bytes(r.rx)} · ↑ ${bytes(r.tx)}</div></div>
  </div>`;

  // Bảng thông tin Card 4G & SIM (IMEI, IMSI, ICCID, Firmware...)
  h += `<div class="grid g2">
    <div class="tbl"><table>
      <tr><th colspan="2">Thông tin Card 4G &amp; SIM</th></tr>
      <tr><td class="mute">IMEI</td><td class="mono">${m.imei ? `<b>${esc(m.imei)}</b> <button class="btn s g n" style="margin-left:6px" onclick="copyText('${esc(m.imei)}','IMEI')">Copy</button>` : '—'}</td></tr>
      <tr><td class="mute">IMSI</td><td class="mono">${esc(m.imsi || '—')}</td></tr>
      <tr><td class="mute">ICCID (Số SIM)</td><td class="mono">${m.iccid ? `${esc(m.iccid)} <button class="btn s g n" style="margin-left:6px" onclick="copyText('${esc(m.iccid)}','ICCID')">Copy</button>` : '—'}</td></tr>
      <tr><td class="mute">Số điện thoại</td><td class="mono">${esc(m.msisdn || '—')}</td></tr>
      <tr><td class="mute">Trạng thái SIM</td><td>${m.sim_status ? `<span class="tag ${/ready|sẵn/i.test(m.sim_status) ? 'g' : 'a'}">${esc(m.sim_status)}</span>` : '—'}</td></tr>
      <tr><td class="mute">Hãng / Model</td><td>${esc([m.manufacturer, m.model].filter(Boolean).join(' ') || '—')}</td></tr>
      <tr><td class="mute">Firmware</td><td class="mono" style="font-size:11.5px">${esc(m.firmware || '—')}</td></tr>
      <tr><td class="mute">Nhiệt độ / Cổng AT</td><td class="mono">${esc(m.temp || '—')} · ${esc(m.at_port || 'Chưa có cổng AT')}</td></tr>
    </table></div>
    <div class="tbl"><table>
      <tr><th colspan="2">Thông tin mạng di động</th></tr>
      <tr><td class="mute">Nhà mạng</td><td><b>${esc(m.operator || '—')}</b></td></tr>
      <tr><td class="mute">Loại mạng / Band</td><td class="mono">${esc(m.net_type || '—')} ${m.band ? '· ' + esc(m.band) : ''}</td></tr>
      <tr><td class="mute">Cell ID / PCI</td><td class="mono">${esc(m.cell_id || '—')}${m.pci ? ' · PCI ' + esc(m.pci) : ''}</td></tr>
      <tr><td class="mute">IP 4G</td><td class="mono">${esc(r.ip || '—')}</td></tr>
      <tr><td class="mute">Gateway</td><td class="mono">${esc(r.gw || '—')}</td></tr>
      <tr><td class="mute">DNS</td><td class="mono">${esc((r.dns || []).join(', ') || '—')}</td></tr>
      <tr><td class="mute">Thời gian kết nối</td><td class="mono">${r.uptime ? dur(r.uptime) : '—'}</td></tr>
      <tr><td class="mute">Nguồn đọc dữ liệu</td><td class="mono mute">${esc((m.sources || []).join(' + ') || '—')}</td></tr>
    </table></div>
  </div>`;

  if (!r.configured && !hasModem) {
    h += `<div class="note" style="margin-top:12px">Chưa phát hiện hoặc chưa cấu hình Card 4G. Chuyển sang tab <b>Card 4G &amp; Driver</b> để quét thiết bị và tự động cài driver còn thiếu.</div>`;
  }
  if (r.proto == 'dhcp' && r.gw) {
    h += `<p style="margin:12px 0 0"><a class="btn g s" href="http://${esc(r.gw)}/" target="_blank">Mở trang quản trị dongle (${esc(r.gw)})</a></p>`;
  }
  return h;
}

function lteSmsHTML() {
  const list = Array.isArray(LTE.sms) ? LTE.sms : [];
  const stg = LTE.smsStorage;
  const stgNote = stg && (stg.max1 || stg.smsc)
    ? `<div class="note" style="${stg.full_warn ? 'border-color:var(--red);color:var(--red)' : 'border-color:var(--line);color:var(--mute)'};display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
         <span>${stg.full_warn ? '⚠️ <b>Bộ nhớ SMS ĐẦY — không thể nhận thêm tin mới! Hãy xóa bớt tin cũ.</b> · ' : ''}Bộ nhớ: <b>${esc(stg.mem1 || 'SIM')} (${stg.used1}/${stg.max1})</b>${stg.smsc ? ` · Trung tâm SMSC: <b class="mono">${esc(stg.smsc)}</b>` : ' · <b style="color:var(--red)">Chưa thấy SMSC</b>'}</span>
         <button class="btn s a n" onclick="lteFixSms()">🔧 Sửa lỗi gửi/nhận SMS 4G</button>
       </div>` : '';
  const items = list.map(m => `<div class="item">
    <div class="ih" style="justify-content:space-between">
      <div><b>${esc(m.sender || 'Không rõ')}</b> ${m.unread ? '<span class="tag g">Mới</span>' : ''} ${m.storage ? `<span class="tag">${esc(m.storage)}</span>` : ''} <span class="mono mute" style="font-size:11.5px;margin-left:6px">${esc(m.time || '')}</span></div>
      <button class="btn s r n" onclick="lteSmsDel('${esc(m.index)}','${esc(m.storage || '')}')">Xóa</button>
    </div>
    <div style="white-space:pre-wrap;word-break:break-word;font-size:13.5px">${esc(m.text || '')}</div>
  </div>`).join('');

  return `<div class="grid g2">
    <div class="card">
      <h2>Gửi tin nhắn SMS
      <button class="btn s a n" onclick="lteFixSms()">🔧 Sửa lỗi SMS 4G (CEMODE/SMSC)</button>
    </h2>
      <div class="f"><label>Số điện thoại nhận</label><input id="sms_to" placeholder="09xxxxxxxx hoặc 191, 888…"></div>
      <div class="f"><label>Nội dung tin nhắn (hỗ trợ tiếng Việt)</label><textarea id="sms_txt" rows="3" maxlength="480" placeholder="Nhập nội dung tin nhắn…"></textarea></div>
      <button class="btn" onclick="lteSmsSend()">✉ Gửi SMS</button>
    </div>
    <div class="card">
      <h2>Kiểm tra tài khoản / Mã USSD</h2>
      <div class="row" style="margin-bottom:10px">
        <input id="ussd_code" value="*101#" placeholder="*101#">
        <button class="btn n" ${LTE.ussdBusy ? 'disabled' : ''} onclick="lteUssd()">${LTE.ussdBusy ? 'Đang gửi…' : 'Gửi USSD'}</button>
      </div>
      <div class="row" style="margin-bottom:10px">
        <button class="btn s g n" onclick="$('#ussd_code').value='*101#';lteUssd()">*101# Tài khoản</button>
        <button class="btn s g n" onclick="$('#ussd_code').value='*102#';lteUssd()">*102# Khuyến mãi</button>
        <button class="btn s g n" onclick="$('#ussd_code').value='*098#';lteUssd()">*098# Viettel</button>
      </div>
      <pre id="ussd_out" ${LTE.ussdOut ? '' : 'hidden'}>${esc(LTE.ussdOut)}</pre>
      <p class="hint">Gợi ý: với SIM Data không hỗ trợ USSD, bạn có thể nhắn tin SMS trực tiếp tới tổng đài (ví dụ Viettel: <b>KTTK</b> gửi <b>191</b>; Vinaphone: <b>DATA</b> gửi <b>888</b>; MobiFone: <b>KT ALL</b> gửi <b>999</b>).</p>
    </div>
  </div>
  <div class="card">
    <h2>Hộp thư SMS (${list.length})
      <span class="row n" style="gap:6px">
        <button class="btn s b n" ${LTE.smsBusy ? 'disabled' : ''} onclick="lteSmsLoad()">${LTE.smsBusy ? 'Đang tải…' : '↻ Tải hộp thư'}</button>
        ${list.length ? `<button class="btn s r n" onclick="lteSmsDel('all')">Xóa tất cả</button>` : ''}
      </span>
    </h2>
    ${stgNote}
    ${LTE.smsErr ? `<div class="note">${esc(LTE.smsErr)}</div>` : ''}
    <div id="lte-sms-list">${items || '<span class="mute">Chưa có tin nhắn nào (hoặc bấm "Tải hộp thư").</span>'}</div>
  </div>`;
}

function lteDetectHTML() {
  const sc = LTE.scan;
  const miss = (sc && sc.missing_pkgs) || [];
  const reasons = (sc && sc.missing_reasons) || [];
  const conflicts = (sc && sc.conflict_pkgs) || [];
  const creasons = (sc && sc.conflict_reasons) || [];

  const confBox = conflicts.length
    ? `<div class="note" style="border-color:var(--red);color:var(--red)">
         <b>Xung đột driver cần gỡ (${conflicts.length}):</b>
         <ul style="margin:6px 0 10px;padding-left:18px">${creasons.map(r => `<li><b class="mono">${esc(r.pkg)}</b>: ${esc(r.why)}</li>`).join('')}</ul>
         <button class="btn s r n" onclick="lteFixDw5821e()">🔧 Gỡ usb-modeswitch (Sửa lỗi nhận Dell DW5821e)</button>
       </div>` : '';

  const missBox = !sc
    ? '<span class="mute">Đang phân tích driver…</span>'
    : (!miss.length && !conflicts.length)
      ? '<div class="item" style="border-color:var(--sig)"><b style="color:var(--sig)">✓ Đã cài đủ driver &amp; công cụ cho card 4G hiện tại (không có xung đột)!</b></div>'
      : `${confBox}${miss.length ? `<div class="note">Phát hiện thiếu <b>${miss.length} gói</b> cho card 4G đang cắm. Hệ thống tự bổ sung thư viện <span class="mono">dl.eko.one.pl/openwrt-21.02/packages</span> để cài các gói như <b>sms-tool</b> (và tự đi qua Proxy/VPN sống nếu WAN chính mất mạng).</div>
         <div class="tbl" style="margin-bottom:12px"><table><tr><th>Gói cần cài</th><th>Lý do</th></tr>
           ${reasons.map(r => `<tr><td class="mono"><b>${esc(r.pkg)}</b></td><td class="mute" style="font-size:12.5px">${esc(r.why)}</td></tr>`).join('')}
         </table></div>
         <button class="btn" onclick="lteInstall('auto')">⚡ Tự động ${conflicts.length ? 'gỡ xung đột &amp; ' : ''}cài ${miss.length} gói driver còn thiếu</button>` : ''}`;

  return `<div class="card">
    <h2>Tự nhận diện Card 4G / 5G (USB &amp; M.2 / PCIe)
      <span class="row n" style="gap:6px">
        ${sc && sc.has_dw5821e ? `<button class="btn s r n" onclick="lteFixDw5821e()">🔧 Gỡ usb-modeswitch (DW5821e)</button>` : `<button class="btn s g n" onclick="lteCtl('modeswitch')">Chuyển chế độ modem (usbmode)</button>`}
        <button class="btn s n" onclick="lteScan()">Quét lại Card 4G</button>
      </span>
    </h2>
    <div id="lte-scan">${lteScanHTML()}</div>
  </div>
  <div class="card">
    <h2>Chẩn đoán &amp; Cài đặt Driver còn thiếu <span class="tag b">eko.one.pl</span></h2>
    ${missBox}
    <div class="sep"></div>
    <label>Cài thủ công theo nhóm driver (tự hỗ trợ kho mở rộng <b>dl.eko.one.pl/openwrt-21.02/packages</b>)</label>
    <div class="row" style="margin-bottom:10px">
      <button class="btn g s n" onclick="lteInstall('all')">Cài tất cả</button>
      <button class="btn g s n" onclick="lteInstall('qmi')">QMI (Quectel/Sierra)</button>
      <button class="btn g s n" onclick="lteInstall('mbim')">MBIM (DW5821e/Fibocom/5G)</button>
      <button class="btn g s n" onclick="lteInstall('rndis')">RNDIS/ECM/HiLink</button>
      <button class="btn g s n" onclick="lteInstall('ncm')">NCM Huawei</button>
      <button class="btn g s n" onclick="lteInstall('sms')">SMS &amp; AT (sms-tool · eko.one.pl)</button>
      <button class="btn g s n" onclick="lteInstall('pcie')">M.2 / PCIe (MHI)</button>
      <button class="btn g s n" onclick="lteInstall('serial')">3G/PPP</button>
      <button class="btn g s n" onclick="lteInstall('iphone')">iPhone</button>
    </div>
    <pre id="lte-log" hidden></pre>
  </div>
  <div class="card">
    <h2>Danh mục Card 4G / 5G phổ biến &amp; giao thức khuyến nghị</h2>
    <div class="tbl"><table><tr><th>Card / USB 4G</th><th>Giao thức</th><th>Chọn</th><th>Ghi chú</th></tr>
      ${LTE_CATALOG.map(r => `<tr><td>${esc(r[0])}</td><td><span class="tag b">${esc(r[1])}</span></td><td class="mono">${esc(r[2])}</td><td class="mute" style="font-size:12.5px">${esc(r[3])}</td></tr>`).join('')}
    </table></div>
  </div>`;
}

function lteConfigHTML() {
  const v = lteVal();
  return `<div class="card">
    <h2>Cấu hình kết nối 4G</h2>
    <div class="grid g3">
      <div><label>Loại kết nối</label><select id="lm" onchange="lteModeChg()">${LTE_MODES.map(m => `<option value="${m[0]}" ${m[0] == v.mode ? 'selected' : ''}>${m[1]}</option>`).join('')}</select></div>
      <div><label id="ldlab">${v.mode == 'dhcp' ? 'Giao diện mạng (usb0, eth1, wwan0…)' : 'Thiết bị (/dev/cdc-wdm0, /dev/ttyUSB0…)'}</label><input id="ld" list="ldl" value="${esc(v.device)}" placeholder="${v.mode == 'dhcp' ? 'usb0' : '/dev/cdc-wdm0'}"><datalist id="ldl">${lteDevList()}</datalist></div>
      <div><label>Vai trò</label><select id="lrole"><option value="backup" ${v.role == 'backup' ? 'selected' : ''}>WAN dự phòng (metric 20, WAN cáp ưu tiên)</option><option value="primary" ${v.role == 'primary' ? 'selected' : ''}>WAN chính (4G ưu tiên hơn WAN cáp)</option></select></div>
    </div>
    <div id="lte-apn" style="margin-top:12px"><div class="grid g3">
      <div><label>Chọn nhanh nhà mạng</label><select id="lap" onchange="if(this.value)$('#la').value=this.value">${APNS.map(a => `<option value="${a[1]}">${a[0]}${a[1] ? ' — ' + a[1] : ''}</option>`).join('')}</select></div>
      <div><label>APN</label><input id="la" value="${esc(v.apn)}" placeholder="internet"></div>
      <div><label>PIN SIM (nếu có)</label><input id="lpin" value="${esc(v.pin)}" placeholder="trống = không PIN"></div>
      <div><label>Tài khoản APN</label><input id="lu" value="${esc(v.user)}"></div>
      <div><label>Mật khẩu APN</label><input id="lpw2" type="password" value="${esc(v.pass)}"></div>
      <div><label>Xác thực</label><select id="lau">${['none', 'pap', 'chap', 'both'].map(x => `<option ${x == v.auth ? 'selected' : ''}>${x}</option>`).join('')}</select></div>
      <div><label>Kiểu IP</label><select id="lpd">${['ipv4', 'ipv4v6', 'ipv6'].map(x => `<option ${x == v.pdp ? 'selected' : ''}>${x}</option>`).join('')}</select></div>
    </div></div>
    <p class="hint" id="lte-hl" style="margin:10px 0">Chế độ RNDIS/HiLink: dongle tự quay số. Các ô APN/PIN dùng cho QMI / MBIM / NCM / 3G.</p>
    <label class="chk"><input type="checkbox" id="lfo" ${v.fo ? 'checked' : ''}>Tự động chuyển sang 4G khi WAN cáp mất Internet (tự quay lại khi WAN cáp sống lại)</label>
    <div class="row" style="margin-top:6px"><button class="btn n" onclick="lteSave()">Lưu &amp; kết nối 4G</button><button class="btn r n" onclick="lteRemove()">Xóa cấu hình 4G</button></div>
  </div>
  <div class="card">
    <h2>Lệnh AT chẩn đoán Card 4G (nâng cao)</h2>
    <div class="row" style="margin-bottom:8px">
      <input id="at_cmd" value="ATI" placeholder="Ví dụ: ATI, AT+CSQ, AT+CGSN, AT+QENG=&quot;servingcell&quot;">
      <button class="btn n" onclick="lteAtSend()">Gửi AT</button>
    </div>
    <div class="row" style="margin-bottom:8px">
      <button class="btn s g n" onclick="$('#at_cmd').value='ATI';lteAtSend()">ATI (Thông tin)</button>
      <button class="btn s g n" onclick="$('#at_cmd').value='AT+CSQ';lteAtSend()">AT+CSQ (Sóng)</button>
      <button class="btn s g n" onclick="$('#at_cmd').value='AT+CGSN';lteAtSend()">AT+CGSN (IMEI)</button>
      <button class="btn s g n" onclick="$('#at_cmd').value='AT+CPIN?';lteAtSend()">AT+CPIN? (SIM)</button>
      <button class="btn s g n" onclick="$('#at_cmd').value='AT+QENG=&quot;servingcell&quot;';lteAtSend()">AT+QENG (Cell/Band)</button>
    </div>
    <pre id="at_out" ${LTE.atOut ? '' : 'hidden'}>${esc(LTE.atOut)}</pre>
  </div>`;
}

function lteDevList() {
  const sc = LTE.scan; if (!sc) return '';
  return [...sc.nets.map(n => n.name), ...sc.wdm.map(w => w.dev), ...(sc.wwan || []), ...sc.serial].map(x => `<option value="${esc(x)}">`).join('');
}

function lteModeChg() {
  const m = val('lm'), dhcp = m == 'dhcp';
  const l = $('#ldlab'); if (!l) return;
  l.textContent = dhcp ? 'Giao diện mạng (usb0, eth1, wwan0…)' : 'Thiết bị (/dev/cdc-wdm0, /dev/ttyUSB0…)';
  $('#ld').placeholder = dhcp ? 'usb0' : (m == '3g' ? '/dev/ttyUSB0' : '/dev/cdc-wdm0');
  const apnBox = $('#lte-apn');
  if (apnBox) apnBox.style.opacity = dhcp ? .4 : 1;
}

function lteScanHTML() {
  const sc = LTE.scan;
  if (!sc) return '<span class="mute">Đang quét thiết bị…</span>';
  let h = '';
  if (!sc.devices.length) {
    h += '<div class="note">Chưa phát hiện Card/USB 4G nào. Hãy kiểm tra khe cắm USB/M.2, chờ 10 giây rồi bấm "Quét lại Card 4G" hoặc bấm cài driver bên dưới.</div>';
  } else {
    h += `<div class="tbl"><table><tr><th>Bus / ID</th><th>Hãng</th><th>Thiết bị nhận diện</th><th>Driver</th><th>Trạng thái</th></tr>
      ${sc.devices.map(d => `<tr>
        <td class="mono">${esc(d.vid)}:${esc(d.pid)}<div class="mute" style="font-size:10.5px">${esc(d.bus)}</div></td>
        <td>${esc(d.vendor)}</td>
        <td><b>${esc(d.hint || d.prod || d.mfr || '—')}</b>${d.hint && d.prod ? `<div class="mute" style="font-size:11px">${esc(d.prod)}</div>` : ''}</td>
        <td class="mono mute">${esc((d.drivers || []).join(', ') || '—')}</td>
        <td>${d.cdrom ? '<span class="tag a">Chế độ ổ đĩa ảo → bấm usbmode</span>' : d.nodriver ? '<span class="tag r">Thiếu driver</span>' : d.modem ? '<span class="tag g">Card 4G/5G</span>' : '<span class="tag">USB khác</span>'}</td>
      </tr>`).join('')}
    </table></div>`;
  }
  const parts = [];
  if ((sc.nets || []).length) parts.push('Giao diện mạng 4G: ' + sc.nets.map(n => `<span class="tag b">${esc(n.name)} · ${esc(n.driver || '?')} · ${esc(n.state)}</span>`).join(' '));
  if ((sc.wdm || []).length) parts.push('Cổng điều khiển QMI/MBIM: ' + sc.wdm.map(w => `<span class="tag b">${esc(w.dev)} · ${esc(w.driver || '?')}</span>`).join(' '));
  if ((sc.wwan || []).length) parts.push('Cổng M.2 WWAN: ' + sc.wwan.map(w => `<span class="tag b">${esc(w)}</span>`).join(' '));
  if ((sc.serial || []).length) parts.push('Cổng Serial / AT: ' + sc.serial.map(x => `<span class="tag b">${esc(x)}</span>`).join(' '));
  if (parts.length) h += `<div style="margin-top:12px;display:grid;gap:8px">${parts.map(p => `<div>${p}</div>`).join('')}</div>`;
  if ((sc.suggest || []).length) {
    h += `<div style="margin-top:14px"><label>Gợi ý cấu hình nhanh (bấm để tự điền vào tab Cấu hình)</label><div class="row">${sc.suggest.map((x, i) => `<button class="btn a s n" onclick="lteUse(${i})" title="${esc(x.why)}">${esc(x.mode.toUpperCase())} · ${esc(x.device)}</button>`).join('')}</div><div class="mute" style="font-size:12px;margin-top:6px">${esc(sc.suggest[0].why)}</div></div>`;
  }
  const missTools = Object.entries(sc.tools || {}).filter(([, v]) => !v).map(([k]) => k);
  if (missTools.length) h += `<p class="hint" style="margin:12px 0 0">Công cụ chưa cài: <span class="mono">${esc(missTools.join(', '))}</span></p>`;
  return h;
}

function lteUse(i) {
  const x = LTE.scan.suggest[i]; if (!x) return;
  LTE.cfg = { ...(LTE.cfg || {}), mode: x.mode, device: x.device };
  LTE.tab = 'config';
  render();
  lteModeChg();
  toast('Đã điền gợi ý: ' + x.mode.toUpperCase() + ' · ' + x.device);
}

async function lteScan() {
  try {
    const r = await call('/api/do', { a: 'lte_scan' });
    if (r.ok) {
      LTE.scan = r;
      if (page === 'lte') render();
    }
  } catch (e) {}
}

async function lteStatus() {
  try {
    const r = await call('/api/do', { a: 'lte_status' });
    if (r.ok) {
      LTE.st = r.st; LTE.cfg = r.cfg;
      const e = $('#lte-st'); if (e) e.innerHTML = lteStHTML();
      return true;
    }
  } catch (e) {}
}

async function lteRefreshAll() {
  toast('Đang cập nhật thông tin Card 4G…');
  await Promise.all([lteStatus(), lteScan()]);
  if (page === 'lte') render();
}

async function lteInit() {
  lteModeChg();
  if (!LTE.loaded) {
    LTE.loaded = true;
    await Promise.all([lteStatus(), lteScan()]);
    if (page === 'lte') render();
  } else {
    lteStatus();
  }
}

function lteConnBoxHTML(r) {
  const cs = LTE.connState;
  if (cs) {
    const col = cs.status === 'ok' ? 'var(--sig)' : (cs.status === 'err' ? 'var(--red)' : 'var(--amb)');
    const title = cs.status === 'ok'
      ? `✓ Đã kết nối 4G thành công${cs.ip ? ' · IP: ' + cs.ip : ''}`
      : (cs.status === 'err'
        ? `❌ Không kết nối được 4G: ${cs.reason || 'Hết thời gian chờ (32 giây) mà 4G vẫn chưa lên mạng'}`
        : `⏳ Đang kết nối 4G… (${cs.elapsed || 0}s / 32s)`);
    return `<div id="lte-conn-box" class="note" style="border-color:${col};color:${col};margin-bottom:14px">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:${cs.log ? '8px' : '0'}">
        <b>${esc(title)}</b>
        <span class="row n" style="gap:6px">
          ${cs.status === 'err' ? `<button class="btn s a n" onclick="lteFixConn()">🔧 Sửa lỗi 4G &amp; SMS</button><button class="btn s b n" onclick="lteDiag()">🩺 Chẩn đoán sâu</button>` : ''}
          ${cs.status !== 'connecting' ? `<button class="btn s g n" onclick="LTE.connState=null;if(page==='lte')render()">Ẩn</button>` : ''}
        </span>
      </div>
      ${cs.log ? `<pre style="margin:0;max-height:200px;color:var(--text)">${esc(cs.log)}</pre>` : ''}
    </div>`;
  }
  if (r && r.configured && !r.up && (r.conn_reason || r.conn_log)) {
    return `<div id="lte-conn-box" class="note" style="border-color:var(--red);color:var(--red);margin-bottom:14px">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:${r.conn_log ? '8px' : '0'}">
        <b>❌ Lý do 4G chưa kết nối: ${esc(r.conn_reason || 'Chưa nhận được kết nối từ nhà mạng (xem log bên dưới)')}</b>
        <span class="row n" style="gap:6px">
          <button class="btn s a n" onclick="lteFixConn()">🔧 Sửa lỗi 4G &amp; SMS</button>
          <button class="btn s b n" onclick="lteDiag()">🩺 Chẩn đoán sâu</button>
        </span>
      </div>
      ${r.conn_log ? `<pre style="margin:0;max-height:180px;color:var(--text)">${esc(r.conn_log)}</pre>` : ''}
    </div>`;
  }
  return '';
}

function lteWatchConn(maxSec = 32) {
  if (LTE.connWatch) { clearInterval(LTE.connWatch); LTE.connWatch = null; }
  const startTs = Date.now();
  LTE.connState = { status: 'connecting', elapsed: 0, reason: '', log: 'Đang gửi lệnh kết nối 4G tới OpenWrt (netifd)…', ip: '' };
  if (page === 'lte') render();

  const stop = () => {
    if (LTE.connWatch) { clearInterval(LTE.connWatch); LTE.connWatch = null; }
  };

  const tick = async () => {
    if (page !== 'lte') { stop(); return; }
    const sec = Math.min(maxSec, Math.round((Date.now() - startTs) / 1000));
    const r = await call('/api/do', { a: 'lte_conn_log' }).catch(() => null);
    if (!r || !r.ok) return;

    if (r.up) {
      stop();
      LTE.connState = { status: 'ok', elapsed: sec, reason: '', log: r.log || '', ip: r.ip || '' };
      toast('Đã kết nối 4G thành công' + (r.ip ? ` (${r.ip})` : ''));
      await lteStatus();
      return;
    }

    // Chờ tối thiểu 10 giây và đợi netifd hết trạng thái pending trước khi kết luận lỗi (tránh bắt nhầm lỗi NO_DEVICE cũ!)
    const fatalNow = r.failed && !r.pending && sec >= 10;
    if (fatalNow || sec >= maxSec) {
      stop();
      const reason = r.reason || (r.errors && r.errors.length ? `Lỗi hệ thống: ${r.errors.join(', ')}` : 'Quá thời gian chờ mà 4G không lên mạng (kiểm tra APN, SIM, sóng hoặc log bên dưới)');
      LTE.connState = { status: 'err', elapsed: sec, reason, log: r.log || '(chưa thấy dòng log wwan/mbim/qmi nào trong logread)', ip: '' };
      toast('Không kết nối được 4G: ' + reason.slice(0, 110), true);
      await lteStatus();
      return;
    }

    LTE.connState = { status: 'connecting', elapsed: sec, reason: r.reason || '', log: r.log || 'Đang chờ modem phản hồi…', ip: '' };
    const box = $('#lte-conn-box');
    if (box) box.outerHTML = lteConnBoxHTML(LTE.st);
    else if (page === 'lte' && LTE.tab === 'overview') render();
  };

  LTE.connWatch = setInterval(tick, 2000);
  setTimeout(tick, 2200);
}

async function lteSave() {
  const r = await go('lte_save', {
    mode: val('lm'), device: val('ld'), apn: val('la'), user: val('lu'), pass: val('lpw2'),
    pin: val('lpin'), auth: val('lau'), pdptype: val('lpd'), role: val('lrole'), failover: val('lfo')
  }, { reload: false });
  if (r && r.ok) {
    LTE.tab = 'overview';
    lteWatchConn(28);
  }
}

async function lteCtl(op) {
  const r = await go('lte_ctl', { op }, { reload: false });
  if (r && r.out) toast(r.out.slice(0, 200));
  if (r && r.ok && (op === 'up' || op === 'restart')) {
    lteWatchConn(26);
  } else {
    if (op === 'down') {
      if (LTE.connWatch) { clearInterval(LTE.connWatch); LTE.connWatch = null; }
      LTE.connState = null;
    }
    setTimeout(lteStatus, 3000);
    setTimeout(lteScan, 5000);
  }
}

async function lteRemove() {
  if (!confirm('Xóa cấu hình 4G?')) return;
  await go('lte_ctl', { op: 'remove' }, { reload: false });
  LTE.cfg = null; LTE.st = null; LTE.loaded = false;
  setTimeout(() => { if (page === 'lte') render(); }, 800);
}

async function lteInstall(kind) {
  if (LTE.installing) return toast('Đang cài đặt driver, hãy chờ…', true);
  const r = await go('lte_install', { kind }, { reload: false });
  if (!r || !r.ok) return;
  if (r.msg && r.msg.includes('đã được cài đầy đủ')) return;
  LTE.installing = true;
  const pr = $('#lte-log');
  if (pr) { pr.hidden = false; pr.textContent = 'Đang tải & cài đặt…'; }
  while (LTE.installing && page === 'lte') {
    await new Promise(x => setTimeout(x, 3000));
    const l = await call('/api/do', { a: 'lte_log' }).catch(() => null);
    const e = $('#lte-log'); if (!e) break;
    if (l && l.out) { e.hidden = false; e.textContent = l.out.replace(/__DONE__/, '— HOÀN TẤT —'); e.scrollTop = e.scrollHeight; }
    if (l && l.done) {
      LTE.installing = false;
      toast('Cài driver xong! Đang quét lại Card 4G…');
      await lteScan();
    }
  }
  LTE.installing = false;
}

async function lteSmsLoad() {
  LTE.smsBusy = true; LTE.smsErr = '';
  if (page === 'lte' && LTE.tab === 'sms') render();
  try {
    const r = await call('/api/do', { a: 'lte_sms_list' });
    if (r && r.ok) {
      LTE.sms = r.messages || [];
      LTE.smsStorage = r.storage || null;
      LTE.smsErr = '';
    } else {
      LTE.sms = [];
      LTE.smsErr = (r && r.error) || 'Không đọc được hộp thư SMS';
    }
  } catch (e) {
    LTE.smsErr = 'Lỗi kết nối khi đọc SMS';
  }
  LTE.smsBusy = false;
  if (page === 'lte' && LTE.tab === 'sms') render();
}

async function lteSmsSend() {
  const phone = val('sms_to'), text = val('sms_txt');
  if (!phone || !text) return toast('Nhập đủ số điện thoại và nội dung tin nhắn', true);
  const r = await go('lte_sms_send', { phone, text }, { reload: false });
  if (r && r.ok) {
    const t = $('#sms_txt'); if (t) t.value = '';
  }
}

async function lteSmsDel(index, storage = '') {
  const ask = index === 'all' ? 'Xóa toàn bộ tin nhắn SMS trong SIM/Modem?' : 'Xóa tin nhắn này?';
  const r = await go('lte_sms_del', { index, storage }, { ask, reload: false });
  if (r && r.ok) lteSmsLoad();
}

async function lteDiag() {
  LTE.diagBusy = true;
  if (page === 'lte') render();
  const r = await call('/api/do', { a: 'lte_diag' }).catch(() => null);
  LTE.diagBusy = false;
  if (r && r.ok) LTE.diag = r;
  else toast((r && r.error) || 'Không chẩn đoán được Card 4G', true);
  if (page === 'lte') render();
}

async function lteFixConn() {
  const r = await go('lte_fix_conn', {}, { reload: false });
  if (r && r.ok) {
    if (LTE.tab === 'sms') setTimeout(lteSmsLoad, 2000);
    else lteWatchConn(26);
  }
}

async function lteFixSms() {
  const r = await go('lte_fix_sms', {}, { reload: false });
  if (r && r.ok) {
    setTimeout(lteSmsLoad, 4000);
    setTimeout(lteStatus, 10000);
  }
}

async function lteUssd() {
  const code = val('ussd_code');
  if (!code) return toast('Nhập mã USSD (ví dụ *101#)', true);
  LTE.ussdBusy = true;
  if (page === 'lte' && LTE.tab === 'sms') render();
  const r = await call('/api/do', { a: 'lte_ussd', code }).catch(() => null);
  LTE.ussdBusy = false;
  if (r && r.ok) LTE.ussdOut = r.out || '(trống)';
  else {
    LTE.ussdOut = '';
    toast((r && r.error) || 'Không gửi được USSD', true);
  }
  if (page === 'lte' && LTE.tab === 'sms') render();
}

async function lteRotateIp() {
  const r = await go('lte_rotate_ip', {}, { reload: false });
  if (r && r.ok) {
    setTimeout(lteStatus, 5000);
    setTimeout(lteStatus, 14000);
  }
}

async function lteModemReboot() {
  const r = await go('lte_modem_reboot', {}, { ask: 'Khởi động lại Card 4G? Kết nối 4G sẽ tạm ngắt 15–30 giây.', reload: false });
  if (r && r.ok) setTimeout(lteRefreshAll, 15000);
}

async function lteNetMode(mode) {
  const r = await go('lte_netmode', { mode }, { reload: false });
  if (r && r.ok) setTimeout(lteStatus, 5000);
}

async function lteFixDw5821e() {
  const r = await go('lte_fix_dw5821e', {}, { ask: 'Gỡ gói usb-modeswitch để Card Dell DW5821e nhận đúng cổng MBIM/QMI & AT?', reload: false });
  if (r && r.ok) {
    setTimeout(lteRefreshAll, 3000);
  }
}

async function lteAtSend() {
  const cmd = val('at_cmd');
  if (!cmd) return toast('Nhập lệnh AT', true);
  const r = await call('/api/do', { a: 'lte_at', cmd }).catch(() => null);
  if (r && r.ok) {
    LTE.atOut = `[${r.port}] > ${cmd}\n${r.out}`;
    const el = $('#at_out'); if (el) { el.hidden = false; el.textContent = LTE.atOut; }
  } else {
    toast((r && r.error) || 'Không gửi được lệnh AT', true);
  }
}

// Wi-Fi, virtual SSIDs, radio settings, stations & Wi-Fi WAN repeater
function vWifi() {
  const d = S.data, px = d.proxies.map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join('');
  const mainNote = (S.main_wifi || []).length
    ? `<div class="card"><h2>Wi-Fi gốc mặc định</h2><div class="note" style="margin:0 0 12px">Router còn ${S.main_wifi.length} Wi-Fi gốc mặc định (default_radio). Bạn dùng Wi-Fi ảo nên có thể xóa chúng đi. <b>Lưu ý:</b> nếu đang kết nối vào router bằng chính Wi-Fi đó, bạn sẽ bị mất kết nối — hãy dùng dây LAN hoặc tạo Wi-Fi ảo trước.</div>
        <button class="btn r" onclick="go('wifi_main_remove',{},{ask:'Xóa vĩnh viễn 2 Wi-Fi gốc mặc định? Thiết bị đang dùng chúng sẽ rớt mạng.'})">Xóa Wi-Fi gốc mặc định</button></div>` : '';
  const vw = S.v_wifis.map(v => {
    const sn = subnetOf(v.ip) + '.0/24', o = d.wifi_proxies[sn] || {}, pid = typeof o == 'string' ? o : (o.proxy_id || ''), wr = typeof o == 'string' ? false : o.block_webrtc, n = S.clients.filter(c => subnetOf(c.ip) == subnetOf(v.ip));
    return `<div class="item"><div class="ih"><b style="color:var(--amb)">${esc(v.ssid)}</b><span class="tag b">${v.band == '2g' ? '2.4 GHz' : '5 GHz'}</span>${v.hidden ? '<span class="tag">Ẩn SSID</span>' : ''}${v.isolate ? '<span class="tag v">Isolation</span>' : ''}${v.disabled ? '<span class="tag r">Đang tắt</span>' : '<span class="tag g">Đang phát</span>'}<span class="mono mute">${esc(v.ip)} · ${n.length} thiết bị</span></div>
      <div class="grid g3"><div><label>SSID</label><input id="v${v.id}s" value="${esc(v.ssid)}"></div><div><label>Bảo mật</label><select id="v${v.id}e">${['psk2', 'sae', 'none'].map(e => `<option value="${e}" ${v.enc == e ? 'selected' : ''}>${{ psk2: 'WPA2', sae: 'WPA3', none: 'Mở' }[e]}</option>`).join('')}</select></div><div><label>Mật khẩu</label><div class="row" style="flex-wrap:nowrap"><input type="password" id="v${v.id}k" value="${esc(v.key)}"><button class="btn g s n" onclick="tg('v${v.id}k')">Hiện</button></div></div>
      <div><label>Proxy</label><select id="v${v.id}x"><option value="">Không proxy</option>${d.proxies.map(p => `<option value="${p.id}" ${p.id == pid ? 'selected' : ''}>${esc(p.name)}</option>`).join('')}</select></div>
      <div><label>Giới hạn số thiết bị (0 = không giới hạn)</label><input id="v${v.id}m" type="number" inputmode="numeric" min="0" max="128" value="${esc(v.maxassoc || 0)}"></div></div>
      <div class="row" style="margin-top:12px"><label class="chk n" style="margin:0"><input type="checkbox" id="v${v.id}w" ${wr ? 'checked' : ''}>Chặn WebRTC</label><label class="chk n" style="margin:0"><input type="checkbox" id="v${v.id}h" ${v.hidden ? 'checked' : ''}>Ẩn SSID</label><label class="chk n" style="margin:0"><input type="checkbox" id="v${v.id}i" ${v.isolate ? 'checked' : ''}>Client isolation</label></div>
      ${advBlock('v' + v.id, v, (d.vsched || {})[v.id])}
      <div class="row acts"><button class="btn s n" onclick="go('vwifi_edit',{id:'${v.id}',ssid:val('v${v.id}s'),enc:val('v${v.id}e'),pwd:val('v${v.id}k'),proxy:val('v${v.id}x'),webrtc:val('v${v.id}w'),hidden:val('v${v.id}h'),isolate:val('v${v.id}i'),maxassoc:val('v${v.id}m'),...advGet('v${v.id}')})">Lưu</button>
      <button class="btn s g n" onclick="go('vwifi_toggle',{id:'${v.id}',on:${v.disabled ? 'true' : 'false'}})">${v.disabled ? 'Bật phát' : 'Tắt phát'}</button>
      <button class="btn s r n" onclick="go('vwifi_del',{id:'${v.id}'},{ask:'Xóa Wi-Fi ảo này? Thiết bị đang kết nối sẽ rớt mạng.'})">Xóa</button></div></div>`;
  }).join('');
  return `${mainNote}
    ${radioCard()}
    <div class="card"><h2>Tạo Wi-Fi ảo (subnet độc lập)</h2>
      <div class="grid g3"><div><label>SSID</label><input id="nvs"></div><div><label>Bảo mật</label><select id="nve"><option value="psk2">WPA2</option><option value="sae">WPA3</option><option value="none">Mở</option></select></div><div><label>Mật khẩu</label><input type="password" id="nvp" placeholder="≥ 8 ký tự"></div>
      <div><label>Băng tần</label><select id="nvb"><option value="2g">2.4 GHz</option><option value="5g">5 GHz</option></select></div><div><label>Proxy</label><select id="nvx"><option value="">Không proxy</option>${px}</select></div><div><label>Giả lập MAC hãng</label><select id="nvm"><option value="random">Ngẫu nhiên</option><option value="apple">Apple</option><option value="samsung">Samsung</option><option value="huawei">Huawei</option><option value="cisco">Cisco</option></select></div>
      <div><label>Giới hạn số thiết bị (0 = không)</label><input id="nvma" type="number" inputmode="numeric" min="0" max="128" value="0"></div></div>
      <div class="row" style="margin-top:12px"><label class="chk n" style="margin:0"><input type="checkbox" id="nvi" checked>Client isolation</label><label class="chk n" style="margin:0"><input type="checkbox" id="nvw" checked>Chặn WebRTC</label><label class="chk n" style="margin:0"><input type="checkbox" id="nvh">Ẩn SSID</label></div>
      ${advBlock('nv', {})}
      <div class="row" style="margin-top:8px"><button class="btn a n" onclick="go('vwifi_add',{ssid:val('nvs'),enc:val('nve'),pwd:val('nvp'),band:val('nvb'),proxy:val('nvx'),vendor:val('nvm'),isolate:val('nvi'),webrtc:val('nvw'),hidden:val('nvh'),maxassoc:val('nvma'),...advGet('nv')})">Tạo & phát mạng</button></div>
    </div>
    <div class="card"><h2>Danh sách Wi-Fi ảo <span>${S.v_wifis.length}</span></h2>${vw || '<span class="mute">Chưa có Wi-Fi ảo.</span>'}</div>
    <div class="card" id="stn-box">${stnHTML()}</div>`;
}
function tg(id) { const e = document.getElementById(id); e.type = e.type == 'password' ? 'text' : 'password' }



const CH2 = ['auto', ...Array.from({ length: 13 }, (_, i) => String(i + 1))];
const CH5 = ['auto', '36', '40', '44', '48', '52', '56', '60', '64', '100', '104', '108', '112', '116', '120', '124', '128', '132', '136', '140', '144', '149', '153', '157', '161', '165'];
const TXP = { 8: 'low', 14: 'mid', 20: 'high' };
const fmtMB = m => m >= 1024 ? (m / 1024).toFixed(m % 1024 ? 1 : 0) + ' GB' : m + ' MB';
function radioCard() {
  const rs = S.radios || [];
  if (!rs.length) return '';
  const body = rs.map(r => {
    const g5 = r.band == '5g', chs = g5 ? CH5 : CH2;
    const hts = [...new Set(['', ...(g5 ? ['VHT20', 'VHT40', 'VHT80', 'HE20', 'HE40', 'HE80'] : ['HT20', 'HT40']), r.htmode])].filter(x => x !== undefined);
    const preset = r.txpower === '' ? '' : (TXP[r.txpower] || 'custom'), id = r.id;
    return `<div class="item"><div class="ih"><b>${g5 ? '5 GHz' : '2.4 GHz'}</b><span class="tag b">${esc(id)}</span>${r.disabled ? '<span class="tag r">Đang tắt</span>' : '<span class="tag g">Đang bật</span>'}<span class="mono mute">kênh ${esc(r.channel)} · ${esc(r.htmode || 'mặc định')} · ${r.txpower ? esc(r.txpower) + ' dBm' : 'công suất tối đa'}</span></div>
      <div class="grid g3">
        <div><label>Kênh</label><select id="rc_${id}">${(chs.includes(String(r.channel)) ? chs : [...chs, String(r.channel)]).map(c => `<option value="${c}" ${c == r.channel ? 'selected' : ''}>${c == 'auto' ? 'Tự động' : c}</option>`).join('')}</select></div>
        <div><label>Độ rộng kênh</label><select id="rh_${id}">${hts.map(h => `<option value="${h}" ${h == r.htmode ? 'selected' : ''}>${h || 'Mặc định'}</option>`).join('')}</select></div>
        <div><label>Công suất / độ phủ sóng</label><select id="rt_${id}" onchange="$('#rtc_${id}').disabled=this.value!='custom'"><option value="" ${preset == '' ? 'selected' : ''}>Tối đa (mặc định)</option><option value="high" ${preset == 'high' ? 'selected' : ''}>Cao — 20 dBm</option><option value="mid" ${preset == 'mid' ? 'selected' : ''}>Vừa — 14 dBm</option><option value="low" ${preset == 'low' ? 'selected' : ''}>Thấp — 8 dBm (phủ nhỏ)</option><option value="custom" ${preset == 'custom' ? 'selected' : ''}>Tùy chỉnh…</option></select></div>
        <div><label>Công suất tùy chỉnh (1–30 dBm)</label><input id="rtc_${id}" type="number" inputmode="numeric" min="1" max="30" value="${preset == 'custom' ? esc(r.txpower) : ''}" ${preset == 'custom' ? '' : 'disabled'}></div>
        <div><label>Mã quốc gia</label><input id="rk_${id}" value="${esc(r.country)}" placeholder="VN" maxlength="2"></div>
        <div><label>Beacon interval (ms, trống = mặc định)</label><input id="rb_${id}" type="number" inputmode="numeric" min="40" max="1000" value="${esc(r.beacon)}"></div>
      </div>
      <div class="row" style="margin-top:10px"><label class="chk n" style="margin:0"><input type="checkbox" id="rn_${id}" ${r.noscan ? 'checked' : ''}>Không quét coexistence (noscan, giữ kênh 40 MHz ở 2.4G)</label><label class="chk n" style="margin:0"><input type="checkbox" id="rl_${id}" ${r.legacy ? 'checked' : ''}>Hỗ trợ tốc độ cũ 802.11b</label></div>
      <div id="rbest_${id}" class="hint"></div>
      <div class="row acts"><button class="btn s n" onclick="radioSave('${id}')">Lưu radio</button><button class="btn s g n" onclick="bestCh('${id}','${g5 ? '5g' : '2g'}')">Gợi ý kênh ít nhiễu</button></div></div>`;
  }).join('');
  return `<div class="card"><h2>Kênh &amp; độ phủ sóng (radio)</h2><p class="hint" style="margin-top:0">Áp dụng cho mọi Wi-Fi (gốc và ảo) trên băng tần đó. Đổi sẽ làm Wi-Fi khởi động lại vài giây. Công suất thấp giúp giảm nhiễu khi router ở nơi đông Wi-Fi; công suất cao phủ xa hơn nhưng thiết bị yếu có thể "nghe thấy" router mà không gửi ngược lại được.</p>${body}</div>`;
}
async function radioSave(id) {
  const sel = val('rt_' + id);
  await go('radio_save', { radio: id, channel: val('rc_' + id), htmode: val('rh_' + id), txpower: sel == 'custom' ? val('rtc_' + id) : sel, country: val('rk_' + id), beacon: val('rb_' + id), noscan: val('rn_' + id), legacy: val('rl_' + id) },
    { ask: 'Lưu cấu hình radio? Wi-Fi sẽ khởi động lại vài giây, thiết bị đang kết nối có thể rớt tạm thời.' });
}
async function bestCh(id, band) {
  const e = $('#rbest_' + id); e.textContent = 'Đang quét sóng xung quanh (vài giây)…';
  const r = await call('/api/do', { a: 'wifi_best', band }).catch(() => null);
  if (!r || !r.ok) { e.textContent = (r && r.error) || 'Không quét được'; return; }
  const cnt = Object.entries(r.count).map(([c, n]) => `kênh ${c}: ${n} Wi-Fi`).join(' · ');
  e.innerHTML = `Thấy ${r.aps} Wi-Fi xung quanh (${esc(cnt)}). Kênh ít nhiễu nhất: <b style="color:var(--sig)">${r.best}</b> <button class="btn s g n" onclick="document.getElementById('rc_${id}').value='${r.best}'">Dùng kênh ${r.best}</button>`;
}
function advBlock(p, o, sc) {
  o = o || {}; sc = sc || { on: false, days: [0, 1, 2, 3, 4, 5, 6], start: '23:00', end: '06:00' };
  const mf = o.macfilter || '';
  return `<details class="gd" style="margin-top:12px"><summary>Tùy chọn nâng cao &amp; lịch phát Wi-Fi</summary><div class="bd">
    <div class="grid g3">
      <div><label>PMF (802.11w)</label><select id="${p}_pmf"><option value="" ${!o.pmf ? 'selected' : ''}>Mặc định</option><option value="0" ${o.pmf == '0' ? 'selected' : ''}>Tắt</option><option value="1" ${o.pmf == '1' ? 'selected' : ''}>Tùy chọn</option><option value="2" ${o.pmf == '2' ? 'selected' : ''}>Bắt buộc</option></select></div>
      <div><label>DTIM (1–255, trống = mặc định)</label><input id="${p}_dtim" type="number" inputmode="numeric" min="1" max="255" value="${esc(o.dtim || '')}"></div>
      <div><label>Lọc MAC</label><select id="${p}_mf"><option value="" ${!mf ? 'selected' : ''}>Tắt</option><option value="allow" ${mf == 'allow' ? 'selected' : ''}>Chỉ cho phép các MAC bên dưới</option><option value="deny" ${mf == 'deny' ? 'selected' : ''}>Cấm các MAC bên dưới</option></select></div>
    </div>
    <label class="chk" style="margin-top:10px"><input type="checkbox" id="${p}_wmm" ${o.wmm === false ? '' : 'checked'}>WMM (ưu tiên đa phương tiện, nên bật; một số chuẩn 802.11n/ac/ax yêu cầu)</label>
    <div class="f"><label>Danh sách MAC (mỗi dòng / dấu phẩy một MAC)</label><textarea id="${p}_ml" rows="3" placeholder="AA:BB:CC:DD:EE:FF">${esc((o.maclist || []).join('\n'))}</textarea></div>
    <label class="chk"><input type="checkbox" id="${p}_so" ${sc.on ? 'checked' : ''}>Lịch TẮT phát Wi-Fi này tự động</label>
    <div class="days" style="margin-bottom:10px">${DAYS.map((x, i) => `<label><input type="checkbox" class="${p}_d" value="${i}" ${(sc.days || []).includes(i) ? 'checked' : ''}><span>${x}</span></label>`).join('')}</div>
    <div class="grid g2" style="gap:10px"><div><label>Tắt từ</label><input type="time" id="${p}_ss" value="${esc(sc.start || '23:00')}"></div><div><label>Bật lại lúc</label><input type="time" id="${p}_se" value="${esc(sc.end || '06:00')}"></div></div>
    <p class="hint">Lọc MAC "chỉ cho phép" với danh sách trống sẽ không bật. Lịch hỗ trợ qua đêm (23:00 → 06:00 tính từ ngày bắt đầu). Bấm Lưu / Tạo ở phía dưới để áp dụng.</p></div></details>`;
}
function advGet(p) {
  return {
    pmf: val(p + '_pmf'), dtim: val(p + '_dtim'), wmm: val(p + '_wmm'), macfilter: val(p + '_mf'), maclist: val(p + '_ml'),
    sched: { on: val(p + '_so'), days: [...document.querySelectorAll('.' + p + '_d:checked')].map(x => +x.value), start: val(p + '_ss'), end: val(p + '_se') }
  };
}
const STN = { d: null };
const sigBars = s => s == null ? 0 : s >= -55 ? 5 : s >= -65 ? 4 : s >= -75 ? 3 : s >= -85 ? 2 : 1;
function stnHTML() {
  const d = STN.d;
  if (!d) return '<h2>Thiết bị đang kết nối Wi-Fi</h2><span class="mute">Đang tải…</span>';
  const rows = d.map(x => `<tr><td><b>${esc(x.name || x.mac)}</b><div class="mono mute" style="font-size:11px">${esc(x.ip || '')} ${esc(x.mac)}</div></td><td>${esc(x.ssid)}</td>
    <td>${bars(sigBars(x.signal))}<span class="mono">${x.signal != null ? x.signal + ' dBm' : '—'}</span></td>
    <td class="mono">${x.rx ? '↓' + Math.round(x.rx / 1000) : '—'} / ${x.tx ? '↑' + Math.round(x.tx / 1000) : '—'} Mbps</td>
    <td><div class="row" style="flex-wrap:nowrap"><button class="btn s g n" onclick="stnKick('${x.mac}','${esc(x.ifname)}',0)">Đá</button><button class="btn s r n" onclick="stnKick('${x.mac}','${esc(x.ifname)}',300)">Đá + cấm 5 phút</button></div></td></tr>`).join('');
  return `<h2>Thiết bị đang kết nối Wi-Fi <span>${d.length} <button class="btn s g n" onclick="stnLoad()">Làm mới</button></span></h2>
    <div class="tbl"><table><tr><th>Thiết bị</th><th>Wi-Fi</th><th>Tín hiệu</th><th>Tốc độ liên kết</th><th></th></tr>${rows || '<tr><td colspan=5 class="mute">Chưa có thiết bị nào kết nối Wi-Fi.</td></tr>'}</table></div>
    <p class="hint">Tự làm mới mỗi 8 giây. Tín hiệu tốt hơn -65 dBm là ổn; yếu hơn -80 dBm thường chập chờn.</p>`;
}
async function stnLoad() {
  const r = await call('/api/do', { a: 'wifi_stations' }).catch(() => null);
  if (r && r.ok) { STN.d = r.stations; const e = $('#stn-box'); if (e && page == 'wifi') e.innerHTML = stnHTML(); }
}
async function stnKick(mac, ifname, ban) {
  if (!confirm(ban ? 'Đá thiết bị này và cấm kết nối lại 5 phút?' : 'Đá thiết bị này khỏi Wi-Fi? (nó có thể tự kết nối lại)')) return;
  await go('wifi_kick', { mac, ifname, ban }, { reload: false });
  setTimeout(stnLoad, 1500);
}
setInterval(() => { if (S && page == 'wifi' && !document.hidden) stnLoad(); }, 8000);



function wanEditOpen() {
  const w = S.wifi_wan; if (!w) return;
  modal(`<h2>Sửa kết nối Wi-Fi thu sóng</h2>
    <div class="f"><label>Tên Wi-Fi (SSID)</label><input id="we_s" value="${esc(w.ssid)}"></div>
    <div class="f"><label>Mật khẩu mới (để trống = giữ mật khẩu cũ)</label><input id="we_p" type="password" autocomplete="off"></div>
    <label class="chk"><input type="checkbox" id="we_o" ${w.open ? 'checked' : ''}>Mạng không có mật khẩu</label>
    <p class="hint">Muốn đổi sang băng tần khác (2.4G ↔ 5G) thì hãy Xóa kết nối rồi quét và nối lại.</p>
    <div class="row" style="margin-top:14px"><button class="btn n" onclick="wanEditSave()">Lưu & nối lại</button><button class="btn g n" onclick="closeModal()">Đóng</button></div>`);
}
async function wanEditSave() {
  const r = await go('wifi_wan_edit', { ssid: val('we_s'), pwd: val('we_p'), open: val('we_o') });
  if (r && r.ok) closeModal();
}



let WSCAN = [];
async function scanWifiWan() {
  const b = val('w_scan_band'), res = $('#w_scan_res');
  res.innerHTML = '<span class="mute">Đang quét khu vực xung quanh...</span>';
  const r = await go('wifi_scan', { band: b }, { reload: false });
  if (r && r.ok) {
    WSCAN = r.aps || [];
    if (!WSCAN.length) { res.innerHTML = '<span class="mute">Không tìm thấy Wi-Fi nào.</span>'; return; }
    res.innerHTML = '<div class="grid g2">' + WSCAN.map((ap, i) => `<div class="item px" style="display:flex; justify-content:space-between; align-items:center">
        <div style="flex:1; min-width:0; margin-right:10px">
          <b style="display:flex;align-items:center;gap:6px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${ap.enc ? `<span class="ic mute">${ico('lock', 13)}</span>` : ''}${esc(ap.ssid)}</b>
          <span class="mute" style="font-size:12px">Tín hiệu: ${esc(ap.signal)} dBm (${esc(ap.quality)}%)</span>
        </div>
        <button class="btn s g n" onclick="connectWifiWan(${i}, '${b === '5g' ? '5g' : '2g'}')">Nối</button>
      </div>`).join('') + '</div>';
  } else {
    res.innerHTML = '<span style="color:var(--red)">Lỗi khi quét Wi-Fi.</span>';
  }
}

async function connectWifiWan(i, band) {
  const ap = WSCAN[i]; if (!ap) return;
  if (S && S.wifi_wan) {
    alert('Lỗi: Bạn phải "Xóa kết nối" Wi-Fi đang thu hiện tại ở bên trên trước khi kết nối mạng mới!');
    return;
  }
  const pwd = prompt(`Nhập mật khẩu cho Wi-Fi: ${ap.ssid}\n(Để trống nếu mạng không có mật khẩu)`);
  if (pwd === null) return;
  toast('Đang cấu hình WAN ảo, vui lòng đợi...');
  const r = await go('wifi_wan', { ssid: ap.ssid, pwd, band });
  if (r && r.ok) setTimeout(() => location.reload(), 5000);
}


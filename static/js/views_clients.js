// Dashboard, realtime polling, connected clients & per-device routing

function spark(id, series, max, cols) {
  const c = document.getElementById(id); if (!c) return;
  const dpr = devicePixelRatio || 1, w = c.clientWidth, h = c.clientHeight; c.width = w * dpr; c.height = h * dpr;
  const x = c.getContext('2d'); x.scale(dpr, dpr);
  x.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue('--line').trim() || '#ffffff10'; x.lineWidth = 1;
  for (let i = 1; i < 4; i++) { x.beginPath(); x.moveTo(0, h * i / 4); x.lineTo(w, h * i / 4); x.stroke() }
  series.forEach((d, k) => {
    if (d.length < 2) return;
    const st = w / 59;
    x.beginPath();
    d.forEach((v, i) => { const px = w - (d.length - 1 - i) * st, py = h - 2 - Math.min(v / max, 1) * (h - 6); i ? x.lineTo(px, py) : x.moveTo(px, py) });
    x.strokeStyle = cols[k]; x.lineWidth = 2; x.stroke();
    x.lineTo(w, h); x.lineTo(w - (d.length - 1) * st, h); x.fillStyle = cols[k] + '22'; x.fill();
  });
}
function drawAll() {
  spark('c-cpu', [H.cpu], 100, ['#3df5a0']); spark('c-ram', [H.ram], 100, ['#6cb6ff']);
  const m = Math.max(1e4, ...H.rx, ...H.tx); spark('c-net', [H.rx, H.tx], m, ['#3df5a0', '#ffb547']);
  const r = RT[RT.length - 1];
  if (r && $('#t-cpu')) {
    $('#t-cpu').textContent = r.cpu + '%'; $('#t-ram').textContent = r.ram + '% · ' + r.ram_t;
    $('#t-net').innerHTML = `<span style="color:var(--sig)">↓ ${bytes(r.rx)}/s</span> &nbsp; <span style="color:var(--amb)">↑ ${bytes(r.tx)}/s</span> &nbsp; <span class="mute">Σ ${bytes(r.rx_total)} / ${bytes(r.tx_total)}</span>`;
  }
}
const pingTxt = p => p == null ? '—' : p < 0 ? 'Mất mạng' : p + ' ms';
const pingCol = p => p == null ? 'var(--mute)' : p < 0 ? 'var(--red)' : p < 60 ? 'var(--sig)' : p < 150 ? 'var(--amb)' : 'var(--red)';
async function poll() {
  if (!S || document.hidden) return;
  try {
    const r = await call('/api/realtime'); RT.push(r); if (RT.length > 60) RT.shift();
    ['cpu', 'ram', 'rx', 'tx'].forEach(k => { H[k].push(r[k]); if (H[k].length > 60) H[k].shift() });
    if (r.lte_dash) {
      S.lte_dash = r.lte_dash;
      updLtePills(r.lte_dash);
    }
    if (page == 'dash') {
      drawAll();
      $('#s-up').textContent = dur(r.uptime); $('#s-eng').innerHTML = engHTML(r); $('#s-load').textContent = 'load ' + r.load.join(' ');
      $('#s-temp').textContent = r.temp != null ? r.temp + '°C' : 'N/A';
      $('#s-cl').innerHTML = `${r.clients} <span class="mute" style="font-size:14px">/ ${r.conns}</span>`;
      const pg = $('#s-ping'); if (pg) { pg.textContent = pingTxt(r.ping); pg.style.color = pingCol(r.ping); }
      const ldEl = $('#s-lte-dash'); if (ldEl && r.lte_dash) ldEl.innerHTML = lteDashCardHTML(r.lte_dash);
    }
  } catch (e) {}
}
function lteDashCardHTML(ld) {
  if (!ld || (!ld.present && !ld.dw5821e_conflict && !ld.sms_total)) return '';
  const b = ld.bars || 0;
  const bHtml = typeof bars === 'function' ? bars(b) : '';
  const qHtml = typeof sigQuality === 'function' ? sigQuality(b) : '';
  const latest = ld.sms_latest;
  const conflictBanner = ld.dw5821e_conflict
    ? `<div class="note" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
         <span>⚠️ <b>Dell DW5821e</b> bị xung đột với <b>usb-modeswitch</b> nên chưa nhận card.</span>
         <button class="btn s a n" onclick="lteFixDw5821e()">🔧 Gỡ usb-modeswitch ngay</button>
       </div>` : '';
  const smsPreview = latest
    ? `<div class="item" style="margin:0;cursor:pointer" onclick="openLteSms()">
         <div class="ih" style="justify-content:space-between;margin-bottom:4px">
           <span>✉ <b>${esc(latest.sender || 'SMS')}</b> ${ld.sms_unread > 0 ? `<span class="tag a">${ld.sms_unread} tin mới</span>` : `<span class="tag">${ld.sms_total} SMS</span>`}</span>
           <span class="mono mute" style="font-size:11px">${esc(latest.time || '')}</span>
         </div>
         <div class="mute" style="font-size:12.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(latest.text || '')}</div>
       </div>`
    : `<div class="item" style="margin:0;cursor:pointer" onclick="openLteSms()">
         <span class="mute">✉ Hộp thư SMS: ${ld.sms_total || 0} tin nhắn (bấm để xem / gửi SMS &amp; USSD)</span>
       </div>`;
  return `<div class="card">
    <h2>Sóng 4G / Card di động &amp; Thông báo SMS
      <span class="row n" style="gap:6px">
        <button class="btn s b n" onclick="lteRotateIp()">🔄 Đổi IP 4G</button>
        <button class="btn s ${ld.sms_unread > 0 ? 'a' : 'g'} n" onclick="openLteSms()">✉ SMS${ld.sms_unread > 0 ? ` (${ld.sms_unread} mới)` : ''}</button>
        <button class="btn s g n" onclick="setPage('lte')">Chi tiết Card 4G</button>
      </span>
    </h2>
    ${conflictBanner}
    <div class="grid g2" style="align-items:center">
      <div>
        <div class="row" style="margin-bottom:8px;gap:6px">
          <span class="pill n ${ld.up ? 'up' : 'dn'}">${ld.up ? '4G đang kết nối' : '4G chờ kết nối'}</span>
          <span style="display:inline-flex;align-items:center;gap:6px;font:700 14px var(--mono)">${bHtml} ${b}/5</span>
          ${qHtml}
          ${ld.net_type ? `<span class="tag b">${esc(ld.net_type)}${ld.band ? ' · ' + esc(ld.band) : ''}</span>` : ''}
        </div>
        <div class="mono mute" style="font-size:12px">
          ${ld.operator ? `<b>${esc(ld.operator)}</b> · ` : ''}RSRP ${ld.rsrp != null ? ld.rsrp + ' dBm' : '—'} · SINR ${ld.sinr != null ? ld.sinr + ' dB' : '—'}${ld.ip ? ' · IP ' + esc(ld.ip) : ''}${ld.imei ? '<br>IMEI: ' + esc(ld.imei) : ''}${ld.model ? ' · ' + esc(ld.model) : ''}
        </div>
      </div>
      <div>${smsPreview}</div>
    </div>
  </div>`;
}

function vDash() {
  const s = S.sys, r = RT[RT.length - 1] || {}, ld = r.lte_dash || S.lte_dash;
  return `<div class="grid g4" style="margin-bottom:16px">
    <div class="card stat"><div class="k">${s.wan_name == 'wwan' ? 'WAN IP (4G USB)' : 'WAN IP'}</div><div class="v" style="font-size:19px">${esc(s.wan_ip || '—')}</div><div class="s">${esc(s.wan_name == 'wwan' ? '4G' : s.wan_proto.toUpperCase())} · GW ${esc(s.gateway || '—')}</div></div>
    <div class="card stat"><div class="k">Độ trễ Internet</div><div class="v" id="s-ping" style="color:${pingCol(r.ping)}">${pingTxt(r.ping)}</div><div class="s">TCP tới 1.1.1.1</div></div>
    <div class="card stat"><div class="k">Uptime</div><div class="v" id="s-up">${r.uptime ? dur(r.uptime) : '—'}</div><div class="s" id="s-load">load ${(r.load || []).join(' ')}</div></div>
    <div class="card stat"><div class="k">Nhiệt độ CPU</div><div class="v" id="s-temp">${r.temp != null ? r.temp + '°C' : 'N/A'}</div><div class="s">thermal_zone0</div></div>
    <div class="card stat"><div class="k">Thiết bị / Kết nối</div><div class="v" id="s-cl">${r.clients ?? S.clients.length} <span class="mute" style="font-size:14px">/ ${r.conns ?? 0}</span></div><div class="s">clients / conntrack</div></div>
  </div>
  <div id="s-lte-dash">${lteDashCardHTML(ld)}</div>
  <div class="grid g2" style="margin-bottom:16px">
    <div class="card"><h2>CPU <b id="t-cpu" style="color:var(--sig)">0%</b></h2><canvas id="c-cpu"></canvas></div>
    <div class="card"><h2>RAM <b id="t-ram" style="color:var(--blue)">0%</b></h2><canvas id="c-ram"></canvas></div>
  </div>
  <div class="card"><h2>Lưu lượng WAN <span id="t-net" class="mono"></span></h2><canvas id="c-net" style="height:150px"></canvas></div>
  <div class="grid g2">
    <div class="card"><h2>Thiết bị dùng nhiều băng thông <button class="btn s g n" onclick="setPage('clients')">Xem tất cả</button></h2><div id="top-dev"></div></div>
    <div class="card"><h2>Proxy Engine</h2><div id="s-eng">${engHTML(r)}</div>
      <div class="row" style="margin-top:14px"><button class="btn g s n" onclick="go('restart_proxy',{},{ask:'Khởi động lại Proxy Engine?'})">Restart Proxy</button><button class="btn g s n" onclick="setPage('route')">Định tuyến</button><button class="btn g s n" onclick="setPage('proxy')">Kho proxy</button></div></div>
  </div>
  <div class="card"><h2>Sự kiện gần đây</h2>${(S.events || []).length ? '<pre style="max-height:200px;margin-top:0">' + (S.events || []).slice().reverse().map(e => new Date(e.t * 1000).toLocaleTimeString('vi-VN', { hour12: false }) + '  ' + esc(e.m)).join('\n') + '</pre>' : '<span class="mute">Chưa có sự kiện (thiết bị mới, xoay proxy, đổi đường ra Internet...).</span>'}</div>
  <div class="card"><h2>Thông tin hệ thống</h2><div class="tbl"><table class="mono"><tr><td class="mute">Thiết bị</td><td>${esc(s.model || '—')}</td></tr><tr><td class="mute">Firmware</td><td>${esc(s.release)}</td></tr><tr><td class="mute">Đường ra Internet</td><td>${s.wan_name == 'wwan' ? 'USB 4G (' + esc(s.wan_dev) + ')' : 'WAN cáp (' + esc(s.wan_dev || '—') + ')'}</td></tr><tr><td class="mute">LAN IP</td><td>${esc(s.lan_ip)}</td></tr><tr><td class="mute">DNS hiện tại</td><td>${esc((s.dns || []).join(', ') || '—')}</td></tr><tr><td class="mute">Giờ hệ thống</td><td>${esc(s.time)}</td></tr><tr><td class="mute">Mã thiết bị</td><td>${esc(s.device_id || '')}</td></tr><tr><td class="mute">Kiểm tra bản quyền qua</td><td>${esc(s.lic_route || 'Trực tiếp')}</td></tr><tr><td class="mute">Bản quyền</td><td><b style="color:var(--sig)">${esc(s.lic_text || '')}</b></td></tr></table></div></div>`;
}
function updTop() {
  const e = $('#top-dev'); if (!e || !S) return;
  const list = S.clients.map(c => ({ c, t: TR[c.ip] || { rxs: 0, txs: 0, rx: 0, tx: 0 } })).sort((a, b) => (b.t.rxs + b.t.txs) - (a.t.rxs + a.t.txs)).slice(0, 5);
  const mx = Math.max(1, ...list.map(x => x.t.rxs + x.t.txs));
  e.innerHTML = list.length ? list.map(x => {
    const m = (S.data.devices || {})[x.c.mac] || {};
    return `<div style="margin-bottom:12px"><div class="row" style="gap:6px"><b style="min-width:0">${esc(m.alias || x.c.name)}</b><span class="mono mute n">${esc(x.c.ip)}</span><span class="mono n"><span style="color:var(--sig)">↓${bytes(x.t.rxs)}/s</span> <span style="color:var(--amb)">↑${bytes(x.t.txs)}/s</span></span></div><div class="prog" style="margin:6px 0 0"><i style="width:${Math.round((x.t.rxs + x.t.txs) / mx * 100)}%"></i></div></div>`;
  }).join('') : '<span class="mute">Chưa có thiết bị.</span>';
}


async function pollTraffic() {
  if (!S || document.hidden || !(page == 'clients' || page == 'dash')) return;
  try {
    const r = await call('/api/traffic');
    TR = r.traffic || {}; S.sched = r.sched || S.sched; S.quota = r.quota || S.quota;
    if (page == 'clients') updTraffic();
    if (page == 'dash') updTop();
  } catch (e) {}
}
function updTraffic() {
  if (!S) return;
  S.clients.forEach(c => {
    const el = document.getElementById(ipKey(c.ip)); if (!el) return;
    const t = TR[c.ip];
    el.innerHTML = t
      ? `<span style="color:var(--sig)">↓ ${bytes(t.rxs)}/s</span><span style="color:var(--amb)">↑ ${bytes(t.txs)}/s</span><span>Σ ↓${bytes(t.rx)} ↑${bytes(t.tx)}</span><span>${t.c} kết nối</span>`
      : '<span>Đang thu thập số liệu…</span>';
  });
}


const vwOf = ip => S.v_wifis.find(v => v.ip && subnetOf(v.ip) == subnetOf(ip));
function lockedIp(ip) {
  const wp = S.data.wifi_proxies || {};
  return Object.entries(wp).some(([sn, v]) => ip.startsWith(sn.split('.0/24')[0] + '.') && (typeof v == 'string' ? v : (v.proxy_id || v.block_webrtc)));
}
function devCard(c, i) {
  const d = S.data, rule = d.rules[c.mac] || {}, meta = (d.devices || {})[c.mac] || {}, blk = d.blocked.includes(c.mac), sa = (S.sched || []).includes(c.mac);
  const v = vwOf(c.ip), lk = lockedIp(c.ip), has = S.leases.some(l => (l.mac || '').toUpperCase() == c.mac), id = 'r' + i;
  const nm = meta.alias || c.name, sc = meta.sched && meta.sched.on;
  const gl = d.settings.global_on, sel = gl ? (rule.ip ? (rule.use_proxy ? '1' : '0') : '2') : (rule.use_proxy ? '1' : '0');
  const tags = [
    v ? `<span class="tag b">${esc(v.ssid)}</span>` : '<span class="tag">LAN</span>',
    has ? '<span class="tag g">IP tĩnh</span>' : '',
    meta.isolate ? '<span class="tag v">Cô lập</span>' : '',
    sc ? `<span class="tag a">Lịch ${esc(meta.sched.start)}–${esc(meta.sched.end)}</span>` : '',
    sa ? '<span class="tag r">Đang chặn theo lịch</span>' : '',
    meta.quota ? `<span class="tag ${(S.quota || []).includes(c.mac) ? 'r' : 'a'}">${(S.quota || []).includes(c.mac) ? 'Hết hạn mức' : 'Hạn mức ' + fmtMB(meta.quota) + '/ngày'}</span>` : '',
    blk ? '<span class="tag r">Đã chặn</span>' : '',
    rule.use_proxy && (!rule.proxy_id || !(S.running_proxies || []).includes(rule.proxy_id)) ? '<span class="tag r">Khóa chống lộ IP (Proxy lỗi)</span>' : (rule.use_proxy ? '<span class="tag g">Qua proxy</span>' : ''),
    rule.auto ? '<span class="tag a">Tự gán</span>' : ''
  ].join('');
  const routing = lk
    ? `<div class="note" style="margin:0 0 10px">Định tuyến khóa theo Wi-Fi ảo ${esc(v ? v.ssid : '')} (đổi ở trang Wi-Fi).</div>`
    : `<div class="row" style="margin-bottom:10px">
        <select id="${id}u" onchange="ruleChg('${id}')">${gl ? `<option value="2" ${sel == '2' ? 'selected' : ''}>Theo toàn mạng</option><option value="0" ${sel == '0' ? 'selected' : ''}>Mạng gốc (bỏ qua proxy)</option>` : `<option value="0" ${sel == '0' ? 'selected' : ''}>Mạng gốc</option>`}<option value="1" ${sel == '1' ? 'selected' : ''}>Qua proxy</option></select>
        <select id="${id}p" ${sel == '1' ? '' : 'disabled'}><option value="">— proxy —</option>${d.proxies.map(p => `<option value="${p.id}" ${p.id == rule.proxy_id ? 'selected' : ''}>${esc(p.name)}</option>`).join('')}</select>
      </div>`;
  return `<div class="dev ${blk || sa ? 'blk' : ''}" data-q="${esc((nm + ' ' + c.ip + ' ' + c.mac).toLowerCase())}" data-px="${rule.use_proxy || lk ? '1' : '0'}" data-blk="${blk || sa ? '1' : '0'}">
    <div class="hd"><div class="av">${esc((nm || '?').trim().charAt(0).toUpperCase() || '?')}</div>
      <div class="nm"><b>${esc(nm)}</b><span class="mono mute">${esc(c.ip)} · ${esc(c.mac)}</span></div>
      <button class="btn s g n" title="Đổi tên" onclick="renameDev(${i})">✎</button></div>
    <div class="tags">${tags}</div>
    <div class="tf" id="${ipKey(c.ip)}"><span>Đang thu thập số liệu…</span></div>
    ${routing}${rotHtml(c, i, rule, lk)}
    <div class="row" style="margin-bottom:6px">
      ${lk ? '' : `<label class="chk n" style="margin:0"><input type="checkbox" id="${id}w" ${rule.block_webrtc ? 'checked' : ''}>Chặn WebRTC</label>`}
      <label class="chk n" style="margin:0"><input type="checkbox" id="${id}i" ${meta.isolate ? 'checked' : ''}>Cô lập thiết bị</label>
      <button class="btn s n" onclick="saveRule(${i})">Áp dụng</button>
    </div>
    <div class="row acts">
      <button class="btn s ${blk ? 'g' : 'r'} n" onclick="go('block',{mac:'${c.mac}'})">${blk ? 'Bỏ chặn' : 'Chặn'}</button>
      <button class="btn s b n" onclick="schedOpen('${c.mac}')">⏱ Hẹn giờ chặn</button>
      <button class="btn s b n" onclick="quotaOpen('${c.mac}')">📊 Hạn mức</button>
      ${has ? '' : `<button class="btn s g n" onclick="leaseAddDev(${i})">Gắn IP</button>`}
    </div></div>`;
}
function vClients() {
  const d = S.data, lease = S.leases;
  const online = new Set(S.clients.map(c => c.mac));
  const known = new Map();
  lease.forEach(l => { const m = (l.mac || '').toUpperCase(); if (m && !online.has(m)) known.set(m, { mac: m, ip: l.ip || '', name: l.name || 'device' }); });
  Object.entries(d.rules).forEach(([m, r]) => { if (!online.has(m) && !known.has(m)) known.set(m, { mac: m, ip: r.ip || '', name: 'Đã lưu' }); });
  Object.keys(d.devices || {}).forEach(m => { if (!online.has(m) && !known.has(m)) known.set(m, { mac: m, ip: '', name: 'Đã lưu' }); });
  d.blocked.forEach(m => { if (!online.has(m) && !known.has(m)) known.set(m, { mac: m, ip: '', name: 'Bị chặn' }); });
  const off = [...known.values()];
  return `<div class="card" style="padding:14px 18px">
    <div class="row" style="margin-bottom:10px">
      <b style="flex:none">${S.clients.length} thiết bị đang kết nối</b>
      <input id="c_filt" placeholder="Tìm theo tên, IP, MAC…" oninput="filtClients()">
      <select id="c_mode" class="n" style="max-width:170px" onchange="filtClients()"><option value="all">Tất cả thiết bị</option><option value="px">Đang qua proxy</option><option value="blk">Đang bị chặn</option></select>
    </div>
    <div class="mute" style="font-size:12px">Số liệu băng thông tính từ khi router bật luật đếm. Cô lập thiết bị chặn truy cập chéo giữa các thiết bị / dải mạng; với Wi-Fi ảo dùng chung 1 SSID hãy bật thêm "Client isolation" ở trang Wi-Fi.</div></div>
    <div class="devs">${S.clients.map(devCard).join('') || '<div class="card mute">Chưa có thiết bị.</div>'}</div>
    <div class="card" id="usage-box" style="margin-top:16px">${usageHTML()}</div>
    ${off.length ? `<div class="card" style="margin-top:16px"><h2>Thiết bị đã biết (offline)</h2>${off.map(k => {
      const m = (d.devices || {})[k.mac] || {}, b = d.blocked.includes(k.mac);
      return `<div class="item"><div class="ih"><b>${esc(m.alias || k.name)}</b>${b ? '<span class="tag r">Đã chặn</span>' : ''}${m.isolate ? '<span class="tag v">Cô lập</span>' : ''}${m.sched && m.sched.on ? '<span class="tag a">Có lịch</span>' : ''}</div>
      <div class="ib"><span class="mono">${esc(k.mac)}</span>${k.ip ? `<span class="mono mute">${esc(k.ip)}</span>` : ''}${((d.known || {})[k.mac] || {}).seen ? `<span class="mute">Thấy lần cuối: ${ts2str(d.known[k.mac].seen)}</span>` : ''}</div>
      <div class="row acts"><button class="btn s n" onclick="go('dev_wol',{mac:'${k.mac}'},{reload:false})">⏻ Đánh thức (WOL)</button>${b ? `<button class="btn s g n" onclick="go('block',{mac:'${k.mac}'})">Bỏ chặn</button>` : ''}<button class="btn s b n" onclick="schedOpen('${k.mac}')">⏱ Hẹn giờ</button></div></div>`;
    }).join('')}</div>` : ''}`;
}
function filtClients() {
  const q = (val('c_filt') || '').toLowerCase(), m = val('c_mode') || 'all';
  document.querySelectorAll('.devs .dev').forEach(el => {
    const okQ = !q || (el.dataset.q || '').includes(q);
    const okM = m === 'all' || (m === 'px' && el.dataset.px === '1') || (m === 'blk' && el.dataset.blk === '1');
    el.style.display = okQ && okM ? '' : 'none';
  });
}
function leaseAddDev(i) { const c = S.clients[i]; if (c) go('lease_add', { mac: c.mac, ip: c.ip, name: c.name }); }
function ruleChg(id) { const p = document.getElementById(id + 'p'); if (p) { p.disabled = val(id + 'u') != '1'; if (p.disabled) p.value = '' } }
async function saveRule(i) {
  const c = S.clients[i], id = 'r' + i, u = val(id + 'u');
  let ok = true;
  if (!lockedIp(c.ip)) {
    const r = u == '2' ? await go('rule_del', { mac: c.mac }, { reload: false })
      : await go('rule', { mac: c.mac, ip: c.ip, use_proxy: u == '1', proxy_id: u == '1' ? val(id + 'p') : '', webrtc: val(id + 'w') }, { reload: false });
    ok = !!(r && r.ok);
  }
  if (ok) { await go('dev_meta', { mac: c.mac, isolate: val(id + 'i') }, { reload: false }); dirty = false; await load(); }
}
function renameDev(i) {
  const c = S.clients[i], m = (S.data.devices || {})[c.mac] || {};
  const n = prompt('Tên hiển thị cho thiết bị (để trống = dùng tên gốc):', m.alias || c.name);
  if (n !== null) go('dev_meta', { mac: c.mac, alias: n });
}
function schedOpen(mac) {
  const m = ((S.data.devices || {})[mac] || {}).sched || { on: true, days: [0, 1, 2, 3, 4, 5, 6], start: '22:00', end: '06:00' };
  modal(`<h2>⏱ Hẹn giờ chặn Internet</h2>
    <p class="hint" style="margin:0 0 14px">Thiết bị <span class="mono">${esc(mac)}</span> sẽ bị chặn mạng trong khung giờ đã chọn. Qua đêm được hỗ trợ (vd 22:00 → 06:00 tính từ ngày bắt đầu).</p>
    <label class="chk"><input type="checkbox" id="sc_on" ${m.on ? 'checked' : ''}>Bật lịch chặn</label>
    <label>Ngày áp dụng</label>
    <div class="days" style="margin-bottom:14px">${DAYS.map((x, i) => `<label><input type="checkbox" class="sc_d" value="${i}" ${(m.days || []).includes(i) ? 'checked' : ''}><span>${x}</span></label>`).join('')}</div>
    <div class="grid g2" style="gap:10px"><div><label>Bắt đầu chặn</label><input type="time" id="sc_s" value="${esc(m.start || '22:00')}"></div><div><label>Hết chặn</label><input type="time" id="sc_e" value="${esc(m.end || '06:00')}"></div></div>
    <div class="row" style="margin-top:16px"><button class="btn n" onclick="schedSave('${mac}')">Lưu lịch</button><button class="btn g n" onclick="closeModal()">Đóng</button></div>`);
}
async function schedSave(mac) {
  const days = [...document.querySelectorAll('.sc_d:checked')].map(x => +x.value);
  const r = await go('dev_meta', { mac, sched: { on: val('sc_on'), days, start: val('sc_s'), end: val('sc_e') } });
  if (r && r.ok) closeModal();
}



function quotaOpen(mac) {
  const m = (S.data.devices || {})[mac] || {}, q = m.quota || 0, gb = q >= 1024 && q % 1024 == 0;
  const u = USG.d && USG.d.dev ? USG.d.dev[mac] : null;
  modal(`<h2>📊 Hạn mức dữ liệu mỗi ngày</h2>
    <p class="hint" style="margin:0 0 14px">Thiết bị <span class="mono">${esc(mac)}</span> dùng hết hạn mức (tải xuống + tải lên) trong ngày sẽ bị chặn mạng tới 0h. Đặt 0 để bỏ hạn mức.${u ? ` Hôm nay đã dùng: <b>${bytes(u.trx + u.ttx)}</b>.` : ''}</p>
    <div class="row"><input id="qv" type="number" inputmode="decimal" min="0" value="${gb ? q / 1024 : q}"><select id="qu" class="n" style="max-width:100px"><option value="1" ${gb ? '' : 'selected'}>MB</option><option value="1024" ${gb ? 'selected' : ''}>GB</option></select></div>
    <div class="row" style="margin-top:16px"><button class="btn n" onclick="quotaSave('${mac}')">Lưu hạn mức</button><button class="btn g n" onclick="closeModal()">Đóng</button></div>`);
}
async function quotaSave(mac) {
  const r = await go('dev_meta', { mac, quota: Math.round((parseFloat(val('qv')) || 0) * (+val('qu') || 1)) });
  if (r && r.ok) closeModal();
}




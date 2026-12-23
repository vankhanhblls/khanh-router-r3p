// Network settings, diagnostics & tools
function vNet() {
  const s = S.sys, d = S.data;
  const wanf = p => `<div id="wst" style="display:${p == 'static' ? 'block' : 'none'}"><div class="f"><label>IP</label><input id="wi" value="${esc(s.wan_ip_s)}"></div><div class="f"><label>Netmask</label><input id="wm" value="${esc(s.wan_mask || '255.255.255.0')}"></div><div class="f"><label>Gateway</label><input id="wg" value="${esc(s.wan_gw)}"></div></div><div id="wpp" style="display:${p == 'pppoe' ? 'block' : 'none'}"><div class="f"><label>Tài khoản PPPoE</label><input id="wu" value="${esc(s.wan_user)}"></div><div class="f"><label>Mật khẩu</label><input type="password" id="wpw"></div><div class="note info" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap"><span>Cần quay đa luồng PPPoE (nhiều IP công khai) và tự tạo Proxy/VPN Server có link LAN + Public?</span><button type="button" class="btn s b n" onclick="setPage('server')">Mở Proxy Server</button></div></div>`;
  const fw = d.forwards.map((f, i) => `<tr><td>${esc(f.name)}</td><td class="mono">${esc(f.proto.toUpperCase())} :${esc(f.ext)}</td><td class="mono">${esc(f.ip)}:${esc(f.port)}</td><td><button class="btn s r" onclick="go('forward_del',{i:${i}})">Xóa</button></td></tr>`).join('');
  const ls = S.leases.map(l => `<tr><td>${esc(l.name)}</td><td class="mono">${esc(l.mac)}</td><td class="mono">${esc(l.ip)}</td><td><div class="row" style="flex-wrap:nowrap"><button class="btn s g n" onclick="go('dev_wol',{mac:'${esc((l.mac || '').toUpperCase())}'},{reload:false})">${ico('power', 13)} WOL</button><button class="btn s r n" onclick="go('lease_del',{id:'${l.id}'})">Xóa</button></div></td></tr>`).join('');
  return `<div class="grid g2"><div class="card"><h2>WAN</h2><div class="f"><label>Giao thức</label><select id="wp" onchange="$('#wst').style.display=this.value=='static'?'block':'none';$('#wpp').style.display=this.value=='pppoe'?'block':'none'">${['dhcp', 'pppoe', 'static'].map(x => `<option value="${x}" ${s.wan_proto == x ? 'selected' : ''}>${{ dhcp: 'DHCP Client', pppoe: 'PPPoE', static: 'IP tĩnh' }[x]}</option>`).join('')}</select></div>${wanf(s.wan_proto)}<button class="btn" onclick="go('wan',{proto:val('wp'),user:val('wu'),pass:val('wpw'),ip:val('wi'),mask:val('wm'),gw:val('wg')},{ask:'Lưu WAN và khởi động lại mạng?'})">Lưu WAN</button></div>
    <div><div class="card"><h2>LAN gateway</h2><div class="row"><input id="li" value="${esc(s.lan_ip)}"><button class="btn n" onclick="go('lan',{ip:val('li')},{ask:'Đổi IP LAN? Bạn sẽ phải truy cập lại bằng IP mới.'})">Lưu</button></div></div>
    <div class="card"><h2>DNS tùy chỉnh</h2><div class="row"><input id="dn" value="${esc(s.custom_dns)}" placeholder="1.1.1.1 8.8.8.8 (trống = nhà mạng)"><button class="btn n" onclick="go('dns',{dns:val('dn')})">Lưu</button></div></div></div></div>
    <div class="card"><h2>Port Forwarding</h2><div class="row"><input id="fn" placeholder="Tên"><select id="fp"><option>tcp</option><option>udp</option><option value="both">tcp+udp</option></select><input id="fe" placeholder="Cổng WAN" inputmode="numeric"><input id="fi" placeholder="IP nội bộ"><input id="ft" placeholder="Cổng đích" inputmode="numeric"><button class="btn n" onclick="go('forward_add',{name:val('fn'),proto:val('fp'),ext:val('fe'),ip:val('fi'),port:val('ft')})">Thêm</button></div><div class="tbl" style="margin-top:10px"><table><tr><th>Tên</th><th>Từ WAN</th><th>Tới</th><th></th></tr>${fw || '<tr><td colspan=4 class="mute">Chưa có rule.</td></tr>'}</table></div></div>
    <div class="card"><h2>DHCP – IP tĩnh</h2><div class="row"><input id="ln" placeholder="Tên"><input id="lm" placeholder="AA:BB:CC:DD:EE:FF"><input id="lp" placeholder="192.168.x.x"><button class="btn n" onclick="go('lease_add',{name:val('ln'),mac:val('lm'),ip:val('lp')})">Thêm</button></div><div class="tbl" style="margin-top:10px"><table><tr><th>Tên</th><th>MAC</th><th>IP</th><th></th></tr>${ls || '<tr><td colspan=4 class="mute">Chưa có IP tĩnh.</td></tr>'}</table></div></div>`;
}

setInterval(() => {
  if (!S || document.hidden) return;
  if (page == 'clients' && !dirty && !document.activeElement.closest('#view')) {
    load();
  }
}, 10000);
addEventListener('resize', () => page == 'dash' && drawAll());
async function tool(t) {
  const r = await go('tool', { tool: t, host: val('tt') }, { reload: false });
  if (r && r.out !== undefined) { out.tool = r.out; const e = $('#to'); e.hidden = false; e.textContent = r.out; }
}
async function logs(k) {
  const r = await go(k == 'xray' ? 'xray_log' : 'logs', {}, { reload: false });
  if (r && r.out !== undefined) { out.log = r.out; const e = $('#lo'); e.hidden = false; e.textContent = r.out; e.scrollTop = e.scrollHeight; }
}
async function restore() {
  const f = $('#rf').files[0];
  if (!f) return toast('Hãy chọn file .json trước', true);
  const fd = new FormData(); fd.append('file', f);
  const hdrs = { 'X-Requested-With': 'XMLHttpRequest' };
  if (CSRF_TOK) hdrs['X-CSRF-Token'] = CSRF_TOK;
  const r = await fetch('/api/restore', { method: 'POST', headers: hdrs, body: fd }).then(x => x.json()).catch(() => ({ ok: false, error: 'Lỗi tải file khôi phục' }));
  toast(r.msg || r.error, !r.ok);
  if (r.ok) load();
}



const DIAG = { d: null, busy: false };
function diagHTML() {
  const d = DIAG.d;
  return `<h2>Kiểm tra kết nối &amp; Proxy dự phòng <span class="row n" style="gap:6px"><button class="btn s b n" ${DIAG.busy ? 'disabled' : ''} onclick="probeEgress()">${DIAG.busy ? 'Đang dò…' : 'Dò Proxy/VPN sống'}</button><button class="btn s n" ${DIAG.busy ? 'disabled' : ''} onclick="runDiag()">${DIAG.busy ? 'Đang kiểm tra…' : 'Kiểm tra ngay'}</button></span></h2>
    ${d ? `<div class="tbl"><table class="mono">
      <tr><td class="mute">Mạng WAN trực tiếp</td><td>${esc(d.wan_direct)}</td></tr>
      <tr><td class="mute">Phân giải DNS</td><td>${esc(d.dns)}</td></tr>
      <tr><td class="mute">Tailscale</td><td>${esc(d.ts_direct)}</td></tr>
      <tr><td class="mute">Proxy/VPN dự phòng</td><td>${esc(d.proxy_fallback)}</td></tr>
      <tr><td class="mute">Đường dự phòng đang dùng</td><td>${esc(d.egress_via || 'Trực tiếp')}</td></tr>
      <tr><td class="mute">Đường Cập nhật</td><td>${esc(d.upd_via)}</td></tr>
      <tr><td class="mute">Đồng bộ giờ</td><td>${esc(d.time_via || 'Tự động')}</td></tr>
    </table></div>` : '<p class="hint" style="margin:0">Kiểm tra nhanh trạng thái WAN, DNS và tự động chọn Proxy/VPN còn sống làm đường dự phòng cho Cập nhật, Bản quyền, Tailscale, Link Sub khi mạng chính gặp sự cố.</p>'}`;
}
async function runDiag() {
  DIAG.busy = true; const e = $('#diag-box'); if (e) e.innerHTML = diagHTML();
  const r = await call('/api/do', { a: 'net_diag' }).catch(() => null);
  DIAG.busy = false;
  if (r && r.ok) DIAG.d = r.diag;
  else toast((r && r.error) || 'Không chạy được chẩn đoán', true);
  const e2 = $('#diag-box'); if (e2 && page == 'sys') e2.innerHTML = diagHTML();
}
async function probeEgress() {
  DIAG.busy = true; const e = $('#diag-box'); if (e) e.innerHTML = diagHTML();
  const r = await call('/api/do', { a: 'egress_probe' }).catch(() => null);
  DIAG.busy = false;
  if (r && (r.msg || r.error)) toast(r.msg || r.error, !r.ok);
  await runDiag();
}



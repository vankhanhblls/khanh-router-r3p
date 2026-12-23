// Proxy/VPN management, subscriptions, export, routing & rotation policy

let pmode = 'one_vpn', pedit = null;
const out = { tool: '', log: '' };
const NETS = ['tcp', 'ws', 'grpc', 'h2', 'httpupgrade', 'xhttp'], FPS = ['', 'chrome', 'firefox', 'safari', 'ios', 'android', 'edge', 'random'];
const opt = (a, cur) => a.map(x => `<option ${x === cur ? 'selected' : ''}>${x}</option>`).join('');
const stCell = p => p.status == 'Live'
  ? `<span style="color:var(--sig)">● ${esc(p.ping)}</span> <span class="mute">${esc(p.country || '')}</span> <span class="mono mute" style="font-size:11px">${esc(p.ip_out || '')}</span>${p.via_relay ? ` <span class="tag b">qua ${esc(p.via_relay)}</span>` : ''}`
  : p.status == 'Die' ? '<span style="color:var(--red)">● Die</span>' : '<span class="mute">○ Chưa test</span>';
const dnsCell = p => !p.dns_ip ? '<span class="mute">DNS: —</span>'
  : `<span class="tag ${p.dns_match ? 'g' : 'a'}">DNS ${p.dns_match ? 'KHỚP IP' : 'LỆCH'}</span> <span class="mono mute" style="font-size:11px">${esc(p.dns_ip)} · ${esc(p.dns_geo)}</span>`;
const tcpCell = p => p.tcp == null ? '<span class="mute">—</span>'
  : p.tcp < 0 ? '<span style="color:var(--red)">✕</span>'
  : `<span class="mono">${p.tcp}ms</span>${p.tcp_via ? ` <span class="tag b">qua ${esc(p.tcp_via)}</span>` : ''}`;
const engHTML = r => {
  const s = S.data.settings, x = r && r.xray != null ? r.xray : S.xray;
  const um = { direct: 'UDP đi thẳng', tproxy: 'UDP qua proxy', block: 'UDP bị chặn' }[s.udp_mode] || 'UDP đi thẳng';
  return `<div class="row"><span class="pill n ${x ? 'up' : 'dn'}">Xray ${x ? 'đang chạy' : 'dừng'}</span><span class="pill n">${s.global_on ? 'Toàn mạng' : 'Theo từng thiết bị'}</span><span class="pill n ${s.dns_mode == 'exit' ? 'up' : ''}">DNS: ${s.dns_mode == 'exit' ? 'theo IP thoát' : 'cố định ' + esc(s.dns_custom)}</span><span class="pill n">${um}</span>${s.mux ? '<span class="pill n up">Mux</span>' : ''}</div>`;
};

function vpnForm(e) {
  const f = (id, label, v, x = '') => `<div><label>${label}</label><input id="${id}" value="${esc(v)}" ${x}></div>`;
  const sel = (id, label, a, cur) => `<div><label>${label}</label><select id="${id}">${opt(a, cur)}</select></div>`;
  const ins = e && (e.insecure === undefined || /^(1|true)$/i.test(e.insecure));
  return `<div class="grid g3">
    ${f('vn', 'Tên', e?.name)}
    ${sel('vt', 'Giao thức', ['vless', 'vmess'], e?.type || 'vless')}
    ${f('vi', 'Máy chủ (IP / domain)', e?.ip)}
    ${f('vp', 'Port', e?.port || 443, 'type="number" inputmode="numeric"')}
    ${f('vu', 'UUID', e?.uuid || e?.user)}
    ${f('vaid', 'AlterId (VMess)', e?.alterId || 0, 'type="number"')}
    ${sel('vscy', 'Mã hóa (VMess)', ['auto', 'aes-128-gcm', 'chacha20-poly1305', 'none'], e?.scy || 'auto')}
    ${sel('vflow', 'Flow (VLESS)', ['', 'xtls-rprx-vision'], e?.flow || '')}
    ${sel('vnet', 'Network', NETS, e?.network || 'tcp')}
    ${sel('vsec', 'Bảo mật', ['none', 'tls', 'reality'], e?.security || 'none')}
    ${f('vsni', 'SNI / ServerName', e?.sni)}
    ${sel('vfp', 'Fingerprint', FPS, e?.fp || '')}
    ${f('vpth', 'Path / gRPC serviceName', e?.path)}
    ${f('vho', 'Host header', e?.host)}
    ${f('valpn', 'ALPN (vd: h2,http/1.1)', e?.alpn)}
    ${f('vpbk', 'Reality PublicKey', e?.pbk)}
    ${f('vsid', 'Reality ShortId', e?.sid)}
    ${f('vspx', 'Reality SpiderX', e?.spx)}
  </div>
  <label class="chk" style="margin-top:12px"><input type="checkbox" id="vins" ${ins ? 'checked' : ''}>Bỏ qua kiểm tra chứng chỉ TLS (allowInsecure)</label>
  <div class="row"><button class="btn n" onclick="saveVpn()">${e ? 'Cập nhật VPN' : '+ Lưu cấu hình VPN'}</button>${e ? `<button class="btn g n" onclick="pedit=null;render()">Hủy</button>` : ''}</div>`;
}
function vProxy() {
  const d = S.data, e = pedit ? d.proxies.find(p => p.id === pedit) : null, fo = d.settings.failover;
  const form = {
    one_vpn: vpnForm(e),
    one: `<div class="grid g3">
      <div><label>Tên Proxy</label><input id="pn" value="${esc(e?.name)}"></div>
      <div><label>Giao thức</label><select id="pt">${opt(['http', 'https', 'socks4', 'socks5'], e?.type || 'socks5')}</select></div>
      <div><label>IP / Host</label><input id="pi" value="${esc(e?.ip)}"></div>
      <div><label>Port</label><input id="pp" type="number" inputmode="numeric" value="${esc(e?.port)}"></div>
      <div><label>Tài khoản</label><input id="pu" value="${esc(e?.user)}"></div>
      <div><label>Mật khẩu</label><input id="pw" value="${esc(e?.pass)}"></div>
    </div>
    <div class="row" style="margin-top:12px"><button class="btn n" onclick="saveProxy()">${e ? 'Cập nhật Proxy' : '+ Lưu Proxy'}</button>${e ? `<button class="btn g n" onclick="pedit=null;render()">Hủy</button>` : ''}</div>`,
    bulk: `<label>Dán danh sách (IP:Port:User:Pass hoặc socks5://user:pass@ip:port)</label><textarea id="pb" rows="5"></textarea><button class="btn a" style="margin-top:10px" onclick="go('proxy_bulk',{text:val('pb')})">Nhập hàng loạt</button>`,
    links: `<label>Dán link vmess:// hoặc vless:// (mỗi dòng 1 link, hỗ trợ Reality / WS / gRPC)</label><textarea id="pl" rows="6" placeholder="vless://uuid@host:443?type=ws&security=tls&sni=example.com#Tên"></textarea><button class="btn a" style="margin-top:10px" onclick="go('proxy_links',{text:val('pl')})">Nhập link</button>`,
    sub: `<label>Link Subscription (VMess / VLESS / Proxy)</label>
      <p class="hint" style="margin:0 0 10px">Nếu router không có mạng trực tiếp, hệ thống sẽ tự động tìm VPN/Proxy đang hoạt động trong kho để tải Link Sub.</p>
      <div class="row" style="margin-bottom:12px">
        <input id="ps" placeholder="https://...">
        <label class="chk n" style="margin:0"><input type="checkbox" id="ps_auto" checked> Tự động (24h)</label>
        <button class="btn n" onclick="go('sub_add',{url:val('ps'), auto:val('ps_auto')})">Thêm Sub</button>
      </div>
      ${(d.subs || []).map((s, i) => `<div class="item"><div class="mono mute" style="word-break:break-all;margin-bottom:8px">${esc(s.url)}</div>
        <div class="ib">${s.auto ? '<span class="tag g">Auto</span>' : '<span class="tag">Thủ công</span>'}${s.via ? `<span class="tag b">${esc(s.via)}</span>` : ''}<span class="mute">Cập nhật: ${ts2str(s.last_up)}</span></div>
        <div class="row acts" style="margin-top:0"><button class="btn s n" onclick="subUp(${i})">Update</button><button class="btn s r n" onclick="subDel(${i})">Xóa</button></div></div>`).join('') || '<p class="mute">Chưa có link Sub nào.</p>'}`
  }[pmode];

  const tabsHTML = [['one_vpn', '+ VMess/VLESS'], ['links', 'Dán link'], ['one', '+ HTTP/Socks'], ['bulk', 'Hàng loạt'], ['sub', 'Link Sub']]
    .map(t => `<button class="btn s n ${pmode == t[0] ? '' : 'g'}" onclick="pmode='${t[0]}'; pedit=null; render()">${t[1]}</button>`).join('');

  const rows = d.proxies.map(p => `
    <div class="item px" data-n="${esc((p.name + ' ' + p.ip + ' ' + p.type + ' ' + (p.country || '')).toLowerCase())}">
      <div class="ih"><b>${esc(p.name)}</b><span class="tag b">${esc(p.type.toUpperCase())}</span>${p.security && p.security != 'none' ? `<span class="tag">${esc(p.security)}</span>` : ''}${p.sub_url ? '<span class="tag">Sub</span>' : ''}${fo.includes(p.id) ? '<span class="tag a">Dự phòng</span>' : ''}${d.settings.global_proxy == p.id && d.settings.global_on ? '<span class="tag g">Chính</span>' : ''}</div>
      <div class="ib"><span class="mono">${esc(p.ip)}:${esc(p.port)}</span><span class="mute">TCP <span id="t${p.id}">${tcpCell(p)}</span></span></div>
      <div class="ib" id="i${p.id}">${stCell(p)}</div>
      <div class="ib" id="d${p.id}">${dnsCell(p)}</div>
      <div class="row acts">
        <button class="btn s g n" onclick="chk('${p.id}')">Test</button>
        <button class="btn s g n" onclick="copyLink('${p.id}')">Link</button>
        <button class="btn s g n" onclick="go('proxy_fo',{id:'${p.id}'})">${fo.includes(p.id) ? '− Dự phòng' : '+ Dự phòng'}</button>
        <button class="btn s a n" onclick="pedit='${p.id}'; pmode='${['vmess', 'vless'].includes(p.type) ? 'one_vpn' : 'one'}'; render(); scrollTo(0,0)">Sửa</button>
        <button class="btn s r n" onclick="go('proxy_del',{id:'${p.id}'},{ask:'Xóa cấu hình này?'})">Xóa</button>
      </div></div>`).join('');

  return `
    <div class="card"><h2>Cấu hình kết nối</h2><div class="tabs">${tabsHTML}</div>${form}</div>
    <div class="card">
      <h2>Kho VPN / Proxy <span>${d.proxies.length} server</span></h2>
      <div class="row" style="margin-bottom:10px">
        <input placeholder="Tìm theo tên / IP / quốc gia…" oninput="filt(this.value)">
        <button class="btn s g n" onclick="tcpAll()">TCP ping tất cả</button>
        <button class="btn s g n" onclick="chkAll()">Test + DNS tất cả</button>
        <button class="btn s g n" onclick="exportProxies()">Xuất tất cả link</button>
        <button class="btn s r n" onclick="go('proxy_clean',{},{ask:'Xóa mọi server Die / không phản hồi?'})">Dọn server chết</button>
      </div>
      <p class="hint" style="margin:0 0 12px">Dòng <b>DNS</b>: máy chủ DNS thực tế nhìn thấy khi truy cập qua IP thoát — "KHỚP IP" nghĩa là DNS cùng quốc gia với IP proxy. Nếu không có WAN hoặc kết nối trực tiếp tới 1 server bị lỗi/chặn, cả <b>TCP ping</b> và <b>Test + DNS</b> sẽ tự tìm Proxy/VPN đang sống trong kho để kiểm tra xuyên qua đó.</p>
      <div id="ptb">${rows || '<p class="mute">Kho cấu hình trống.</p>'}</div>
    </div>`;
}
const filt = q => { q = q.toLowerCase(); document.querySelectorAll('#ptb .px').forEach(r => r.style.display = r.dataset.n.includes(q) ? '' : 'none'); };
const subUp = i => go('sub_update', { url: S.data.subs[i].url });
const subDel = i => go('sub_del', { url: S.data.subs[i].url }, { ask: 'Xóa Sub và toàn bộ máy chủ của nó?' });
const tcpAll = async () => { toast('Đang TCP ping…'); await go('tcp_all'); };
async function copyLink(id) { const r = await go('proxy_link', { id }, { reload: false }); if (r && r.link) prompt('Link chia sẻ — nhấn Ctrl+C để sao chép:', r.link); }
async function exportProxies() {
  const r = await go('proxy_export', {}, { reload: false });
  if (!r || !r.ok) return;
  if (!r.count) return toast('Kho cấu hình đang trống', true);
  modal(`<h2>Xuất danh sách Proxy / VPN (${r.count})</h2>
    <textarea id="exp_txt" rows="10" readonly>${esc(r.text)}</textarea>
    <div class="row" style="margin-top:12px">
      <button class="btn n" onclick="copyExport()">Sao chép tất cả</button>
      <button class="btn g n" onclick="dlExport()">Tải file .txt</button>
      <button class="btn g n" onclick="closeModal()">Đóng</button>
    </div>`);
}
function copyExport() {
  const t = $('#exp_txt'); if (!t) return;
  t.select();
  try { navigator.clipboard.writeText(t.value); toast('Đã sao chép vào bộ nhớ tạm'); }
  catch (e) { document.execCommand('copy'); toast('Đã sao chép'); }
}
function dlExport() {
  const t = $('#exp_txt'); if (!t) return;
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([t.value], { type: 'text/plain;charset=utf-8' }));
  a.download = 'proxies_export.txt'; a.click();
}
function saveProxy() {
  go('proxy_save', { id: pedit || '', name: val('pn') || 'Proxy', type: val('pt'), ip: val('pi'), port: val('pp'), user: val('pu'), pass: val('pw') })
    .then(r => { if (r && r.ok) pedit = null; });
}
function saveVpn() {
  go('proxy_save', {
    id: pedit || '', name: val('vn') || 'VPN', type: val('vt'), ip: val('vi'), port: val('vp'), uuid: val('vu'), alterId: val('vaid'), scy: val('vscy'),
    flow: val('vflow'), network: val('vnet'), security: val('vsec'), sni: val('vsni'), fp: val('vfp'), path: val('vpth'), host: val('vho'),
    alpn: val('valpn'), pbk: val('vpbk'), sid: val('vsid'), spx: val('vspx'), insecure: val('vins')
  }).then(r => { if (r && r.ok) pedit = null; });
}
async function chk(id) {
  const c = document.getElementById('i' + id), dn = document.getElementById('d' + id), tc = document.getElementById('t' + id);
  if (c) c.innerHTML = '<span style="color:var(--amb)">⏳ đang test…</span>';
  try {
    const r = await call('/api/check_proxy/' + id);
    const p = S.data.proxies.find(x => x.id === id);
    Object.assign(p, {
      status: r.status, country: r.country, ping: r.ping, ip_out: r.ip_out,
      dns_ip: r.dns_ip, dns_geo: r.dns_geo, dns_match: r.dns_match, via_relay: r.via_relay || '',
      ...(r.tcp != null ? { tcp: r.tcp, tcp_via: r.tcp_via || '' } : {})
    });
    if (c) c.innerHTML = stCell(p);
    if (dn) dn.innerHTML = dnsCell(p);
    if (tc) tc.innerHTML = tcpCell(p);
  } catch (e) {}
}
async function chkAll() { for (const p of S.data.proxies) await chk(p.id); }


function vRoute() {
  const d = S.data, s = d.settings, px = d.proxies, caps = S.caps || {};
  const opts = px.map(p => `<option value="${p.id}" ${p.id == s.global_proxy ? 'selected' : ''}>${esc(p.name)} (${esc(p.type)})</option>`).join('');
  const fo = px.filter(p => s.failover.includes(p.id)).map(p => `<span class="tag a">${esc(p.name)}</span>`).join(' ');
  return `<div class="grid g2">
    <div class="card"><h2>Chế độ toàn mạng</h2>
      <label class="chk"><input type="checkbox" id="rg" ${s.global_on ? 'checked' : ''}>Bật: mọi thiết bị trong LAN đi qua proxy / VPN</label>
      <div class="f"><label>Proxy / VPN chính</label><select id="rp"><option value="">— chọn —</option>${opts}</select></div>
      <p class="hint" style="margin:0 0 10px">Thiết bị đặt "Mạng gốc" ở trang Thiết bị sẽ bỏ qua chế độ này. IPv6 bị chặn để không rò rỉ. Nếu proxy chết, kết nối bị chặn chứ không đi thẳng ra mạng (kill-switch).</p>
      <label>Server dự phòng (tự chuyển khi proxy chính chết 2 lần kiểm tra liên tiếp)</label>
      <div style="margin-bottom:12px">${fo || '<span class="mute" style="font-size:12px">Chưa có — bấm "+ Dự phòng" ở Kho VPN / Proxy.</span>'}</div>
      <div class="f"><label>Chu kỳ kiểm tra TCP (phút)</label><input id="rhm" type="number" inputmode="numeric" min="1" max="120" value="${esc(s.health_min)}"></div>
    </div>
    <div class="card"><h2>DNS</h2>
      <div class="f"><label>Chế độ DNS</label><select id="rdm"><option value="exit" ${s.dns_mode == 'exit' ? 'selected' : ''}>Theo IP thoát (khuyên dùng)</option><option value="custom" ${s.dns_mode == 'custom' ? 'selected' : ''}>Cố định qua proxy</option></select></div>
      <div class="f"><label>DNS cố định (chỉ dùng ở chế độ cố định)</label><input id="rdc" value="${esc(s.dns_custom)}" placeholder="1.1.1.1"></div>
      <p class="hint" style="margin:0">Chế độ <b>theo IP thoát</b>: router không tự hỏi DNS. Tên miền được gửi nguyên cho máy chủ proxy / VPN tự phân giải, nên DNS Server hiển thị trên trang kiểm tra (browserleaks, dnsleaktest…) luôn là DNS của đúng IP thoát. Chế độ cố định luôn hỏi một DNS (vd 1.1.1.1) nên sẽ không đổi theo IP. Tên miền trong mục "Đi thẳng" luôn được phân giải bằng DNS thật của nhà mạng.</p>
    </div>
  </div>
  ${policyCard()}
  <div class="card"><h2>UDP &amp; tốc độ</h2>
    <div class="grid g2">
      <div>
        <div class="f"><label>Xử lý UDP của thiết bị đi qua proxy</label>
        <select id="rud">
          <option value="direct" ${s.udp_mode == 'direct' ? 'selected' : ''}>UDP đi thẳng — khuyên dùng (camera, game, gọi video chạy tốt)</option>
          <option value="tproxy" ${s.udp_mode == 'tproxy' ? 'selected' : ''}>UDP qua proxy (TPROXY)${caps.tproxy ? '' : ' — CHƯA CÀI iptables-mod-tproxy'}</option>
          <option value="block" ${s.udp_mode == 'block' ? 'selected' : ''}>Chặn toàn bộ UDP (không lộ IP thật tuyệt đối)</option>
        </select></div>
        <p class="hint" style="margin:0">QUIC (UDP 443 của Facebook/YouTube) luôn bị từ chối <b>ngay lập tức</b> để ứng dụng chuyển sang TCP qua proxy, không phải chờ timeout. Chế độ "đi thẳng" không dùng IP proxy cho UDP; WebRTC có thể chặn riêng từng thiết bị / Wi-Fi.</p>
      </div>
      <div>
        <label class="chk"><input type="checkbox" id="rmx" ${s.mux ? 'checked' : ''}>Bật Mux (tăng tốc Facebook / trang nhiều kết nối nhỏ)</label>
        <p class="hint" style="margin:0">Gộp nhiều kết nối vào ít kết nối tới server proxy. Cần server Xray/V2Ray hỗ trợ mux (mặc định có). Không áp dụng cho Flow xtls-rprx-vision, gRPC, H2. Nếu mạng chập chờn sau khi bật thì tắt đi.</p>
        <p class="hint">Khả năng router: TPROXY <b>${caps.tproxy ? 'có' : 'chưa có'}</b> · ipset <b>${caps.ipset ? 'có' : 'chưa có'}</b> · nft bridge <b>${caps.bridge_iso ? 'có' : 'chưa có'}</b>${caps.ipset ? '' : ' (cài <span class="mono">ipset kmod-ipt-ipset</span> để tên miền "đi thẳng" đi thẳng hoàn toàn mọi giao thức)'}</p>
      </div>
    </div>
  </div>
  <div class="card"><h2>Chặn tên miền (quảng cáo / theo dõi)</h2>
    <textarea id="rbd" rows="5" placeholder="domain:doubleclick.net&#10;keyword:adservice&#10;full:ads.example.com">${esc(s.block_domains.join('\n'))}</textarea>
    <p class="hint">Mỗi dòng một quy tắc (domain: / full: / keyword:). Áp dụng cho mọi thiết bị đang đi qua proxy.</p>
    <div class="sep"></div>
    <h2>Đi thẳng, không qua proxy (Camera / thiết bị đặc biệt)</h2>
    <label>Tên miền đi thẳng (mỗi dòng 1 rule)</label>
    <textarea id="rdd" rows="4" placeholder="domain:ezvizlife.com">${esc((s.direct_domains || []).join('\n'))}</textarea>
    <div class="grid g2" style="margin-top:10px">
      <div><label>IP / CIDR đi thẳng (mỗi dòng 1)</label><textarea id="rdi" rows="3" placeholder="203.0.113.10&#10;118.69.0.0/16">${esc((s.direct_ips || []).join('\n'))}</textarea></div>
      <div><label>Cổng đi thẳng (TCP+UDP)</label><input id="rdp" value="${esc(s.direct_ports || '')}" placeholder="554,8000,37777"></div>
    </div>
    <button class="btn g s" style="margin:12px 0" onclick="camPreset()">+ Preset Camera (DMSS / Dahua / Imou / EZVIZ / Hik / Tuya / XMEye)</button>
    <p class="hint" style="margin:0 0 14px">Camera cloud/P2P và RTSP thường hỏng khi đi qua proxy (UDP, đổi IP quốc gia). Mục này cho chúng ra mạng gốc; dải LAN, multicast (ONVIF/SSDP) luôn được bỏ qua tự động. Cách chắc chắn nhất cho app xem camera: đặt điện thoại đó ở "Mạng gốc" ở trang Thiết bị.</p>
    <button class="btn" onclick="saveSet()">Lưu & áp dụng</button>
  </div>`;
}
function saveSet() {
  go('settings', { global_on: val('rg'), global_proxy: val('rp'), dns_mode: val('rdm'), dns_custom: val('rdc'), block_domains: val('rbd'), health_min: val('rhm'), direct_domains: val('rdd'), direct_ips: val('rdi'), direct_ports: val('rdp'), udp_mode: val('rud'), mux: val('rmx') },
    { ask: val('rg') ? 'Áp dụng định tuyến? Các kết nối hiện tại sẽ bị ngắt trong giây lát.' : undefined });
}
function policyCard() {
  const s = S.data.settings, r = S.rot || {}, evs = (S.events || []).slice().reverse();
  const sl = (id, a, cur) => `<select id="${id}">${a.map(x => `<option value="${x[0]}" ${x[0] == cur ? 'selected' : ''}>${x[1]}</option>`).join('')}</select>`;
  const nextTxt = s.rotate_time_on && r.next != null ? `Lần xoay kế tiếp sau khoảng <b>${dur(r.next)}</b>.` : '';
  return `<div class="card"><h2>Thiết bị mới &amp; tự xoay proxy</h2>
    <div class="grid g2">
      <div>
        <div class="f"><label>Khi có thiết bị MỚI kết nối vào mạng</label>${sl('pnm', [['allow', 'Cho dùng bình thường (mặc định)'], ['block', 'Chặn mạng ngay, chờ bạn duyệt'], ['proxy', 'Tự gán 1 proxy chưa thiết bị nào dùng']], s.new_dev_mode || 'allow')}</div>
        <div class="f"><label>Nếu hết proxy trống</label>${sl('pnf', [['block', 'Chặn thiết bị đó'], ['allow', 'Cho đi Mạng gốc']], s.new_dev_fallback || 'block')}</div>
        <div class="f"><label>Bỏ qua thiết bị có tên chứa (camera, đầu ghi... luôn giữ Mạng gốc)</label><input id="pne" value="${esc(s.new_dev_exempt || '')}" placeholder="cam,ipc,nvr,hik,dahua"></div>
        <p class="hint" style="margin:0">Thiết bị đã kết nối trước khi bật tính năng được coi là "đã biết". Thiết bị bị chặn vẫn vào được trang quản trị này để bấm "Bỏ chặn". Có độ trễ tối đa ~5 giây từ lúc thiết bị vào mạng tới lúc luật có hiệu lực.</p>
      </div>
      <div>
        <label class="chk"><input type="checkbox" id="prt" ${s.rotate_time_on ? 'checked' : ''}>Tự xoay proxy TOÀN MẠNG / Wi-Fi ảo theo thời gian</label>
        <div class="f"><label>Xoay mỗi (phút)</label><input id="prm" type="number" inputmode="numeric" min="1" max="1440" value="${esc(s.rotate_min || 30)}"></div>
        <label class="chk"><input type="checkbox" id="prd" ${s.rotate_dead_on ? 'checked' : ''}>Tự đổi proxy toàn mạng / Wi-Fi ảo khi proxy chết (2 lần kiểm tra liên tiếp)</label>
        <div class="row">
          <div class="f">${sl('prp', [['failover', 'Xoay trong danh sách "Dự phòng"'], ['all', 'Xoay trong tất cả server']], s.rotate_pool || 'failover')}</div>
        </div>
        <p class="hint" style="margin:0">${nextTxt} Kiểm tra "chết" là TCP ping tới cổng server proxy. Nếu danh sách "Dự phòng" trống sẽ dùng tất cả server. Xoay proxy RIÊNG từng thiết bị được cài trong thẻ của thiết bị đó ở trang Thiết bị.</p>
      </div>
    </div>
    <label class="chk" style="margin-top:12px"><input type="checkbox" id="pwa" ${s.webrtc_all ? 'checked' : ''}>Chặn WebRTC/STUN cho mọi thiết bị đang đi qua proxy (tránh lộ IP thật qua UDP)</label>
    <div class="row"><button class="btn n" onclick="savePolicy()">Lưu chính sách</button><button class="btn g n" onclick="go('rotate_now',{},{ask:'Xoay proxy ngay bây giờ? Các kết nối hiện tại sẽ bị ngắt trong giây lát.'})">Xoay ngay</button></div>
    ${evs.length ? `<div class="sep"></div><label>Nhật ký sự kiện gần đây</label><pre style="max-height:180px;margin-top:6px">${evs.map(e => new Date(e.t * 1000).toLocaleTimeString('vi-VN', { hour12: false }) + '  ' + esc(e.m)).join('\n')}</pre>` : ''}
  </div>`;
}
function rotHtml(c, i, rule, lk) {
  if (lk || !rule.use_proxy) return '';
  const id = 'r' + i, nx = ((S.rot || {}).dev_next || {})[c.mac];
  return `<div class="item" style="margin:0 0 10px;padding:10px 12px">
    <label style="margin-bottom:8px">Tự xoay proxy riêng cho thiết bị này</label>
    <div class="row">
      <label class="chk n" style="margin:0"><input type="checkbox" id="${id}rt" ${rule.rot_time ? 'checked' : ''}>Xoay mỗi</label>
      <input id="${id}rm" type="number" inputmode="numeric" min="1" max="1440" value="${esc(rule.rot_min || 30)}" style="max-width:90px"><span class="mute n">phút</span>
      <label class="chk n" style="margin:0"><input type="checkbox" id="${id}rd" ${rule.rot_dead ? 'checked' : ''}>Đổi khi proxy chết</label>
    </div>
    <div class="row acts"><button class="btn s n" onclick="saveRot(${i})">Lưu xoay</button><button class="btn s g n" onclick="go('dev_rot_now',{mac:'${c.mac}'},{ask:'Xoay proxy của thiết bị này ngay?'})">Xoay ngay</button>${rule.rot_time && nx != null ? `<span class="mute n" style="font-size:12px">kế tiếp sau ${dur(nx)}</span>` : ''}</div></div>`;
}
function saveRot(i) {
  const c = S.clients[i], id = 'r' + i;
  go('dev_rot', { mac: c.mac, rot_time: val(id + 'rt'), rot_min: val(id + 'rm'), rot_dead: val(id + 'rd') });
}
function savePolicy() {
  go('policy_save', { new_dev_mode: val('pnm'), new_dev_fallback: val('pnf'), rotate_time_on: val('prt'), rotate_min: val('prm'), rotate_dead_on: val('prd'), rotate_pool: val('prp'), new_dev_exempt: val('pne'), webrtc_all: val('pwa') });
}
async function camPreset() {
  const r = await go('cam_preset', { domains: val('rdd'), ports: val('rdp') }, { reload: false });
  if (r && r.ok) { $('#rdd').value = r.domains; $('#rdp').value = r.ports; }
}


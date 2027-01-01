// VPN Toàn hệ thống (+ Link Sub VPN + Chặn DNS Leak & Chống lộ IP gốc), LAN, Wi-Fi, Hệ thống & Thông tin nhà phát triển

let VPN_TAB = 'sub'; // 'sub' | 'links' | 'vpn' | 'proxy'
let VPN_EDIT = null;
const NETS = ['tcp', 'ws', 'grpc', 'h2', 'httpupgrade', 'xhttp'];
const FPS = ['', 'chrome', 'firefox', 'safari', 'ios', 'android', 'edge', 'random'];
const opt = (a, cur) => a.map(x => `<option ${x === cur ? 'selected' : ''}>${x}</option>`).join('');

function vVpn() {
  const d = S.data || {}, st = d.settings || {}, pxs = d.proxies || [], subs = d.subs || [];
  const e = VPN_EDIT ? pxs.find(x => x.id === VPN_EDIT) : null;
  const antiDns = st.anti_dns_leak !== false;
  const antiIp = st.anti_ip_leak !== false;

  const subList = subs.map((s, i) => `<div class="item">
    <div class="mono mute" style="word-break:break-all;margin-bottom:6px">${esc(s.url)}</div>
    <div class="ib">
      ${s.auto ? '<span class="tag g">Tự cập nhật 24h</span>' : '<span class="tag">Thủ công</span>'}
      ${s.via ? `<span class="tag b">${esc(s.via)}</span>` : ''}
      <span class="mute">Cập nhật: ${ts2str(s.last_up)}</span>
    </div>
    <div class="row" style="gap:6px">
      <button class="btn s b n" onclick="go('sub_update',{url:'${esc(s.url)}'})">Cập nhật ngay</button>
      <button class="btn s r n" onclick="go('sub_del',{url:'${esc(s.url)}'},{ask:'Xóa Link Sub và các máy chủ thuộc link này?'})">Xóa Sub</button>
    </div>
  </div>`).join('');

  const formHtml = {
    sub: `<label>Link Subscription VPN (VMess / VLESS / Proxy)</label>
      <p class="hint" style="margin:0 0 10px">Tự động nhập toàn bộ máy chủ từ Link Sub. Nếu SIM 4G không có data nền, hệ thống tự mượn VPN đang sống trong kho để tải Link Sub.</p>
      <div class="row" style="margin-bottom:12px">
        <input id="sub_url" placeholder="https://example.com/sub/...">
        <label class="chk n" style="margin:0"><input type="checkbox" id="sub_auto" checked>Tự cập nhật (24h)</label>
        <button class="btn n" onclick="go('sub_add',{url:val('sub_url'),auto:val('sub_auto')})">Thêm Link Sub</button>
      </div>
      ${subList || '<span class="mute">Chưa có Link Sub VPN nào.</span>'}`,
    links: `<label>Dán link vless:// hoặc vmess:// (mỗi dòng 1 link)</label>
      <textarea id="vl_txt" rows="4" placeholder="vless://uuid@host:443?type=ws&security=tls&sni=example.com#TenVPN"></textarea>
      <div class="row" style="margin-top:10px"><button class="btn n" onclick="go('vpn_links',{text:val('vl_txt')})">Nhập danh sách VPN</button></div>`,
    vpn: `<div class="grid g3" style="margin-bottom:0">
      <div><label>Tên</label><input id="vn" value="${esc(e?.name)}"></div>
      <div><label>Giao thức</label><select id="vt">${opt(['vless', 'vmess'], e?.type || 'vless')}</select></div>
      <div><label>Máy chủ (IP / Domain)</label><input id="vi" value="${esc(e?.ip)}"></div>
      <div><label>Cổng</label><input id="vp" type="number" inputmode="numeric" value="${esc(e?.port || 443)}"></div>
      <div><label>UUID</label><input id="vu" value="${esc(e?.uuid || e?.user)}"></div>
      <div><label>Network</label><select id="vnet">${opt(NETS, e?.network || 'tcp')}</select></div>
      <div><label>Bảo mật</label><select id="vsec">${opt(['none', 'tls', 'reality'], e?.security || 'tls')}</select></div>
      <div><label>SNI / ServerName</label><input id="vsni" value="${esc(e?.sni)}"></div>
      <div><label>Path / gRPC</label><input id="vpth" value="${esc(e?.path)}"></div>
      <div><label>Host header</label><input id="vho" value="${esc(e?.host)}"></div>
      <div><label>Fingerprint</label><select id="vfp">${opt(FPS, e?.fp || '')}</select></div>
      <div><label>Flow (VLESS)</label><select id="vflow">${opt(['', 'xtls-rprx-vision'], e?.flow || '')}</select></div>
      <div><label>Reality PublicKey</label><input id="vpbk" value="${esc(e?.pbk)}"></div>
      <div><label>Reality ShortId</label><input id="vsid" value="${esc(e?.sid)}"></div>
      <div><label>ALPN</label><input id="valpn" value="${esc(e?.alpn)}" placeholder="h2,http/1.1"></div>
    </div>
    <label class="chk" style="margin-top:10px"><input type="checkbox" id="vins" ${(!e || e.insecure !== 'false') ? 'checked' : ''}>Bỏ qua kiểm tra chứng chỉ TLS (allowInsecure)</label>
    <div class="row"><button class="btn n" onclick="saveVpnItem()">${e ? 'Cập nhật VPN' : 'Lưu cấu hình VPN'}</button>${e ? `<button class="btn g n" onclick="VPN_EDIT=null;render()">Hủy</button>` : ''}</div>`,
    proxy: `<div class="grid g3" style="margin-bottom:0">
      <div><label>Tên Proxy</label><input id="pn" value="${esc(e?.name)}"></div>
      <div><label>Giao thức</label><select id="pt">${opt(['socks5', 'http', 'https', 'socks4'], e?.type || 'socks5')}</select></div>
      <div><label>IP / Host</label><input id="pi" value="${esc(e?.ip)}"></div>
      <div><label>Cổng</label><input id="pp" type="number" inputmode="numeric" value="${esc(e?.port)}"></div>
      <div><label>Tài khoản</label><input id="pu" value="${esc(e?.user)}"></div>
      <div><label>Mật khẩu</label><input id="pw" value="${esc(e?.pass)}"></div>
    </div>
    <div class="row" style="margin-top:10px"><button class="btn n" onclick="saveProxyItem()">${e ? 'Cập nhật Proxy' : 'Lưu Proxy'}</button>${e ? `<button class="btn g n" onclick="VPN_EDIT=null;render()">Hủy</button>` : ''}</div>`
  }[VPN_TAB];

  const rows = pxs.map(p => {
    const isMain = st.global_on && st.global_proxy === p.id;
    const tcpTag = (typeof p.tcp === 'number' && p.tcp >= 0) ? ` <span class="tag b mono">TCP ${p.tcp}ms</span>` : (p.tcp === -1 ? ' <span class="tag r">TCP lỗi</span>' : '');
    const icmpTag = (typeof p.icmp === 'number' && p.icmp >= 0) ? ` <span class="tag mono">ICMP ${p.icmp}ms</span>` : '';
    const stHtml = p.status === 'Live'
      ? `<span style="color:var(--ok);font-weight:600">● ${esc(p.ping)}</span>${tcpTag}${icmpTag} <span class="mute">${esc(p.country || '')}</span> <span class="mono mute">${esc(p.ip_out || '')}</span>`
      : (p.status === 'Die'
        ? `<span style="color:var(--red);font-weight:600">● Không phản hồi</span>${tcpTag}`
        : ((typeof p.tcp === 'number' && p.tcp >= 0)
          ? `<span style="color:var(--blue);font-weight:600">● TCP ${p.tcp}ms</span> <span class="mute">(chưa test đường hầm)</span>`
          : (p.tcp === -1 ? '<span style="color:var(--red);font-weight:600">● Không kết nối TCP</span>' : '<span class="mute">○ Chưa kiểm tra</span>')));
    return `<div class="item">
      <div class="ih" style="justify-content:space-between">
        <div class="row n" style="gap:6px">
          <b>${esc(p.name)}</b>
          <span class="tag b">${esc(p.type.toUpperCase())}</span>
          ${p.sub_url ? '<span class="tag">Sub</span>' : ''}
          ${isMain ? '<span class="tag g">Đang chạy toàn hệ thống</span>' : ''}
        </div>
        <span class="mono mute">${esc(p.ip)}:${esc(p.port)}</span>
      </div>
      <div class="ib" id="vi_${p.id}">${stHtml}</div>
      <div class="row" style="gap:6px">
        <button class="btn s ${isMain ? 'r' : 'ok'} n" onclick="vpnQuickGlobal('${p.id}',${!isMain})">${isMain ? 'Ngắt VPN' : 'Kết nối VPN này'}</button>
        <button class="btn s b n" onclick="vpnTestOne('${p.id}')">Test</button>
        <button class="btn s g n" onclick="vpnCopyLink('${p.id}')">Sao chép link</button>
        <button class="btn s a n" onclick="VPN_EDIT='${p.id}';VPN_TAB='${['vmess', 'vless'].includes(p.type) ? 'vpn' : 'proxy'}';render();scrollTo(0,0)">Sửa</button>
        <button class="btn s r n" onclick="go('vpn_del',{id:'${p.id}'},{ask:'Xóa máy chủ VPN này?'})">Xóa</button>
      </div>
    </div>`;
  }).join('');

  return `
  <div class="card">
    <h2><span class="ch-ic">${ico('vpn', 18)} VPN toàn hệ thống &amp; Chống rò rỉ DNS / IP gốc</span>
      <span class="tag ${S.vpn_running ? 'g' : ''}">${S.vpn_running ? 'VPN Đang kết nối' : 'VPN Đang tắt'}</span>
    </h2>
    <p class="hint" style="margin:0 0 12px">Khi bật, <b>toàn bộ thiết bị Wi-Fi và LAN</b> đều tự động đi chung qua đường hầm VPN đã chọn (không cần gán lẻ từng máy).</p>
    <div class="grid g2" style="margin-bottom:0">
      <div>
        <label class="chk"><input type="checkbox" id="vg_on" ${st.global_on ? 'checked' : ''}>Bật VPN toàn hệ thống</label>
        <div class="f"><label>Máy chủ VPN đang dùng</label>
          <select id="vg_px"><option value="">— Chọn máy chủ VPN —</option>${pxs.map(p => `<option value="${p.id}" ${p.id === st.global_proxy ? 'selected' : ''}>${esc(p.name)} (${esc(p.type.toUpperCase())})</option>`).join('')}</select>
        </div>
      </div>
      <div>
        <div class="f"><label>Xử lý UDP chống lộ IP</label>
          <select id="vg_udp">
            <option value="tproxy" ${(!st.udp_mode || st.udp_mode === 'tproxy') ? 'selected' : ''}>Chuyển tiếp UDP qua VPN (TPROXY — Camera DMSS, UltraViewer, P2P)</option>
            <option value="direct" ${st.udp_mode === 'direct' ? 'selected' : ''}>Chặn WebRTC / STUN / QUIC (UDP khác đi thẳng)</option>
            <option value="block" ${st.udp_mode === 'block' ? 'selected' : ''}>Chặn toàn bộ UDP ngoài VPN (ẩn IP gốc tuyệt đối)</option>
          </select>
        </div>
        <label class="chk"><input type="checkbox" id="vg_mux" ${st.mux ? 'checked' : ''}>Bật Mux (tăng tốc duyệt web nhiều kết nối nhỏ)</label>
      </div>
    </div>

    <div class="shield-grid">
      <div class="shield-item ${antiDns ? 'on' : ''}">
        <label class="chk" style="margin:0"><input type="checkbox" id="vg_adns" ${antiDns ? 'checked' : ''}><b>Chặn DNS Leak (rò rỉ DNS)</b></label>
        <small>Ép toàn bộ truy vấn DNS (cổng 53/853) đi qua đường hầm VPN theo IP thoát, chặn hoàn toàn DNS nhà mạng &amp; IPv6 DNS.</small>
      </div>
      <div class="shield-item ${antiIp ? 'on' : ''}">
        <label class="chk" style="margin:0"><input type="checkbox" id="vg_aip" ${antiIp ? 'checked' : ''}><b>Chống lộ IP gốc (Kill-Switch)</b></label>
        <small>Khóa Internet ngay lập tức nếu VPN mất kết nối (Fail-Closed), chặn IPv6, chặn QUIC (UDP 443) và WebRTC/STUN.</small>
      </div>
    </div>

    <div class="row" style="margin-top:8px">
      <button class="btn n" onclick="saveVpnGlobal()">Lưu &amp; Áp dụng VPN</button>
      <button class="btn g n" onclick="go('restart_vpn',{})">Khởi động lại VPN</button>
    </div>
  </div>

  <div class="card">
    <h2>Thêm máy chủ &amp; Link Sub VPN</h2>
    <div class="tabs">
      ${[['sub', 'Link Sub VPN'], ['links', 'Dán link VLESS / VMess'], ['vpn', 'Nhập chi tiết VPN'], ['proxy', 'HTTP / SOCKS5']].map(t => `<button class="btn s ${VPN_TAB === t[0] ? '' : 'g'} n" onclick="VPN_TAB='${t[0]}';VPN_EDIT=null;render()">${t[1]}</button>`).join('')}
    </div>
    ${formHtml}
  </div>

  <div class="card">
    <h2>Danh sách máy chủ (${pxs.length})
      <span class="row n" style="gap:6px">
        <button class="btn s g n" onclick="go('vpn_ping_all',{})">Ping trực tiếp tất cả</button>
        <button class="btn s b n" onclick="vpnTestAll()">Test tất cả</button>
        <button class="btn s r n" onclick="go('vpn_clean',{},{ask:'Xóa các máy chủ không phản hồi?'})">Dọn server chết</button>
      </span>
    </h2>
    <p class="hint" style="margin:0 0 10px">Mọi máy chủ đều được kiểm tra trực tiếp qua đường truyền hiện tại (không mượn VPN khác làm trung gian) để phản ánh đúng tốc độ và độ trễ thật.</p>
    ${rows || '<span class="mute">Chưa có máy chủ VPN nào. Hãy thêm Link Sub VPN hoặc dán link vless:// / vmess:// ở phía trên.</span>'}
  </div>`;
}

function saveVpnGlobal() {
  const antiDns = !!val('vg_adns');
  const antiIp = !!val('vg_aip');
  go('vpn_settings', {
    global_on: !!val('vg_on'),
    global_proxy: val('vg_px'),
    dns_mode: antiDns ? 'exit' : 'custom',
    dns_custom: '1.1.1.1',
    anti_dns_leak: antiDns,
    anti_ip_leak: antiIp,
    webrtc_all: antiIp,
    udp_mode: val('vg_udp') || 'tproxy',
    mux: !!val('vg_mux'),
    block_domains: '',
    direct_domains: '',
    direct_ips: '',
    direct_ports: ''
  });
}

function vpnQuickGlobal(pid, on) {
  const st = (S.data && S.data.settings) || {};
  go('vpn_settings', {
    global_on: !!on,
    global_proxy: on ? pid : (st.global_proxy || ''),
    dns_mode: st.anti_dns_leak !== false ? 'exit' : 'custom',
    dns_custom: st.dns_custom || '1.1.1.1',
    anti_dns_leak: st.anti_dns_leak !== false,
    anti_ip_leak: st.anti_ip_leak !== false,
    webrtc_all: st.anti_ip_leak !== false,
    udp_mode: st.udp_mode || 'tproxy',
    mux: !!st.mux,
    block_domains: '',
    direct_domains: '',
    direct_ips: '',
    direct_ports: ''
  });
}

function saveVpnItem() {
  go('vpn_save', {
    id: VPN_EDIT || '', name: val('vn') || 'VPN', type: val('vt'), ip: val('vi'), port: val('vp'),
    uuid: val('vu'), network: val('vnet'), security: val('vsec'), sni: val('vsni'), path: val('vpth'),
    host: val('vho'), fp: val('vfp'), flow: val('vflow'), pbk: val('vpbk'), sid: val('vsid'),
    alpn: val('valpn'), insecure: val('vins')
  }).then(r => { if (r && r.ok) VPN_EDIT = null; });
}

function saveProxyItem() {
  go('vpn_save', {
    id: VPN_EDIT || '', name: val('pn') || 'Proxy', type: val('pt'), ip: val('pi'),
    port: val('pp'), user: val('pu'), pass: val('pw')
  }).then(r => { if (r && r.ok) VPN_EDIT = null; });
}

async function vpnTestOne(id, btnEl, silentToast) {
  const trigger = btnEl || LAST_CLICKED_BTN;
  LAST_CLICKED_BTN = null;
  const lk = lockBtn(trigger, 'Đang test…');
  if (lk.blocked) return;
  const el = document.getElementById('vi_' + id);
  if (el) el.innerHTML = '<span style="color:var(--amb)">Đang kiểm tra kết nối VPN / Proxy…</span>';
  try {
    // Dùng chung API POST /api/ping_vpn giống Màn hình chính để đảm bảo kết quả đồng nhất 100%
    const r = await call('/api/ping_vpn', { id });
    const p = ((S && S.data && S.data.proxies) || []).find(x => x.id === id);
    const isLive = !!(r && (r.ok || r.status === 'Live'));
    if (p && r) {
      Object.assign(p, {
        status: isLive ? 'Live' : 'Die',
        ping: r.ping || (isLive ? '' : 'Timeout'),
        tcp: r.tcp,
        icmp: r.icmp,
        ip_out: r.ip_out || '',
        country: r.country || ''
      });
    }
    const curEl = document.getElementById('vi_' + id);
    if (curEl) {
      const tcpTag = (typeof r?.tcp === 'number' && r.tcp >= 0) ? ` <span class="tag b mono">TCP ${r.tcp}ms</span>` : '';
      const icmpTag = (typeof r?.icmp === 'number' && r.icmp >= 0) ? ` <span class="tag mono">ICMP ${r.icmp}ms</span>` : '';
      curEl.innerHTML = isLive
        ? `<span style="color:var(--ok);font-weight:600">● ${esc(r.ping)}</span>${tcpTag}${icmpTag} <span class="mute">${esc(r.country || '')}</span> <span class="mono mute">${esc(r.ip_out || '')}</span>`
        : `<span style="color:var(--red);font-weight:600">● ${esc((r && r.error) || 'Không phản hồi')}</span>${tcpTag}`;
    }
    if (!silentToast) {
      if (isLive) toast(`${(p && p.name) || 'VPN'}: ${r.ping}${r.ip_out ? ' · ' + r.ip_out : ''}`);
      else toast((r && r.error) || 'Máy chủ không phản hồi', true);
    }
  } catch (e) {
    const curEl = document.getElementById('vi_' + id);
    if (curEl) curEl.innerHTML = '<span style="color:var(--red);font-weight:600">● Lỗi kết nối khi kiểm tra máy chủ</span>';
    if (!silentToast) toast('Lỗi kết nối khi kiểm tra máy chủ', true);
  } finally {
    lk.release();
  }
}
async function vpnTestAll() {
  const trigger = LAST_CLICKED_BTN;
  LAST_CLICKED_BTN = null;
  const lk = lockBtn(trigger, 'Đang test tất cả…');
  if (lk.blocked) return;
  try {
    const list = ((S && S.data && S.data.proxies) || []).slice();
    for (const p of list) await vpnTestOne(p.id, null, true);
    const liveN = ((S && S.data && S.data.proxies) || []).filter(x => x.status === 'Live').length;
    toast(`Đã kiểm tra ${list.length} máy chủ: ${liveN} hoạt động`);
  } finally {
    lk.release();
  }
}
async function vpnCopyLink(id) { const r = await go('vpn_link', { id }, { reload: false }); if (r && r.link) copyText(r.link, 'Link VPN'); }

// ---- Mạng nội bộ (LAN) + Danh sách thiết bị ----
function vLan() {
  const l = S.lan || {}, devs = S.clients || [], blkList = (S.data && S.data.blocked) || [];
  const rows = devs.map(c => {
    const blk = blkList.includes(c.mac);
    return `<tr>
      <td><b>${esc(c.name || 'Thiết bị')}</b></td>
      <td class="mono">${esc(c.ip)}</td>
      <td class="mono mute">${esc(c.mac)}</td>
      <td>${blk ? '<span class="tag r">Đang chặn</span>' : '<span class="tag g">Đang kết nối</span>'}</td>
      <td><button class="btn s ${blk ? 'ok' : 'r'} n" onclick="go('block',{mac:'${c.mac}'})">${blk ? 'Bỏ chặn' : 'Chặn mạng'}</button></td>
    </tr>`;
  }).join('');

  return `<div class="card">
    <h2><span class="ch-ic">${ico('lan', 18)} Cài đặt Mạng nội bộ (LAN)</span></h2>
    <div class="grid g4" style="margin-bottom:0">
      <div class="f"><label>Địa chỉ IP Router</label><input id="lan_ip" class="mono" value="${esc(l.ip || '192.168.5.1')}"></div>
      <div class="f"><label>Subnet Mask</label><input id="lan_mask" class="mono" value="${esc(l.mask || '255.255.255.0')}"></div>
      <div class="f"><label>DHCP bắt đầu từ (.x)</label><input id="lan_st" type="number" inputmode="numeric" value="${esc(l.dhcp_start || 100)}"></div>
      <div class="f"><label>Số lượng IP cấp</label><input id="lan_lm" type="number" inputmode="numeric" value="${esc(l.dhcp_limit || 150)}"></div>
    </div>
    <div class="f"><label>DNS tùy chỉnh (trống = tự động)</label><input id="lan_dns" class="mono" value="${esc(l.dns || '')}" placeholder="1.1.1.1 8.8.8.8"></div>
    <button class="btn" onclick="go('lan',{ip:val('lan_ip'),mask:val('lan_mask'),dhcp_start:val('lan_st'),dhcp_limit:val('lan_lm'),dns:val('lan_dns')},{ask:'Lưu cấu hình LAN? Nếu bạn đổi IP, hãy truy cập lại bằng địa chỉ IP mới.'})">Lưu cấu hình LAN</button>
  </div>

  <div class="card">
    <h2><span class="ch-ic">${ico('pc', 18)} Thiết bị đang kết nối (${devs.length})</span>
      <button class="btn s g n" onclick="load()">Làm mới</button>
    </h2>
    <div class="tbl"><table>
      <tr><th>Tên thiết bị</th><th>Địa chỉ IP</th><th>Địa chỉ MAC</th><th>Trạng thái</th><th></th></tr>
      ${rows || '<tr><td colspan=5 class="mute">Chưa có thiết bị nào kết nối.</td></tr>'}
    </table></div>
  </div>`;
}

// ---- Wi-Fi (KHANH / KHANH_5G) ----
function vWifi() {
  const list = S.wifi || [];
  const ch2 = ['auto', '1', '2', '3', '4', '5', '6', '7', '8', '9', '10', '11', '12', '13'];
  const ch5 = ['auto', '36', '40', '44', '48', '149', '153', '157', '161', '165'];

  return list.map(w => {
    const id = w.radio;
    const chs = w.band === '5g' ? ch5 : ch2;
    return `<div class="card">
      <h2><span class="ch-ic">${ico('wifi', 18)} Wi-Fi ${w.band === '5g' ? '5 GHz' : '2.4 GHz'} — ${esc(w.ssid)}</span>
        <span class="tag ${w.disabled ? 'r' : 'g'}">${w.disabled ? 'Đang tắt' : 'Đang phát'}</span>
      </h2>
      <div class="grid g3" style="margin-bottom:0">
        <div><label>Tên Wi-Fi (SSID)</label><input id="wf_s_${id}" value="${esc(w.ssid)}"></div>
        <div><label>Bảo mật</label><select id="wf_e_${id}">${[['psk2', 'WPA2 (Khuyên dùng)'], ['sae', 'WPA3'], ['none', 'Không mật khẩu']].map(x => `<option value="${x[0]}" ${w.enc === x[0] ? 'selected' : ''}>${x[1]}</option>`).join('')}</select></div>
        <div><label>Mật khẩu (≥ 8 ký tự)</label>
          <div class="pw-wrap"><input id="wf_k_${id}" type="password" value="${esc(w.key)}"><button type="button" class="pw-btn" onclick="togglePw('wf_k_${id}',this)">Hiện</button></div>
        </div>
        <div><label>Kênh phát</label><select id="wf_c_${id}">${chs.map(c => `<option value="${c}" ${String(w.channel) === c ? 'selected' : ''}>${c === 'auto' ? 'Tự động' : 'Kênh ' + c}</option>`).join('')}</select></div>
        <div><label>Công suất phát</label><select id="wf_t_${id}">
          <option value="max" ${(!w.txpower || Number(w.txpower) >= 26) ? 'selected' : ''}>Tối đa — Công suất cao (Mặc định)</option>
          <option value="high" ${String(w.txpower) === '24' ? 'selected' : ''}>Cao (24 dBm)</option>
          <option value="mid" ${String(w.txpower) === '20' ? 'selected' : ''}>Vừa (20 dBm)</option>
          <option value="low" ${String(w.txpower) === '14' ? 'selected' : ''}>Thấp (14 dBm)</option>
        </select></div>
      </div>
      <div class="row" style="margin-top:12px">
        <label class="chk n" style="margin:0"><input type="checkbox" id="wf_d_${id}" ${w.disabled ? 'checked' : ''}>Tắt băng tần này</label>
        <label class="chk n" style="margin:0"><input type="checkbox" id="wf_h_${id}" ${w.hidden ? 'checked' : ''}>Ẩn tên Wi-Fi</label>
      </div>
      <div class="row" style="margin-top:12px">
        <button class="btn n" onclick="saveWifiBand('${id}')">Lưu Wi-Fi ${w.band === '5g' ? '5 GHz' : '2.4 GHz'}</button>
      </div>
    </div>`;
  }).join('');
}

function saveWifiBand(id) {
  go('wifi_save', {
    radio: id, ssid: val('wf_s_' + id), enc: val('wf_e_' + id), key: val('wf_k_' + id),
    channel: val('wf_c_' + id), txpower: val('wf_t_' + id), disabled: val('wf_d_' + id), hidden: val('wf_h_' + id)
  }, { ask: 'Lưu cấu hình Wi-Fi? Thiết bị đang nối Wi-Fi sẽ kết nối lại sau vài giây.' });
}

// ---- Hệ thống (Cập nhật từ máy chủ, GMT+7, Mật khẩu, Điều khiển) ----
function renderOtaStatusHTML(ota) {
  ota = ota || {};
  const busy = !!ota.busy;
  const hasUpd = !!ota.has_update;
  const cls = busy ? 'busy' : (ota.status === 'error' ? 'err' : (hasUpd ? 'has-upd' : ''));
  let headline = `Đang ở phiên bản hiện tại v${esc((S && S.ver) || ota.current_ver || '')}`;
  if (busy) headline = ota.progress || 'Đang xử lý cập nhật từ máy chủ…';
  else if (ota.status === 'error') headline = ota.error || 'Không kết nối được tới máy chủ cập nhật';
  else if (hasUpd && ota.latest_ver) headline = `Có bản cập nhật mới v${esc(ota.latest_ver)} trên máy chủ`;
  else if (ota.status === 'up_to_date') headline = `Hệ thống đang ở phiên bản mới nhất (v${esc(ota.current_ver || '')})`;

  const sizeTxt = ota.asset_size ? ` · ${bytes(ota.asset_size)}` : '';
  const chkTxt = ota.last_check ? ts2str(ota.last_check) : 'Chưa kiểm tra';
  return `<div class="ota-box ${cls}">
    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px">
      ${busy ? '<span class="spin" aria-hidden="true"></span>' : ''}
      <b>${headline}</b>
      ${hasUpd && !busy ? `<span class="tag g">Bản mới v${esc(ota.latest_ver)}</span>` : ''}
    </div>
    <div class="mute" style="font-size:12px">
      Thiết bị: <b>${esc(ota.board_label || (ota.board || '').toUpperCase() || 'Router')}</b>
      · Phiên bản đang chạy: <b class="mono">v${esc((S && S.ver) || '')}</b>
      ${ota.latest_ver ? ` · Mới nhất trên máy chủ: <b class="mono">v${esc(ota.latest_ver)}</b>${sizeTxt}` : ''}
      · Kiểm tra gần nhất: ${esc(chkTxt)}
    </div>
  </div>`;
}

function vSys() {
  const tm = S.time || {};
  const ota = S.ota || {};
  const hwNat = S.hw_nat || {};
  const hwNatOn = !!hwNat.enabled;
  const isAuto = !!ota.auto_update;
  return `
  <div class="card">
    <h2><span class="ch-ic">${ico('zap', 18)} Tăng tốc phần cứng NAT (Hardware NAT Offloading)</span>
      <span class="tag ${hwNatOn ? 'g' : 'a'}">${hwNatOn ? 'Đang bật' : 'Đang tắt'}</span>
    </h2>
    <p class="hint" style="margin:0 0 12px">Giảm tải CPU và tăng tối đa tốc độ truyền tải Internet WAN / 4G bằng tăng tốc phần cứng NAT. <i>(Lưu ý: nếu đang bật VPN toàn hệ thống mà cần toàn bộ lưu lượng đi qua TPROXY, bạn có thể tắt mục này bất cứ lúc nào.)</i></p>
    <div class="row">
      <button class="btn ${hwNatOn ? 'a' : 'ok'} n" onclick="toggleHwNat(${hwNatOn ? 'false' : 'true'})">${hwNatOn ? 'Tắt Tăng tốc phần cứng NAT' : 'Bật Tăng tốc phần cứng NAT'}</button>
    </div>
  </div>

  <div class="card">
    <h2><span class="ch-ic">${ico('dl', 18)} Cập nhật hệ thống từ máy chủ</span>
      <span class="tag ${ota.has_update ? 'g' : 'b'}">${ota.has_update ? 'Có bản cập nhật mới' : ('v' + esc(S.ver || ''))}</span>
    </h2>
    <div id="ota-status-wrap">${renderOtaStatusHTML(ota)}</div>

    <label>Chế độ cập nhật</label>
    <div class="ota-mode-row">
      <button type="button" class="ota-mode-btn ${!isAuto ? 'on' : ''}" onclick="otaSetMode(false)">
        <b>Cập nhật thủ công</b>
        <small>Thông báo khi máy chủ có bản mới để bạn chủ động tải và cập nhật.</small>
      </button>
      <button type="button" class="ota-mode-btn ${isAuto ? 'on' : ''}" onclick="otaSetMode(true)">
        <b>Cập nhật tự động</b>
        <small>Tự động kiểm tra máy chủ định kỳ, đối chiếu tệp mới nhất và cập nhật.</small>
      </button>
    </div>

    <div class="row" style="margin-bottom:12px">
      <button class="btn n" ${ota.busy ? 'disabled' : ''} onclick="otaCheck()">${ico('refresh', 14)} Kiểm tra cập nhật</button>
      ${ota.has_update ? `<button class="btn ok n" ${ota.busy ? 'disabled' : ''} onclick="otaApply(false)">${ico('dl', 14)} Cập nhật ngay v${esc(ota.latest_ver || '')}</button>` : `<button class="btn g n" ${ota.busy ? 'disabled' : ''} onclick="otaApply(true)">Tải &amp; Cài lại bản mới nhất từ máy chủ</button>`}
    </div>

    <div class="sep"></div>
    <label for="ota_file">Cập nhật thủ công bằng tệp .bin / .img.gz từ máy tính / điện thoại</label>
    <div class="row">
      <input id="ota_file" type="file" accept=".bin,.img,.gz,.img.gz">
      <button class="btn b n" ${ota.busy ? 'disabled' : ''} onclick="otaUpload()">${ico('dl', 14)} Tải lên &amp; Cập nhật thủ công</button>
    </div>
    <p class="hint">Hệ thống tự động kiểm tra tương thích phần cứng và mã toàn vẹn trước khi nạp, đồng thời giữ lại cấu hình 4G, VPN và Wi-Fi của bạn.</p>
  </div>

  <div class="grid g2">
    <div class="card">
      <h2>Thời gian hệ thống (Cố định GMT+7)</h2>
      <div class="tbl" style="margin-bottom:12px"><table>
        <tr><td class="mute">Giờ hiện tại</td><td class="mono"><b>${esc(tm.now || '—')}</b></td></tr>
        <tr><td class="mute">Múi giờ</td><td class="mono">GMT+7 (Asia/Ho_Chi_Minh)</td></tr>
        <tr><td class="mute">Nguồn đồng bộ</td><td><span class="tag ${tm.synced ? 'g' : 'a'}">${esc(tm.source || 'Tự động')}</span></td></tr>
      </table></div>
      <p class="hint" style="margin:0 0 12px">Tự động cập nhật giờ GMT+7 từ sóng trạm 4G (NITZ — không cần data), cổng nhà mạng, Internet hoặc VPN.</p>
      <div class="row">
        <button class="btn n" onclick="go('time_sync',{})">Tự lấy giờ (4G / Mạng)</button>
        <button class="btn g n" onclick="go('time_sync',{ts:Math.floor(Date.now()/1000)})">Lấy theo thiết bị này</button>
      </div>
    </div>

    <div class="card">
      <h2>Đổi mật khẩu đăng nhập</h2>
      <p class="hint" style="margin:0 0 10px">Tài khoản quản trị hiện tại: <b class="mono">${esc(S.user || 'admin')}</b></p>
      <div class="f"><label>Mật khẩu hiện tại</label><input id="pw_old" type="password" placeholder="Nhập mật khẩu hiện tại"></div>
      <div class="f"><label>Mật khẩu mới (≥ 4 ký tự)</label><input id="pw_new" type="password" placeholder="Nhập mật khẩu mới"></div>
      <button class="btn" onclick="go('password',{old:val('pw_old'),new:val('pw_new')})">Cập nhật mật khẩu</button>
    </div>
  </div>
  <div class="card">
    <h2>Điều khiển thiết bị</h2>
    <div class="row">
      <button class="btn g n" onclick="go('restart_vpn',{})">Khởi động lại VPN</button>
      <button class="btn g n" onclick="go('restart_net',{},{ask:'Khởi động lại mạng?'})">Khởi động lại mạng</button>
      <button class="btn a n" onclick="go('reboot',{},{ask:'Khởi động lại bộ định tuyến?'})">Khởi động lại Router</button>
      <button class="btn b n" onclick="openGuideModal()">Xem lại Hướng dẫn nhanh</button>
    </div>
  </div>`;
}

async function toggleHwNat(en) {
  const r = await go('hw_nat', { enabled: !!en }, { reload: false, loadingText: en ? 'Đang bật NAT phần cứng…' : 'Đang tắt NAT phần cứng…' });
  if (r && r.ok) {
    S.hw_nat = r.hw_nat || { enabled: !!en, sw: !!en, hw: !!en };
    if (page === 'sys') render();
  }
}

async function otaCheck() {
  const r = await go('ota_check', {}, { reload: false, loadingText: 'Đang kiểm tra…' });
  if (r && r.ota) {
    S.ota = r.ota;
    updHeader();
    if (page === 'sys') render();
  }
}

async function otaSetMode(autoOn) {
  const r = await go('ota_config', { auto_update: !!autoOn }, { reload: false });
  if (r && r.ota) {
    S.ota = r.ota;
    updHeader();
    if (page === 'sys') render();
  }
}

async function otaApply(force) {
  const msg = force
    ? 'Tải bản mới nhất từ máy chủ, đối chiếu tệp .bin và tiến hành cập nhật hệ thống? Thiết bị sẽ tự khởi động lại.'
    : 'Tiến hành tải về từ máy chủ, đối chiếu tệp .bin và cập nhật hệ thống? Không rút nguồn trong lúc cập nhật!';
  const r = await go('ota_apply', { force: !!force }, { ask: msg, reload: false, loadingText: 'Đang khởi chạy…' });
  if (r && r.ota) {
    S.ota = r.ota;
    updHeader();
    if (page === 'sys') render();
  }
}

async function otaUpload() {
  const trigger = LAST_CLICKED_BTN;
  LAST_CLICKED_BTN = null;
  const inp = $('#ota_file');
  const file = inp && inp.files && inp.files[0];
  if (!file) return toast('Vui lòng chọn tệp cập nhật .bin hoặc .img.gz trước', true);
  const lowName = file.name.toLowerCase();
  if (!lowName.endsWith('.bin') && !lowName.endsWith('.img.gz') && !lowName.endsWith('.img')) {
    return toast('Chỉ hỗ trợ tệp định dạng .bin hoặc .img.gz', true);
  }
  if (!confirm(`Cập nhật hệ thống thủ công bằng tệp "${file.name}"? Thiết bị sẽ tự khởi động lại, vui lòng không rút nguồn.`)) return;

  const lk = lockBtn(trigger, 'Đang tải lên…');
  if (lk.blocked) return;
  try {
    const fd = new FormData();
    fd.append('firmware', file);
    const hdrs = { 'X-Requested-With': 'XMLHttpRequest' };
    if (CSRF_TOK) hdrs['X-CSRF-Token'] = CSRF_TOK;
    const res = await fetch('/api/ota_upload', { method: 'POST', headers: hdrs, body: fd });
    const j = await res.json().catch(() => ({ ok: false, error: 'Lỗi phản hồi máy chủ' }));
    if (j.msg || j.error) toast(j.msg || j.error, !j.ok);
    if (j.ok) {
      if (inp) inp.value = '';
      await load();
    }
  } catch (e) {
    toast('Lỗi khi tải tệp cập nhật lên thiết bị', true);
  } finally {
    lk.release();
  }
}

// ---- Tab Kiểm tra Ping trực quan & Kiểm tra IPv4 thực tế ----
let PING_UI = { host: 'google.com', count: 4, port: 443, route: 'auto', res: null, ipRes: null };

function _pingBarsHtml(samples) {
  if (!samples || !samples.length) return '<span class="mute" style="font-size:12px">Chưa có dữ liệu mẫu</span>';
  const okVals = samples.filter(v => typeof v === 'number' && v >= 0);
  const maxV = Math.max(50, ...okVals);
  return `<div style="display:flex;align-items:flex-end;gap:8px;height:78px;padding:8px 6px 4px;background:rgba(15,23,42,0.04);border-radius:10px;margin:8px 0">
    ${samples.map((v, i) => {
      const ok = typeof v === 'number' && v >= 0;
      const pct = ok ? Math.max(16, Math.min(100, Math.round((v / maxV) * 100))) : 16;
      const col = !ok ? '#dc2626' : (v <= 80 ? '#16a34a' : (v <= 180 ? '#d97706' : '#dc2626'));
      return `<div style="flex:1;display:flex;flex-direction:column;align-items:center;gap:3px;min-width:0">
        <span class="mono" style="font-size:11px;font-weight:700;color:${col}">${ok ? (v + 'ms') : 'Lỗi'}</span>
        <div style="width:100%;max-width:44px;height:42px;display:flex;align-items:flex-end;justify-content:center">
          <div style="width:100%;height:${pct}%;background:${col};border-radius:6px 6px 2px 2px;opacity:${ok ? '0.92' : '0.45'}"></div>
        </div>
        <span class="mute mono" style="font-size:10px">#${i + 1}</span>
      </div>`;
    }).join('')}
  </div>`;
}

function vPing() {
  const r = PING_UI.res;
  const ipr = PING_UI.ipRes;
  const presets = ['1.1.1.1', '8.8.8.8', 'google.com', 'vnexpress.net', 'youtube.com', 'facebook.com'];

  let ipCardHtml = `<p class="hint" style="margin:0">Bấm <b>Kiểm tra IPv4 thực tế</b> để xem chính xác địa chỉ IPv4 công khai đang ra Internet (phân biệt rõ IP thoát qua VPN và IP gốc từ mạng WAN/4G).</p>`;
  if (ipr && ipr.ok) {
    const vpnBox = ipr.vpn_running
      ? (ipr.vpn && ipr.vpn.ok
        ? `<div class="ota-box has-upd" style="margin:0">
            <div class="mute" style="font-size:11.5px;margin-bottom:3px">IPv4 thực tế qua VPN (${esc(ipr.vpn_name || 'VPN')})</div>
            <div class="mono" style="font-size:18px;font-weight:800;color:var(--ok)">${esc(ipr.vpn.ip)}</div>
            <div class="mute" style="font-size:12px;margin-top:4px">${esc(ipr.vpn.country || '—')}${ipr.vpn.isp ? ' · ' + esc(ipr.vpn.isp) : ''}${ipr.vpn.ms > 0 ? ' · ' + ipr.vpn.ms + 'ms' : ''}</div>
          </div>`
        : `<div class="ota-box err" style="margin:0">
            <div class="mute" style="font-size:11.5px;margin-bottom:3px">IPv4 qua VPN</div>
            <b>${esc((ipr.vpn && ipr.vpn.error) || 'Không lấy được IPv4 qua VPN')}</b>
          </div>`)
      : `<div class="ota-box" style="margin:0">
          <div class="mute" style="font-size:11.5px;margin-bottom:3px">Đường hầm VPN</div>
          <b>Đang tắt</b> <span class="mute">(thiết bị đang đi trực tiếp)</span>
        </div>`;

    const wanBox = (ipr.wan && ipr.wan.ok)
      ? `<div class="ota-box" style="margin:0">
          <div class="mute" style="font-size:11.5px;margin-bottom:3px">IPv4 đường mạng gốc (WAN / 4G)</div>
          <div class="mono" style="font-size:18px;font-weight:800">${esc(ipr.wan.ip)}</div>
          <div class="mute" style="font-size:12px;margin-top:4px">${esc(ipr.wan.country || '—')}${ipr.wan.isp ? ' · ' + esc(ipr.wan.isp) : ''}${ipr.wan.ms > 0 ? ' · ' + ipr.wan.ms + 'ms' : ''}</div>
        </div>`
      : `<div class="ota-box" style="margin:0">
          <div class="mute" style="font-size:11.5px;margin-bottom:3px">IPv4 đường mạng gốc (WAN / 4G)</div>
          <b>Không truy cập trực tiếp</b> <span class="mute">(SIM 4G không data nền / chỉ ra mạng qua VPN)</span>
        </div>`;

    const badge = ipr.vpn_running
      ? (ipr.protected ? '<span class="tag g">Đang ẩn IP gốc qua VPN</span>' : '<span class="tag a">Kiểm tra lại VPN</span>')
      : (ipr.effective_ip ? '<span class="tag b">Đang dùng IP mạng gốc</span>' : '<span class="tag r">Chưa có Internet</span>');

    ipCardHtml = `
      <div style="margin-bottom:10px;display:flex;align-items:center;gap:8px;flex-wrap:wrap">
        <span>IPv4 đang ra Internet: <b class="mono">${esc(ipr.effective_ip || 'Không có')}</b></span>
        ${badge}
        ${ipr.effective_ip ? `<button type="button" class="btn s g n" onclick="copyText('${esc(ipr.effective_ip)}','IPv4')">Sao chép IP</button>` : ''}
      </div>
      <div class="grid g2" style="margin-bottom:0">${vpnBox}${wanBox}</div>`;
  }

  let resHtml = '<p class="hint" style="margin:0">Nhập địa chỉ tên miền hoặc IP rồi bấm <b>Kiểm tra Ping</b> để xem biểu đồ độ trễ từng gói tin trực quan (TCP &amp; ICMP).</p>';
  if (r) {
    const ok = !!r.reachable;
    const tcpOk = (r.tcp_ok || 0) > 0;
    const icmpOk = (r.received || 0) > 0;
    const routeLbl = r.route_used === 'vpn' ? 'Qua đường hầm VPN' : 'Trực tiếp WAN / 4G';
    const bestMs = tcpOk ? `${r.tcp_avg} ms` : (icmpOk && r.avg_ms != null ? `${r.avg_ms} ms` : 'Timeout');
    const icmpNote = (!icmpOk && tcpOk)
      ? `<div class="mute" style="font-size:12px;margin-top:4px;color:var(--amb)">Nhà mạng / máy chủ chặn gói ICMP Ping — nhưng kết nối <b>TCP:${esc(r.tcp_port)}</b> vẫn thông ổn định (${esc(r.tcp_ok)}/${esc(r.tcp_sent)} gói, TB ${esc(r.tcp_avg)} ms).</div>`
      : '';
    const icmpSamplesFull = [];
    for (let i = 0; i < (r.sent || 0); i++) {
      icmpSamplesFull.push(i < (r.icmp_samples || []).length ? r.icmp_samples[i] : -1);
    }

    resHtml = `
      <div class="ota-box ${ok ? 'has-upd' : 'err'}" style="margin-bottom:12px">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px">
          <b>${ok ? 'Kết nối thông' : 'Không phản hồi'} — <span class="mono">${esc(r.host)}</span>${r.ip && r.ip !== r.host ? ` (${esc(r.ip)})` : ''}</b>
          <span class="tag ${ok ? 'g' : 'r'}">${esc(bestMs)}</span>
          <span class="tag b">${routeLbl}</span>
        </div>
        ${icmpNote}
      </div>

      <div class="grid g2" style="margin-bottom:12px">
        <div class="item" style="margin:0">
          <div class="ih" style="justify-content:space-between">
            <b>Kết nối TCP cổng ${esc(r.tcp_port || '—')} (${routeLbl})</b>
            <span class="tag ${tcpOk ? 'g' : 'r'}">${r.tcp_port > 0 ? (tcpOk ? `${r.tcp_ok}/${r.tcp_sent} gói · ${r.tcp_avg}ms` : 'Không phản hồi') : 'Đã tắt'}</span>
          </div>
          ${r.tcp_port > 0 ? _pingBarsHtml(r.tcp_samples) : '<span class="mute">Cổng TCP = 0 (bỏ qua)</span>'}
          <div class="mute" style="font-size:12px">
            Min / TB / Max: <b class="mono">${r.tcp_min != null ? `${r.tcp_min} / ${r.tcp_avg} / ${r.tcp_max} ms` : '—'}</b> · Jitter: <b class="mono">${r.tcp_jitter != null && tcpOk ? r.tcp_jitter + ' ms' : '—'}</b> · Mất: <b>${esc(r.tcp_loss_pct ?? 100)}%</b>
          </div>
        </div>

        <div class="item" style="margin:0">
          <div class="ih" style="justify-content:space-between">
            <b>ICMP Ping trực tiếp (WAN / 4G)</b>
            <span class="tag ${icmpOk ? 'g' : (tcpOk ? 'a' : 'r')}">${icmpOk ? `${r.received}/${r.sent} gói · ${r.avg_ms}ms` : (tcpOk ? 'Chặn ICMP' : 'Mất 100%')}</span>
          </div>
          ${_pingBarsHtml(icmpSamplesFull)}
          <div class="mute" style="font-size:12px">
            Min / TB / Max: <b class="mono">${r.min_ms != null ? `${r.min_ms} / ${r.avg_ms} / ${r.max_ms} ms` : '—'}</b> · Nhận: <b>${esc(r.received)}/${esc(r.sent)}</b> · Mất: <b>${esc(r.loss_pct)}%</b>
          </div>
        </div>
      </div>

      <details>
        <summary class="mute" style="cursor:pointer;font-size:12.5px;margin-bottom:6px">Xem chi tiết log lệnh ICMP Ping</summary>
        <pre class="mono" style="margin:0;padding:12px;border-radius:10px;background:#0f172a;color:#e2e8f0;font-size:12px;overflow:auto;max-height:240px;white-space:pre-wrap">${esc(r.output || '')}</pre>
      </details>`;
  }

  return `
  <div class="card">
    <h2><span class="ch-ic">${ico('lan', 18)} Kiểm tra IPv4 thực tế</span>
      <button class="btn s b n" onclick="checkRealIpv4()">${ico('refresh', 13)} Kiểm tra IPv4 thực tế</button>
    </h2>
    ${ipCardHtml}
  </div>

  <div class="card">
    <h2><span class="ch-ic">${ico('activity', 18)} Kiểm tra Ping &amp; Kết nối mạng Internet</span></h2>
    <p class="hint" style="margin:0 0 12px">Đo trực quan từng gói tin kết nối TCP (hỗ trợ đo xuyên qua VPN đang bật hoặc mạng gốc WAN/4G) kèm ICMP Ping tới bất kỳ tên miền hoặc IP nào.</p>
    <div class="grid g4" style="margin-bottom:10px">
      <div><label for="ping_host">Địa chỉ / Tên miền / IP</label><input id="ping_host" class="mono" value="${esc(PING_UI.host)}" placeholder="vd: 1.1.1.1 hoặc google.com" onkeydown="if(event.key==='Enter'){event.preventDefault();runNetPing()}"></div>
      <div><label for="ping_route">Đường kiểm tra TCP</label>
        <select id="ping_route">
          <option value="auto" ${PING_UI.route === 'auto' ? 'selected' : ''}>Tự động (Qua VPN nếu đang bật)</option>
          <option value="vpn" ${PING_UI.route === 'vpn' ? 'selected' : ''}>Chỉ qua đường hầm VPN</option>
          <option value="direct" ${PING_UI.route === 'direct' ? 'selected' : ''}>Trực tiếp mạng gốc (WAN / 4G)</option>
        </select>
      </div>
      <div><label for="ping_cnt">Số gói tin</label>
        <select id="ping_cnt">${[4, 6, 10].map(n => `<option value="${n}" ${Number(PING_UI.count) === n ? 'selected' : ''}>${n} gói tin</option>`).join('')}</select>
      </div>
      <div><label for="ping_port">Cổng TCP (0 = tắt)</label><input id="ping_port" type="number" inputmode="numeric" class="mono" value="${esc(PING_UI.port)}" placeholder="443"></div>
    </div>
    <div class="row" style="gap:6px;margin-bottom:12px;flex-wrap:wrap">
      <span class="mute" style="font-size:12px">Thử nhanh:</span>
      ${presets.map(h => `<button type="button" class="btn s g n mono" onclick="quickNetPing('${h}')">${h}</button>`).join('')}
    </div>
    <div class="row">
      <button class="btn n" onclick="runNetPing()">${ico('activity', 14)} Kiểm tra Ping</button>
    </div>
  </div>
  <div class="card">
    <h2>Kết quả kiểm tra trực quan</h2>
    ${resHtml}
  </div>`;
}

async function checkRealIpv4() {
  const r = await go('net_ip', {}, { reload: false, loadingText: 'Đang lấy IPv4…' });
  if (r && r.ok) {
    PING_UI.ipRes = r;
    if (page === 'ping') render();
  }
}

async function runNetPing() {
  const host = String(val('ping_host') || '').trim();
  const count = Number(val('ping_cnt') || 4);
  const port = val('ping_port') === '' ? 0 : Number(val('ping_port'));
  const route = String(val('ping_route') || 'auto');
  if (!host) return toast('Vui lòng nhập tên miền hoặc địa chỉ IP', true);
  PING_UI.host = host;
  PING_UI.count = count;
  PING_UI.port = port;
  PING_UI.route = route;
  const r = await go('net_ping', { host, count, port, route }, { reload: false, loadingText: 'Đang ping…' });
  if (r && r.ok) {
    PING_UI.res = r;
    if (page === 'ping') render();
  }
}

function quickNetPing(h) {
  PING_UI.host = h;
  const el = $('#ping_host');
  if (el) el.value = h;
  runNetPing();
}

// ---- Thông tin nhà phát triển & Donate ----
function vAbout() {
  return `
  <div class="dev-hero">
    <div>
      <h2>KHANH 4G Router OS v${esc(S.ver || '13.0.0')}</h2>
      <p>Hệ điều hành bộ định tuyến siêu nhẹ chuyên dụng cho Card 4G / USB 4G &amp; VPN chống rò rỉ.</p>
    </div>
    <span class="hbadge">Phiên bản Lite</span>
  </div>

  <div class="grid g2">
    <div class="card">
      <h2><span class="ch-ic">${ico('info', 18)} Thông tin nhà phát triển</span></h2>
      <div class="tbl" style="margin-bottom:14px"><table>
        <tr><td class="mute">Nhà phát triển</td><td><b>Văn Khánh</b></td></tr>
        <tr><td class="mute">Facebook</td><td><a href="https://www.facebook.com/vankhanhdigital/" target="_blank">facebook.com/vankhanhdigital</a></td></tr>
        <tr><td class="mute">Zalo / Điện thoại</td><td class="mono"><b>0325456250</b> <button class="btn s g n" style="margin-left:6px" onclick="copyText('0325456250','SĐT / Zalo')">Sao chép</button></td></tr>
      </table></div>
      <div class="row">
        <a class="btn n" href="https://www.facebook.com/vankhanhdigital/" target="_blank">Mở Facebook</a>
        <a class="btn b n" href="https://zalo.me/0325456250" target="_blank">Nhắn Zalo 0325456250</a>
      </div>
    </div>

    <div class="card">
      <h2>Ủng hộ phát triển (Donate)</h2>
      <p class="hint" style="margin:0 0 12px">Nếu phần mềm hữu ích, bạn có thể quét mã QR ủng hộ một ly cà phê để tác giả tiếp tục duy trì và tối ưu các bản cập nhật mới.</p>
      <div class="donate-box" style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;justify-content:center">
        <div style="background:#fff;padding:6px;border-radius:10px;border:1px solid #dbe4f0;line-height:0">
          <img src="/static/img/bank_qr.jpg" alt="QR Ngân hàng MB Bank" style="width:146px;height:146px;display:block;border-radius:6px">
        </div>
        <div style="flex:1;min-width:170px;text-align:left">
          <div class="mute" style="font-size:12.5px;font-weight:600">Ngân hàng Quân đội — MB Bank</div>
          <div class="donate-stk" style="margin:4px 0">0325456250</div>
          <div style="font-size:13px;margin-bottom:12px">Chủ tài khoản: <b>VĂN KHÁNH</b></div>
          <button class="btn s n" onclick="copyText('0325456250','STK MB Bank 0325456250')">${ico('copy', 13)} Sao chép số tài khoản</button>
        </div>
      </div>
    </div>
  </div>

  <div class="card">
    <h2>Thông số kết nối cơ bản</h2>
    <div class="onb-grid" style="margin:0">
      <div class="onb-kv"><small>Địa chỉ quản trị</small><b>http://${esc((S.lan && S.lan.ip) || '192.168.5.1')}</b></div>
      <div class="onb-kv"><small>Tên Wi-Fi mặc định</small><b>Van Khanh / Van Khanh 5G (Không mật khẩu)</b></div>
      <div class="onb-kv"><small>Múi giờ hệ thống</small><b>GMT+7 (Tự động)</b></div>
    </div>
  </div>`;
}

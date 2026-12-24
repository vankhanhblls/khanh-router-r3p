// VPN Manager, Wi-Fi (KHANH) & LAN / GMT+7 System Settings

let VPN_TAB = 'links'; // 'links' | 'vpn' | 'proxy'
let VPN_EDIT = null;
const NETS = ['tcp', 'ws', 'grpc', 'h2', 'httpupgrade', 'xhttp'];
const FPS = ['', 'chrome', 'firefox', 'safari', 'ios', 'android', 'edge', 'random'];
const opt = (a, cur) => a.map(x => `<option ${x === cur ? 'selected' : ''}>${x}</option>`).join('');

function vVpn() {
  const d = S.data || {}, st = d.settings || {}, pxs = d.proxies || [];
  const e = VPN_EDIT ? pxs.find(x => x.id === VPN_EDIT) : null;

  const formHtml = {
    links: `<label>Dán link vless:// hoặc vmess:// (mỗi dòng 1 link)</label>
      <textarea id="vl_txt" rows="4" placeholder="vless://uuid@host:443?type=ws&security=tls&sni=example.com#TenVPN"></textarea>
      <div class="row" style="margin-top:10px"><button class="btn n" onclick="go('vpn_links',{text:val('vl_txt')})">Nhập danh sách VPN</button></div>`,
    vpn: `<div class="grid g3">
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
    proxy: `<div class="grid g3">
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
    const stHtml = p.status === 'Live'
      ? `<span style="color:var(--ok)">● ${esc(p.ping)}</span> <span class="mute">${esc(p.country || '')}</span> <span class="mono mute">${esc(p.ip_out || '')}</span>`
      : (p.status === 'Die' ? '<span style="color:var(--red)">● Không phản hồi</span>' : '<span class="mute">○ Chưa kiểm tra</span>');
    return `<div class="item">
      <div class="ih" style="justify-content:space-between">
        <div class="row n" style="gap:6px">
          <b>${esc(p.name)}</b>
          <span class="tag b">${esc(p.type.toUpperCase())}</span>
          ${isMain ? '<span class="tag g">Đang dùng toàn mạng</span>' : ''}
        </div>
        <span class="mono mute">${esc(p.ip)}:${esc(p.port)}</span>
      </div>
      <div class="ib" id="vi_${p.id}">${stHtml}</div>
      <div class="row" style="gap:6px">
        <button class="btn s ${isMain ? 'r' : ''} n" onclick="vpnQuickGlobal('${p.id}',${!isMain})">${isMain ? 'Tắt toàn mạng' : 'Chạy toàn mạng'}</button>
        <button class="btn s g n" onclick="vpnTestOne('${p.id}')">Test ping</button>
        <button class="btn s g n" onclick="vpnCopyLink('${p.id}')">Sao chép link</button>
        <button class="btn s a n" onclick="VPN_EDIT='${p.id}';VPN_TAB='${['vmess', 'vless'].includes(p.type) ? 'vpn' : 'proxy'}';render();scrollTo(0,0)">Sửa</button>
        <button class="btn s r n" onclick="go('vpn_del',{id:'${p.id}'},{ask:'Xóa máy chủ VPN này?'})">Xóa</button>
      </div>
    </div>`;
  }).join('');

  return `
  <div class="card">
    <h2>Chế độ VPN toàn mạng &amp; Chống rò rỉ
      <span class="pill n ${S.vpn_running ? 'acc' : ''}">${S.vpn_running ? 'VPN Đang chạy' : 'VPN Đang tắt'}</span>
    </h2>
    <div class="grid g2">
      <div>
        <label class="chk"><input type="checkbox" id="vg_on" ${st.global_on ? 'checked' : ''}>Bật VPN cho toàn bộ thiết bị kết nối vào router</label>
        <div class="f"><label>Máy chủ VPN chính</label>
          <select id="vg_px"><option value="">— Chọn máy chủ VPN —</option>${pxs.map(p => `<option value="${p.id}" ${p.id === st.global_proxy ? 'selected' : ''}>${esc(p.name)} (${esc(p.type.toUpperCase())})</option>`).join('')}</select>
        </div>
      </div>
      <div>
        <div class="f"><label>Chế độ DNS</label>
          <select id="vg_dns"><option value="exit" ${st.dns_mode === 'exit' ? 'selected' : ''}>Theo IP thoát VPN (khuyên dùng — chống lộ DNS)</option><option value="custom" ${st.dns_mode === 'custom' ? 'selected' : ''}>DNS cố định qua VPN (1.1.1.1)</option></select>
        </div>
        <label class="chk"><input type="checkbox" id="vg_mux" ${st.mux ? 'checked' : ''}>Bật Mux (tăng tốc duyệt web nhiều kết nối nhỏ)</label>
      </div>
    </div>
    <p class="hint" style="margin:0 0 12px">Tự động khóa chống rò rỉ IPv6, chặn QUIC (UDP 443) và tối ưu khung gói TCP cho mạng 4G. Nếu muốn chỉ 1 máy đi VPN, hãy tắt Toàn mạng và chọn ở bảng Thiết bị ngoài Trang chủ.</p>
    <div class="row">
      <button class="btn n" onclick="saveVpnGlobal()">Lưu &amp; Áp dụng VPN</button>
      <button class="btn g n" onclick="go('restart_vpn',{})">Khởi động lại VPN</button>
    </div>
  </div>

  <div class="card">
    <h2>Thêm máy chủ VPN / Proxy</h2>
    <div class="tabs">
      ${[['links', 'Dán link VLESS / VMess'], ['vpn', 'Nhập chi tiết VPN'], ['proxy', 'HTTP / SOCKS5']].map(t => `<button class="btn s ${VPN_TAB === t[0] ? '' : 'g'} n" onclick="VPN_TAB='${t[0]}';VPN_EDIT=null;render()">${t[1]}</button>`).join('')}
    </div>
    ${formHtml}
  </div>

  <div class="card">
    <h2>Danh sách máy chủ (${pxs.length})
      <span class="row n" style="gap:6px">
        <button class="btn s g n" onclick="go('vpn_ping_all',{})">Ping tất cả</button>
        <button class="btn s g n" onclick="vpnTestAll()">Test chi tiết tất cả</button>
        <button class="btn s r n" onclick="go('vpn_clean',{},{ask:'Xóa các máy chủ không phản hồi?'})">Dọn server chết</button>
      </span>
    </h2>
    ${rows || '<span class="mute">Chưa có máy chủ VPN nào. Hãy dán link vless:// hoặc vmess:// ở phía trên.</span>'}
  </div>`;
}

function saveVpnGlobal() {
  go('vpn_settings', {
    global_on: val('vg_on'),
    global_proxy: val('vg_px'),
    dns_mode: val('vg_dns'),
    dns_custom: '1.1.1.1',
    udp_mode: 'direct',
    mux: val('vg_mux'),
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
    dns_mode: st.dns_mode || 'exit',
    dns_custom: st.dns_custom || '1.1.1.1',
    udp_mode: 'direct',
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

async function vpnTestOne(id) {
  const el = $('#vi_' + id);
  if (el) el.innerHTML = '<span style="color:var(--amb)">Đang đo độ trễ thực tế…</span>';
  try {
    const r = await call('/api/check_vpn/' + id);
    const p = (S.data.proxies || []).find(x => x.id === id);
    if (p) Object.assign(p, r);
    if (el) {
      el.innerHTML = r.status === 'Live'
        ? `<span style="color:var(--ok)">● ${esc(r.ping)}</span> <span class="mute">${esc(r.country || '')}</span> <span class="mono mute">${esc(r.ip_out || '')}</span>`
        : '<span style="color:var(--red)">● Không phản hồi</span>';
    }
  } catch (e) {}
}
async function vpnTestAll() { for (const p of (S.data.proxies || [])) await vpnTestOne(p.id); }
async function vpnCopyLink(id) { const r = await go('vpn_link', { id }, { reload: false }); if (r && r.link) copyText(r.link, 'Link VPN'); }

// ---- Cài đặt Wi-Fi (KHANH / KHANH_5G) ----
function vWifi() {
  const list = S.wifi || [];
  const ch2 = ['auto', '1', '2', '3', '4', '5', '6', '7', '8', '9', '10', '11', '12', '13'];
  const ch5 = ['auto', '36', '40', '44', '48', '149', '153', '157', '161', '165'];

  return list.map(w => {
    const id = w.radio;
    const chs = w.band === '5g' ? ch5 : ch2;
    return `<div class="card">
      <h2>Wi-Fi ${w.band === '5g' ? '5 GHz' : '2.4 GHz'} — ${esc(w.ssid)}
        <span class="tag ${w.disabled ? 'r' : 'g'}">${w.disabled ? 'Đang tắt' : 'Đang phát'}</span>
      </h2>
      <div class="grid g3">
        <div><label>Tên Wi-Fi (SSID)</label><input id="wf_s_${id}" value="${esc(w.ssid)}"></div>
        <div><label>Bảo mật</label><select id="wf_e_${id}">${[['psk2', 'WPA2 (Khuyên dùng)'], ['sae', 'WPA3'], ['none', 'Không mật khẩu']].map(x => `<option value="${x[0]}" ${w.enc === x[0] ? 'selected' : ''}>${x[1]}</option>`).join('')}</select></div>
        <div><label>Mật khẩu (≥ 8 ký tự)</label>
          <div class="pw-wrap"><input id="wf_k_${id}" type="password" value="${esc(w.key)}"><button type="button" class="pw-btn" onclick="togglePw('wf_k_${id}',this)">Hiện</button></div>
        </div>
        <div><label>Kênh phát</label><select id="wf_c_${id}">${chs.map(c => `<option value="${c}" ${String(w.channel) === c ? 'selected' : ''}>${c === 'auto' ? 'Tự động' : 'Kênh ' + c}</option>`).join('')}</select></div>
        <div><label>Công suất phát</label><select id="wf_t_${id}">
          <option value="" ${!w.txpower ? 'selected' : ''}>Tối đa (mặc định)</option>
          <option value="high" ${String(w.txpower) === '20' ? 'selected' : ''}>Cao (20 dBm)</option>
          <option value="mid" ${String(w.txpower) === '14' ? 'selected' : ''}>Vừa (14 dBm)</option>
          <option value="low" ${String(w.txpower) === '8' ? 'selected' : ''}>Thấp (8 dBm)</option>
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

// ---- LAN & Hệ thống tối giản (IP 192.168.5.1, GMT+7, Mật khẩu, Reboot) ----
function vLanSys() {
  const l = S.lan || {}, tm = S.time || {};
  return `<div class="grid g2">
    <div class="card">
      <h2>Cài đặt Mạng LAN</h2>
      <div class="grid g2">
        <div class="f"><label>Địa chỉ IP Router</label><input id="lan_ip" class="mono" value="${esc(l.ip || '192.168.5.1')}"></div>
        <div class="f"><label>Subnet Mask</label><input id="lan_mask" class="mono" value="${esc(l.mask || '255.255.255.0')}"></div>
        <div class="f"><label>DHCP bắt đầu từ (.x)</label><input id="lan_st" type="number" inputmode="numeric" value="${esc(l.dhcp_start || 100)}"></div>
        <div class="f"><label>Số lượng IP cấp phát</label><input id="lan_lm" type="number" inputmode="numeric" value="${esc(l.dhcp_limit || 150)}"></div>
      </div>
      <div class="f"><label>DNS tùy chỉnh (trống = tự động)</label><input id="lan_dns" class="mono" value="${esc(l.dns || '')}" placeholder="1.1.1.1 8.8.8.8"></div>
      <button class="btn" onclick="go('lan',{ip:val('lan_ip'),mask:val('lan_mask'),dhcp_start:val('lan_st'),dhcp_limit:val('lan_lm'),dns:val('lan_dns')},{ask:'Lưu cấu hình LAN? Nếu đổi IP, hãy truy cập lại bằng địa chỉ IP mới.'})">Lưu cấu hình LAN</button>
    </div>

    <div class="card">
      <h2>Thời gian hệ thống (Cố định GMT+7)</h2>
      <div class="tbl" style="margin-bottom:12px"><table>
        <tr><td class="mute">Giờ hiện tại</td><td class="mono"><b>${esc(tm.now || '—')}</b></td></tr>
        <tr><td class="mute">Múi giờ bắt buộc</td><td class="mono">GMT+7 (Asia/Ho_Chi_Minh)</td></tr>
        <tr><td class="mute">Nguồn đồng bộ</td><td><span class="tag ${tm.synced ? 'g' : 'a'}">${esc(tm.source || 'Đang dò tự động')}</span></td></tr>
      </table></div>
      <p class="hint" style="margin:0 0 12px">Hệ thống luôn ép múi giờ GMT+7 và tự động cập nhật thời gian qua sóng trạm 4G (NITZ — không cần data), cổng nhà mạng, Internet hoặc VPN.</p>
      <div class="row">
        <button class="btn n" onclick="go('time_sync',{})">Tự lấy giờ (4G / Mạng)</button>
        <button class="btn g n" onclick="go('time_sync',{ts:Math.floor(Date.now()/1000)})">Lấy theo thiết bị này</button>
      </div>
    </div>

    <div class="card">
      <h2>Đổi mật khẩu quản trị</h2>
      <p class="hint" style="margin:0 0 10px">Tài khoản đang dùng: <b class="mono">${esc(S.user || 'admin')}</b>${S.is_default_pw ? ' (mặc định: admin)' : ''}</p>
      <div class="f"><label>Mật khẩu hiện tại</label><input id="pw_old" type="password" placeholder="Mặc định: admin"></div>
      <div class="f"><label>Mật khẩu mới (≥ 4 ký tự)</label><input id="pw_new" type="password" placeholder="Nhập mật khẩu mới"></div>
      <button class="btn" onclick="go('password',{old:val('pw_old'),new:val('pw_new')})">Cập nhật mật khẩu</button>
    </div>

    <div class="card">
      <h2>Điều khiển thiết bị</h2>
      <p class="hint" style="margin:0 0 12px">Phiên bản <b>KHANH OS v${esc(S.ver || '12.0.0')}</b> — phiên bản siêu nhẹ chỉ gồm 4G, VPN, Wi-Fi và LAN.</p>
      <div class="row">
        <button class="btn g n" onclick="go('restart_vpn',{})">Khởi động lại VPN</button>
        <button class="btn g n" onclick="go('restart_net',{},{ask:'Khởi động lại mạng?'})">Khởi động lại mạng</button>
        <button class="btn a n" onclick="go('reboot',{},{ask:'Khởi động lại thiết bị router?'})">Khởi động lại Router</button>
      </div>
      <div class="sep"></div>
      <button class="btn g s" onclick="openGuideModal()">Mở lại Hướng dẫn nhanh</button>
    </div>
  </div>`;
}

// Built-in Proxy / VPN Server & Multi-PPPoE Dialer Manager

let PSRV = {
  d: null,
  busy: false,
  linkScope: 'both',   // 'public' | 'local' | 'both'
  linkFmt: 'uri',      // 'uri' | 'short'
  ppMode: null,
  ppShared: null,
  ppCount: null,
};

function _genRandPass(len = 12) {
  const ch = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789';
  let s = '';
  for (let i = 0; i < len; i++) s += ch[Math.floor(Math.random() * ch.length)];
  return s;
}

function _genUuid4() {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => {
    const r = (Math.random() * 16) | 0;
    return (c === 'x' ? r : ((r & 0x3) | 0x8)).toString(16);
  });
}

function psrvCopy(txt, label) {
  if (!txt) return toast('Chưa có đường dẫn để sao chép', true);
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(txt).then(() => toast('Đã sao chép ' + (label || 'link'))).catch(() => prompt(label || 'Sao chép:', txt));
  } else {
    prompt(label || 'Sao chép:', txt);
  }
}

function psrvGetAllLinks(scope, fmt) {
  const d = PSRV.d;
  if (!d || !Array.isArray(d.entries)) return [];
  const out = [];
  d.entries.forEach(e => {
    const valLink = scope === 'local'
      ? (fmt === 'short' ? (e.local_short || e.local_link) : e.local_link)
      : (fmt === 'short' ? (e.public_short || e.public_link) : e.public_link);
    if (valLink) out.push(valLink);
  });
  return out;
}

function psrvCopyAll(scope) {
  const lines = psrvGetAllLinks(scope, PSRV.linkFmt);
  if (!lines.length) return toast(scope === 'public' ? 'Chưa có IP công khai (hãy kiểm tra kết nối PPPoE)' : 'Chưa có link nào', true);
  psrvCopy(lines.join('\n'), `${lines.length} link ${scope === 'public' ? 'Công khai' : 'Cục bộ'}`);
}

function psrvDownload(scope) {
  const lines = psrvGetAllLinks(scope, PSRV.linkFmt);
  if (!lines.length) return toast('Chưa có link để tải xuống', true);
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([lines.join('\n') + '\n'], { type: 'text/plain;charset=utf-8' }));
  a.download = `khanh-proxy-${scope}-${PSRV.linkFmt}.txt`;
  a.click();
}

function vServer() {
  const d = PSRV.d;
  if (!d) {
    return `<div class="card"><h2>Proxy / VPN Server &amp; Quay đa luồng PPPoE</h2><span class="mute">Đang tải cấu hình server…</span></div>`;
  }
  const pp = d.pppoe || {};
  const sv = d.server || {};
  const streams = d.streams || [];
  const entries = d.entries || [];
  const upCnt = streams.filter(x => x.up).length;
  const hasCgnat = streams.some(x => x.up && x.is_cgnat);

  const curMode = PSRV.ppMode || pp.mode || 'single';
  const curShared = PSRV.ppShared !== null ? PSRV.ppShared : (pp.shared_auth !== false);
  const curCount = PSRV.ppCount || pp.count || 2;
  const protos = sv.protocols || ['socks5'];

  // Bảng cấu hình riêng từng luồng khi tắt "Dùng chung tài khoản" ở chế độ Đa luồng
  let perStreamRows = '';
  if (curMode === 'multi') {
    const mapById = {};
    (pp.streams || []).forEach(x => { mapById[x.id] = x; });
    const rows = [];
    for (let i = 1; i <= curCount; i++) {
      const st = mapById[i] || { id: i, name: 'PPPoE-' + i, user: '', pass: '', enabled: true };
      rows.push(`<tr>
        <td style="width:42px"><label class="chk" style="margin:0"><input type="checkbox" id="pps_on_${i}" ${st.enabled !== false ? 'checked' : ''}></label></td>
        <td><input id="pps_nm_${i}" value="${esc(st.name || ('PPPoE-' + i))}" placeholder="PPPoE-${i}"></td>
        ${!curShared ? `<td><input id="pps_u_${i}" value="${esc(st.user || '')}" placeholder="Tài khoản luồng ${i}"></td>
        <td><input id="pps_p_${i}" type="password" value="${esc(st.pass || '')}" placeholder="Mật khẩu luồng ${i}"></td>` : ''}
      </tr>`);
    }
    perStreamRows = `<div class="tbl" style="margin-top:12px"><table>
      <tr><th>Bật</th><th>Tên luồng</th>${!curShared ? '<th>Tài khoản PPPoE</th><th>Mật khẩu PPPoE</th>' : ''}</tr>
      ${rows.join('')}
    </table></div>`;
  }

  // Bảng trạng thái live các luồng PPPoE
  const streamStatusRows = streams.map(s => `<tr>
    <td><b>${esc(s.name)}</b><div class="mono mute" style="font-size:11px">${esc(s.iface)}${s.mac ? ' · ' + esc(s.mac) : ''}</div></td>
    <td>${s.up ? '<span class="tag g">Online</span>' : '<span class="tag r">Chưa kết nối</span>'}</td>
    <td class="mono">${s.ip ? `<b>${esc(s.ip)}</b>${s.is_cgnat ? ' <span class="tag a" title="Dải IP nội bộ nhà mạng / CGNAT, kết nối công khai từ ngoài Internet có thể bị chặn">CGNAT</span>' : ' <span class="tag g">Public</span>'}` : '—'}</td>
    <td class="mono mute">${s.uptime ? dur(s.uptime) : '—'}</td>
    <td><button class="btn s g n" onclick="psrvRedial('${s.id}')">${ico('refresh', 13)} Đổi IP</button></td>
  </tr>`).join('');

  // Danh sách link Cục bộ & Công khai
  const scope = PSRV.linkScope;
  const fmt = PSRV.linkFmt;
  const linkCards = entries.map(e => {
    const locTxt = fmt === 'short' ? (e.local_short || e.local_link) : e.local_link;
    const pubTxt = fmt === 'short' ? (e.public_short || e.public_link) : e.public_link;
    return `<div class="item">
      <div class="ih" style="justify-content:space-between">
        <div class="row n" style="gap:6px">
          <b>${esc(e.stream_name)}</b>
          <span class="tag b">${esc(e.proto.toUpperCase())}</span>
          <span class="tag">Port ${esc(e.port)}</span>
          ${e.stream_up ? `<span class="tag g">${esc(e.stream_ip)}</span>` : '<span class="tag r">Chưa có IP</span>'}
        </div>
        <div class="row n" style="gap:6px">
          <button class="btn s g n" onclick="psrvCopy('${esc(locTxt)}','Link Cục bộ')">Chép LAN</button>
          <button class="btn s b n" ${pubTxt ? '' : 'disabled'} onclick="psrvCopy('${esc(pubTxt)}','Link Công khai')">Chép Công khai</button>
        </div>
      </div>
      ${(scope === 'both' || scope === 'local') ? `<div class="ib" style="margin-bottom:4px"><span class="tag">Cục bộ</span><span class="mono" style="word-break:break-all">${esc(locTxt)}</span></div>` : ''}
      ${(scope === 'both' || scope === 'public') ? `<div class="ib" style="margin-bottom:0"><span class="tag b">Công khai</span><span class="mono" style="word-break:break-all">${pubTxt ? esc(pubTxt) : '<span class="mute">Đang chờ IP công khai từ PPPoE (hoặc nhập tên miền DDNS ở trên)</span>'}</span></div>` : ''}
    </div>`;
  }).join('');

  return `
  <div class="card" style="padding:14px 18px">
    <div class="row" style="justify-content:space-between;align-items:center">
      <div class="row n" style="gap:8px;flex-wrap:wrap">
        <span class="pill n ${d.running ? 'up' : 'dn'}">Proxy Server: ${d.running ? 'Đang chạy' : 'Đang dừng'}</span>
        <span class="pill n ${upCnt ? 'up' : ''}">${pp.mode === 'multi' && pp.enabled ? `Đa luồng PPPoE (${upCnt}/${streams.length} Online)` : `PPPoE đơn luồng (${upCnt ? 'Online' : 'Chờ IP'})`}</span>
        <span class="pill n ${sv.public_access && sv.enabled ? 'up' : ''}">Công khai WAN: ${sv.public_access ? 'BẬT' : 'TẮT'}</span>
      </div>
      <div class="row n" style="gap:6px">
        <button class="btn s ${sv.enabled ? 'r' : ''} n" onclick="psrvToggle(${!sv.enabled})">${sv.enabled ? 'Tắt Server' : 'Bật Server'}</button>
        <button class="btn s b n" onclick="psrvRedial('all')">${ico('refresh', 13)} Quay lại tất cả IP</button>
        <button class="btn s g n" onclick="psrvLoad(true)">Làm mới</button>
      </div>
    </div>
  </div>

  ${d.last_err ? `<div class="note err">${esc(d.last_err)}</div>` : ''}
  ${hasCgnat ? `<div class="note">Một số luồng đang nhận IP dải nội bộ/CGNAT (100.64.x.x hoặc 10.x). Link Cục bộ vẫn chạy bình thường, còn để truy cập từ ngoài Internet bằng Link Công khai bạn cần đường truyền có IP Public thật từ nhà mạng.</div>` : ''}

  <div class="grid g2">
    <div class="card">
      <h2>Quay PPPoE &amp; Đa luồng PPPoE</h2>
      <p class="hint" style="margin-top:0">Hỗ trợ quay 1 luồng WAN chính hoặc quay song song nhiều luồng PPPoE (mỗi luồng 1 IP công khai riêng biệt) để cấp ra nhiều Proxy/VPN độc lập.</p>
      <div class="grid g2" style="margin-top:10px">
        <div>
          <label>Chế độ quay PPPoE</label>
          <select id="pp_mode" onchange="PSRV.ppMode=this.value;render()">
            <option value="single" ${curMode === 'single' ? 'selected' : ''}>Đơn luồng (WAN PPPoE chính)</option>
            <option value="multi" ${curMode === 'multi' ? 'selected' : ''}>Đa luồng PPPoE (Nhiều IP song song)</option>
          </select>
        </div>
        ${curMode === 'multi' ? `<div>
          <label>Số luồng quay song song (1–16)</label>
          <input id="pp_cnt" type="number" inputmode="numeric" min="1" max="16" value="${esc(curCount)}" onchange="psrvCountChg(this.value)">
        </div>` : `<div>
          <label>VLAN ID (tùy chọn, trống = mặc định)</label>
          <input id="pp_vlan" type="number" inputmode="numeric" min="1" max="4094" value="${esc(pp.vlan_id || '')}" placeholder="vd: 35">
        </div>`}
      </div>

      ${curMode === 'multi' ? `<div class="grid g2" style="margin-top:10px">
        <div>
          <label>VLAN ID (tùy chọn, trống = mặc định)</label>
          <input id="pp_vlan" type="number" inputmode="numeric" min="1" max="4094" value="${esc(pp.vlan_id || '')}" placeholder="vd: 35">
        </div>
        <div style="display:flex;align-items:flex-end">
          <label class="chk" style="margin:0 0 8px"><input type="checkbox" id="pp_sh" ${curShared ? 'checked' : ''} onchange="PSRV.ppShared=this.checked;render()">Dùng chung 1 tài khoản cho mọi luồng</label>
        </div>
      </div>` : ''}

      ${(curMode === 'single' || curShared) ? `<div class="grid g2" style="margin-top:10px">
        <div><label>Tài khoản PPPoE</label><input id="pp_u" value="${esc(pp.shared_user || '')}" placeholder="tài khoản nhà mạng cấp"></div>
        <div><label>Mật khẩu PPPoE</label><div class="pw-wrap"><input id="pp_p" type="password" value="${esc(pp.shared_pass || '')}" placeholder="mật khẩu PPPoE"><button type="button" class="pw-btn" onclick="togglePw('pp_p',this)">Hiện</button></div></div>
      </div>` : ''}

      ${perStreamRows}

      <div class="row" style="margin-top:14px">
        <button class="btn n" onclick="psrvSavePppoe(true)">Lưu &amp; Quay PPPoE</button>
        ${pp.enabled ? `<button class="btn g n" onclick="psrvSavePppoe(false)">Tắt đa luồng</button>` : ''}
      </div>
    </div>

    <div class="card">
      <h2>Cấu hình Proxy / VPN Server</h2>
      <p class="hint" style="margin-top:0">Tự động tạo máy chủ Proxy/VPN gắn thẳng với từng luồng PPPoE, hỗ trợ truy cập nội bộ (LAN) và công khai (Internet).</p>
      <div class="f" style="margin-top:10px">
        <label>Giao thức muốn tạo</label>
        <div class="row" style="gap:12px">
          ${[['socks5', 'SOCKS5'], ['http', 'HTTP Proxy'], ['vless', 'VLESS'], ['vmess', 'VMess']].map(p =>
            `<label class="chk n" style="margin:0"><input type="checkbox" id="sv_pr_${p[0]}" ${protos.includes(p[0]) ? 'checked' : ''}>${p[1]}</label>`
          ).join('')}
        </div>
      </div>

      <div class="grid g2">
        <div><label>Cổng bắt đầu (tự chia không trùng)</label><input id="sv_port" type="number" inputmode="numeric" min="1025" max="60000" value="${esc(sv.base_port || 10800)}"></div>
        <div><label>Tên miền DDNS công khai (tùy chọn)</label><input id="sv_host" value="${esc(sv.public_host || '')}" placeholder="trống = tự lấy IP PPPoE"></div>
      </div>

      <div class="grid g2" style="margin-top:10px">
        <div><label>Tài khoản (SOCKS5 / HTTP)</label><input id="sv_u" value="${esc(sv.user || 'khanh')}"></div>
        <div><label>Mật khẩu (SOCKS5 / HTTP)</label>
          <div class="row" style="flex-wrap:nowrap;gap:6px">
            <div class="pw-wrap" style="flex:1"><input id="sv_p" type="password" value="${esc(sv.pass || '')}"><button type="button" class="pw-btn" onclick="togglePw('sv_p',this)">Hiện</button></div>
            <button type="button" class="btn s g n" onclick="$('#sv_p').value=_genRandPass(12);$('#sv_p').type='text'">Tạo mới</button>
          </div>
        </div>
      </div>

      <div class="f" style="margin-top:10px">
        <label>UUID (cho VLESS / VMess)</label>
        <div class="row" style="flex-wrap:nowrap;gap:6px">
          <input id="sv_uuid" class="mono" value="${esc(sv.uuid || '')}">
          <button type="button" class="btn s g n" onclick="$('#sv_uuid').value=_genUuid4()">Tạo UUID</button>
        </div>
      </div>

      <label class="chk"><input type="checkbox" id="sv_pub" ${sv.public_access !== false ? 'checked' : ''}>Cho phép truy cập công khai từ Internet (tự mở cổng tường lửa)</label>
      <label class="chk"><input type="checkbox" id="sv_on" ${sv.enabled ? 'checked' : ''}>Kích hoạt Proxy / VPN Server</label>
      <div class="row" style="margin-top:10px">
        <button class="btn n" onclick="psrvSaveServer()">Lưu &amp; Khởi chạy Server</button>
      </div>
    </div>
  </div>

  <div class="card">
    <h2>Trạng thái các luồng PPPoE <span>${upCnt}/${streams.length} Online</span></h2>
    <div class="tbl"><table>
      <tr><th>Luồng</th><th>Trạng thái</th><th>Địa chỉ IP</th><th>Thời gian kết nối</th><th></th></tr>
      ${streamStatusRows || '<tr><td colspan=5 class="mute">Chưa có luồng PPPoE nào.</td></tr>'}
    </table></div>
  </div>

  <div class="card">
    <h2>Danh sách Link Cục bộ (LAN) &amp; Link Công khai (Public WAN)
      <span class="row n" style="gap:6px">
        <button class="btn s ${scope === 'both' ? '' : 'g'} n" onclick="PSRV.linkScope='both';render()">Cả hai</button>
        <button class="btn s ${scope === 'public' ? '' : 'g'} n" onclick="PSRV.linkScope='public';render()">Công khai</button>
        <button class="btn s ${scope === 'local' ? '' : 'g'} n" onclick="PSRV.linkScope='local';render()">Cục bộ</button>
        <button class="btn s ${fmt === 'uri' ? 'b' : 'g'} n" onclick="PSRV.linkFmt=PSRV.linkFmt==='uri'?'short':'uri';render()">${fmt === 'uri' ? 'Đang xem: Link chuẩn' : 'Đang xem: IP:Port:User:Pass'}</button>
      </span>
    </h2>
    <div class="row" style="margin-bottom:12px">
      <button class="btn s g n" onclick="psrvCopyAll('local')">Sao chép tất cả LAN</button>
      <button class="btn s b n" onclick="psrvCopyAll('public')">Sao chép tất cả Công khai</button>
      <button class="btn s g n" onclick="psrvDownload('public')">${ico('dl', 13)} Tải file Public .txt</button>
      <button class="btn s g n" onclick="psrvDownload('local')">${ico('dl', 13)} Tải file LAN .txt</button>
      <button class="btn s a n" onclick="go('psrv_import_local',{proto:'socks5'})">Thêm vào Kho Proxy router</button>
    </div>
    ${linkCards || '<span class="mute">Hãy chọn giao thức và bấm Lưu &amp; Khởi chạy Server để sinh link.</span>'}
  </div>`;
}

function psrvCountChg(v) {
  PSRV.ppCount = Math.max(1, Math.min(16, parseInt(v, 10) || 2));
  render();
}

async function psrvLoad(notify) {
  if (notify) toast('Đang cập nhật trạng thái Proxy Server & PPPoE…');
  const r = await call('/api/do', { a: 'psrv_status' }).catch(() => null);
  if (r && r.ok) {
    PSRV.d = r;
    PSRV.ppMode = null;
    PSRV.ppShared = null;
    PSRV.ppCount = null;
    if (page === 'server') render();
  }
}

async function psrvToggle(on) {
  const r = await go('psrv_toggle', { enabled: !!on }, { reload: false });
  if (r && r.ok) psrvLoad(false);
}

async function psrvRedial(id) {
  const ask = id === 'all' ? 'Quay lại toàn bộ các luồng PPPoE để nhận IP công khai mới?' : `Quay lại luồng PPPoE #${id} để đổi IP mới?`;
  const r = await go('pppoe_redial', { id }, { ask, reload: false });
  if (r && r.ok) {
    setTimeout(() => psrvLoad(false), 6000);
    setTimeout(() => psrvLoad(false), 12000);
  }
}

async function psrvSavePppoe(enabled) {
  const mode = val('pp_mode') || 'single';
  const shared = mode === 'single' ? true : !!val('pp_sh');
  const count = mode === 'multi' ? Math.max(1, Math.min(16, parseInt(val('pp_cnt')) || 2)) : 1;
  const streams = [];
  if (mode === 'multi') {
    for (let i = 1; i <= count; i++) {
      streams.push({
        id: i,
        name: val('pps_nm_' + i) || ('PPPoE-' + i),
        enabled: !!val('pps_on_' + i),
        user: shared ? '' : val('pps_u_' + i),
        pass: shared ? '' : val('pps_p_' + i),
      });
    }
  }
  const r = await go('pppoe_save', {
    enabled: !!enabled,
    mode,
    shared_auth: shared,
    shared_user: val('pp_u'),
    shared_pass: val('pp_p'),
    vlan_id: val('pp_vlan'),
    count,
    streams,
  }, { reload: false });
  if (r && r.ok) {
    setTimeout(() => psrvLoad(false), 5000);
    setTimeout(() => psrvLoad(false), 11000);
  }
}

async function psrvSaveServer() {
  const protocols = ['socks5', 'http', 'vless', 'vmess'].filter(p => val('sv_pr_' + p));
  const r = await go('psrv_save', {
    enabled: !!val('sv_on'),
    protocols,
    base_port: parseInt(val('sv_port')) || 10800,
    user: val('sv_u'),
    pass: val('sv_p'),
    uuid: val('sv_uuid'),
    public_access: !!val('sv_pub'),
    public_host: val('sv_host'),
  }, { reload: false });
  if (r && r.ok) psrvLoad(false);
}

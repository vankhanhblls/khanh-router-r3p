// Usage, speedtest, Telegram, guide, system, updater, setup wizard & boot
let USG = { t: 0, d: null };
function usageHTML() {
  const u = USG.d;
  if (!u) return '<h2>Dung lượng sử dụng</h2><span class="mute">Đang tải…</span>';
  const nameOf = mac => {
    const m = (S.data.devices || {})[mac] || {}, c = S.clients.find(x => x.mac == mac) || {}, l = S.leases.find(x => (x.mac || '').toUpperCase() == mac) || {};
    return m.alias || c.name || l.name || mac;
  };
  const rows = Object.entries(u.dev).map(([mac, v]) => ({ mac, ...v })).sort((a, b) => (b.rx + b.tx) - (a.rx + a.tx));
  const mx = Math.max(1, ...u.days.map(d => u.daily[d][0] + u.daily[d][1]));
  return `<h2>Dung lượng sử dụng ${u.days.length} ngày gần nhất <button class="btn s g n" onclick="USG.t=0;loadUsage()">Làm mới</button></h2>
    <div style="margin-bottom:14px">${u.days.map(d => `<div class="row" style="gap:6px;margin-bottom:2px"><span class="mono mute n" style="min-width:60px">${esc(d.slice(5))}</span><div class="prog" style="margin:8px 0;flex:1"><i style="width:${Math.round((u.daily[d][0] + u.daily[d][1]) / mx * 100)}%"></i></div><span class="mono n">↓${bytes(u.daily[d][0])} ↑${bytes(u.daily[d][1])}</span></div>`).join('')}</div>
    <div class="tbl"><table><tr><th>Thiết bị</th><th>Hôm nay</th><th>Tổng ${u.days.length} ngày</th></tr>${rows.map(r => `<tr><td><b>${esc(nameOf(r.mac))}</b><div class="mono mute" style="font-size:11px">${esc(r.mac)}</div></td><td class="mono">${bytes(r.trx + r.ttx)}</td><td class="mono">↓${bytes(r.rx)} ↑${bytes(r.tx)}</td></tr>`).join('') || '<tr><td colspan=3 class="mute">Chưa có dữ liệu dung lượng.</td></tr>'}</table></div>`;
}
async function loadUsage() {
  if (USG.d && Date.now() - USG.t < 60000) return;
  USG.t = Date.now();
  const r = await call('/api/do', { a: 'usage', days: 7 }).catch(() => null);
  if (r && r.ok) { USG.d = r; const e = $('#usage-box'); if (e && page == 'clients') e.innerHTML = usageHTML(); }
}
async function speedTest() {
  const e = $('#st-out'); e.hidden = false; e.textContent = 'Đang đo tốc độ (tối đa khoảng 30 giây)…';
  const r = await go('speedtest', { proxy_id: val('stp') }, { reload: false });
  e.textContent = r && r.out ? r.out : ((r && r.error) || 'Không đo được tốc độ');
}
const tgSave = () => go('tg_save', { on: val('tgon'), token: val('tgt'), chat: val('tgc') });
const tgTest = () => go('tg_test', { token: val('tgt'), chat: val('tgc') }, { reload: false });

const GUIDE = [
['1. Bắt đầu nhanh', `<ol>
<li>Mở trình duyệt, truy cập địa chỉ quản trị mặc định <b>http://192.168.5.1</b> (Wi-Fi mặc định: <b>KhanhRouter_2G</b> / <b>KhanhRouter_5G</b>, mật khẩu <b>12345678</b>).</li>
<li><b>Lần đầu sử dụng:</b> nhập Tên đăng nhập, Số điện thoại/Zalo và Mật khẩu (tối thiểu 6 ký tự) rồi bấm "Gửi đăng ký". Sau khi Admin kích hoạt bản quyền, khung đăng nhập sẽ tự mở.</li>
<li><b>Router chưa cắm dây mạng?</b> Tại màn hình đăng ký, bấm <b>Kết nối Wi-Fi để có mạng</b> → chọn mạng Wi-Fi có sẵn → nhập mật khẩu để kết nối tạm.</li>
<li>Vào <b>Proxy &amp; VPN</b> để thêm máy chủ (VMess / VLESS / HTTP / Socks5 hoặc dán link hàng loạt).</li>
<li>Gán Proxy cho từng máy tại trang <b>Thiết bị</b>, cho cả mạng Wi-Fi riêng tại trang <b>Wi-Fi</b>, hoặc bật cho toàn bộ mạng tại <b>Định tuyến</b>.</li>
<li>Vào <b>Hệ thống</b> → bấm Đồng bộ giờ theo thiết bị để đảm bảo kết nối mã hóa ổn định.</li></ol>`],
['2. Bản quyền & tài khoản', `<ul>
<li>Hệ thống tự động xác minh bản quyền định kỳ với máy chủ. Khi mất mạng chính, router tự động tìm Proxy/VPN đang hoạt động trong kho để duy trì xác minh.</li>
<li><b>Mã thiết bị</b> (KR-...) hiển thị ở mục Tổng quan dùng để cung cấp cho Admin khi gia hạn hoặc hỗ trợ kỹ thuật.</li>
<li><b>Quên mật khẩu:</b> tại màn hình đăng nhập bấm "Quên mật khẩu?" → nhập số điện thoại đã đăng ký → Gửi yêu cầu → nhập mã xác nhận do Admin cấp và mật khẩu mới.</li></ul>`],
['3. Tổng quan & giám sát', `<ul>
<li>Hiển thị trực quan địa chỉ WAN IP, độ trễ Internet, thời gian hoạt động, nhiệt độ bo mạch và số thiết bị đang kết nối.</li>
<li>Nếu thiết bị có gắn Card 4G, thanh trạng thái và trang Tổng quan tự động hiển thị vạch sóng, nhà mạng và thông báo tin nhắn SMS mới.</li>
<li>Biểu đồ CPU, RAM và lưu lượng mạng tự cập nhật nhẹ nhàng theo thời gian thực.</li></ul>`],
['4. Quản lý thiết bị & định tuyến riêng', `<ul>
<li><b>Mạng gốc:</b> thiết bị đi thẳng ra Internet, không qua Proxy/VPN.</li>
<li><b>Qua proxy:</b> gán riêng một Proxy/VPN cho thiết bị đó. Mỗi máy dùng đường hầm độc lập — đổi proxy máy này không ảnh hưởng máy khác và có cơ chế khóa chống lộ IP thật nếu proxy gặp lỗi.</li>
<li><b>Chặn WebRTC:</b> ngăn trình duyệt lộ IP thật qua giao thức STUN/UDP.</li>
<li><b>Cô lập thiết bị:</b> ngăn thiết bị truy cập chéo tới các máy khác trong mạng nội bộ.</li>
<li><b>Hẹn giờ &amp; Hạn mức:</b> đặt khung giờ chặn Internet (hỗ trợ qua đêm) hoặc giới hạn dung lượng theo ngày cho từng thiết bị.</li>
<li><b>Tự xoay proxy:</b> thiết lập tự động đổi proxy định kỳ theo phút hoặc tự chuyển khi proxy chết.</li></ul>`],
['5. Wi-Fi ảo & thu sóng Wi-Fi', `<ul>
<li><b>Wi-Fi ảo:</b> tạo thêm mạng Wi-Fi riêng với dải IP độc lập và gán sẵn Proxy/VPN cho toàn bộ máy kết nối vào Wi-Fi đó.</li>
<li>Hỗ trợ chọn băng tần 2.4 GHz / 5 GHz, WPA2/WPA3, ẩn SSID, Client isolation, giới hạn số thiết bị, lọc MAC và lịch bật/tắt tự động.</li>
<li><b>Kênh &amp; độ phủ sóng:</b> tùy chỉnh kênh phát, độ rộng kênh, công suất phát và quét gợi ý kênh ít nhiễu nhất.</li>
<li><b>Thu sóng Wi-Fi làm WAN ảo (Repeater):</b> quét và kết nối vào một mạng Wi-Fi sẵn có để cấp Internet cho router.</li></ul>`],
['6. Kho Proxy & VPN', `<ul>
<li>Hỗ trợ thêm nhanh bằng form VMess/VLESS (TCP, WS, gRPC, H2, TLS, Reality), dán link trực tiếp, thêm HTTP/Socks5 hàng loạt hoặc cập nhật tự động qua Link Subscription.</li>
<li><b>Đo độ trễ chính xác:</b> bấm Test để kiểm tra trạng thái Live/Die, độ trễ thực tế tới máy chủ gần nhất, quốc gia, IP thoát và kiểm tra rò rỉ DNS ("KHỚP IP").</li>
<li><b>Tự dò đường dự phòng:</b> khi mạng chính mất hoặc bị chặn, nút TCP ping và Test + DNS sẽ tự tìm Proxy/VPN đang sống trong kho để kiểm tra xuyên qua đó.</li>
<li><b>Dự phòng:</b> gắn nhãn "+ Dự phòng" cho các máy chủ tốt để hệ thống tự chuyển đổi khi proxy chính gặp sự cố.</li></ul>`],
['7. Proxy Server & Quay đa luồng PPPoE', `<ul>
<li>Mục <b>Proxy Server</b> biến router thành máy chủ Proxy/VPN độc lập (hỗ trợ đồng thời <b>SOCKS5</b>, <b>HTTP Proxy</b>, <b>VLESS</b> và <b>VMess</b>).</li>
<li><b>Quay đa luồng PPPoE:</b> hỗ trợ quay 1 luồng WAN chính hoặc quay song song nhiều luồng PPPoE (1–16 luồng) dùng chung 1 tài khoản hoặc tài khoản riêng từng luồng, mỗi luồng nhận một IP công khai riêng biệt.</li>
<li><b>Tự sinh Link Cục bộ &amp; Link Công khai:</b> tự động tạo link LAN (192.168.5.1) và link Công khai (tự gắn IP Public của từng luồng PPPoE hoặc tên miền DDNS), hỗ trợ sao chép nhanh dạng URI hoặc <b>IP:Port:User:Pass</b> và nút <b>Đổi IP</b> từng luồng.</li>
<li>Tự động mở đúng cổng trên tường lửa khi bật <b>Truy cập công khai từ Internet</b> và tự cập nhật lại cấu hình mỗi khi nhà mạng đổi IP PPPoE.</li></ul>`],
['8. Định tuyến, DNS & chống rò rỉ', `<ul>
<li><b>DNS theo IP thoát:</b> gửi thẳng tên miền qua máy chủ Proxy/VPN phân giải giúp DNS luôn khớp quốc gia với IP thoát.</li>
<li><b>Chống rò rỉ IPv6 &amp; QUIC:</b> tự động khóa IPv6 và chặn QUIC (UDP 443) cho thiết bị đi qua proxy để đảm bảo không rò rỉ địa chỉ gốc.</li>
<li><b>Đi thẳng (Camera / ứng dụng đặc biệt):</b> hỗ trợ danh sách tên miền, IP, cổng đi thẳng và bộ Preset Camera có sẵn (Dahua, Imou, EZVIZ, Hikvision, Tuya, XMEye).</li></ul>`],
['9. Card 4G / 5G & SMS', `<ul>
<li>Tự động nhận diện Card 4G/5G cắm cổng USB hoặc M.2 (Quectel, Sierra, Fibocom, Dell DW5821e, Huawei HiLink, SIMCom, ZTE...).</li>
<li>Hiển thị trực quan vạch sóng, RSRP/SINR, băng tần, IMEI, IMSI, ICCID, nhà mạng và lưu lượng tiêu thụ.</li>
<li>Hỗ trợ đọc/gửi/xóa tin nhắn SMS tiếng Việt, gửi mã USSD kiểm tra tài khoản, đổi IP 4G nhanh và tự động chuyển đổi dự phòng khi mất WAN cáp.</li></ul>`],
['10. Hệ thống, sao lưu & cập nhật', `<ul>
<li><b>Đồng bộ giờ:</b> nên đồng bộ theo thiết bị ngay sau khi khởi động nếu không có mạng NTP.</li>
<li><b>Sao lưu &amp; Khôi phục:</b> xuất toàn bộ cấu hình Proxy, thiết bị và cài đặt ra file .json để dự phòng.</li>
<li><b>Cập nhật phần mềm:</b> kiểm tra và cập nhật trực tuyến với cơ chế sao lưu tự động và khôi phục bản cũ an toàn nếu cần.</li>
<li><b>Đo tốc độ &amp; Telegram:</b> đo tốc độ thực tế qua WAN hoặc từng Proxy và nhận cảnh báo tự động qua bot Telegram.</li>
<li>Cần hỗ trợ kỹ thuật: liên hệ <b>Văn Khánh</b> qua Zalo hoặc Facebook tại màn hình đăng nhập.</li></ul>`]
];

function vGuide() {
  return `<div class="card"><h2>Hướng dẫn sử dụng <span class="row n" style="gap:6px"><button class="btn s g n" onclick="document.querySelectorAll('details.gd').forEach(d=>d.open=true)">Mở tất cả</button><button class="btn s g n" onclick="document.querySelectorAll('details.gd').forEach(d=>d.open=false)">Đóng tất cả</button></span></h2>
    <p class="hint" style="margin:0 0 14px">Hướng dẫn tích hợp sẵn trong Khanh Router OS, xem được ngay cả khi không có Internet.</p>
    ${GUIDE.map((g, i) => `<details class="gd" ${i == 0 ? 'open' : ''}><summary>${g[0]}</summary><div class="bd">${g[1]}</div></details>`).join('')}</div>`;
}

function vSys() {
  return `<div class="grid g2">
    <div class="card">
      <h2>Đồng bộ giờ hệ thống</h2>
      <p class="hint" style="margin-top:0">Kết nối bảo mật TLS/VPN cần đồng hồ chuẩn. Chọn múi giờ và đồng bộ theo thiết bị đang mở web.</p>
      <div class="grid g2" style="margin-bottom:12px">
        <div>
          <label>Múi giờ</label>
          <select id="tz_sel">
            <option value="UTC-7">Asia/Ho_Chi_Minh (GMT+7)</option>
            <option value="UTC-0">UTC (GMT+0)</option>
          </select>
        </div>
        <div style="display:flex;align-items:flex-end">
          <button class="btn g n" style="width:100%" onclick="go('time_web',{ts: Math.floor(Date.now()/1000), tz: val('tz_sel')})">Đồng bộ theo thiết bị này</button>
        </div>
      </div>
      <details class="gd"><summary>Nhập ngày giờ thủ công</summary><div class="bd">
        <div class="grid g2">
          <div><label>Ngày</label><input type="date" id="manual_date"></div>
          <div><label>Giờ</label><input type="time" step="1" id="manual_time_input"></div>
        </div>
        <div class="row" style="margin-top:12px">
          <button class="btn n" onclick="const d=$('#manual_date').value, t=$('#manual_time_input').value; if(d&&t) go('time_web', {manual_time: d+' '+t, tz: val('tz_sel')}); else toast('Vui lòng nhập đủ ngày và giờ', true)">Lưu giờ thủ công</button>
        </div>
      </div></details>
    </div>

    <div class="card">
      <h2>Đổi mật khẩu đăng nhập</h2>
      <p class="hint" style="margin-top:0">Mật khẩu quản trị nên có tối thiểu 6 ký tự và khác mật khẩu Wi-Fi.</p>
      <div class="row" style="margin-top:10px">
        <input type="password" id="po" placeholder="Mật khẩu hiện tại">
        <input type="password" id="pn2" placeholder="Mật khẩu mới (≥ 6 ký tự)">
        <button class="btn n" onclick="go('password',{old:val('po'),new:val('pn2')})">Đổi mật khẩu</button>
      </div>
    </div>

    <div class="card">
      <h2>Sao lưu &amp; khôi phục</h2>
      <div class="row">
        <a class="btn g n" href="/api/backup/proxy">${ico('dl', 14)} Dữ liệu proxy</a>
        <a class="btn g n" href="/api/backup/system">${ico('dl', 14)} Cấu hình hệ thống</a>
      </div>
      <div class="row" style="margin-top:12px">
        <input type="file" id="rf" accept=".json">
        <button class="btn n a" onclick="restore()">Khôi phục proxy</button>
      </div>
    </div>

    <div class="card">
      <h2>Tự khởi động &amp; lịch hẹn</h2>
      <div class="row">
        <span class="pill n ${S.svc ? 'up' : 'dn'}">Tự khởi động: ${S.svc ? 'BẬT' : 'TẮT'}</span>
        <button class="btn g n" onclick="go('service',{on:${!S.svc}})">${S.svc ? 'Tắt' : 'Bật'}</button>
      </div>
      <div class="row" style="margin-top:12px">
        <input id="chr" type="number" inputmode="numeric" min="0" max="23" placeholder="Giờ khởi động lại mỗi ngày (0-23, trống = tắt)" value="${esc(S.cron || '')}">
        <button class="btn n" onclick="go('cron',{hour:val('chr')})">Lưu lịch</button>
      </div>
    </div>

    <div class="card" id="upd-box">${updHTML()}</div>
    <div class="card" id="diag-box">${diagHTML()}</div>

    <div class="card">
      <h2>Đo tốc độ Internet</h2>
      <p class="hint" style="margin-top:0">Đo băng thông trực tiếp qua WAN hoặc đo tốc độ thực tế qua một Proxy/VPN bất kỳ.</p>
      <div class="row" style="margin-top:10px">
        <select id="stp"><option value="">Trực tiếp (WAN của router)</option>${S.data.proxies.map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join('')}</select>
        <button class="btn n" onclick="speedTest()">Đo tốc độ</button>
      </div>
      <pre id="st-out" hidden></pre>
    </div>

    <div class="card">
      <h2>Thông báo Telegram</h2>
      <p class="hint" style="margin-top:0">Nhận thông báo khi có thiết bị mới, proxy tự xoay hoặc chuyển đường mạng dự phòng.</p>
      <label class="chk" style="margin-top:10px"><input type="checkbox" id="tgon" ${S.data.settings.tg_on ? 'checked' : ''}>Bật thông báo Telegram</label>
      <div class="grid g2">
        <div><label>Bot Token</label><input id="tgt" type="password" value="${esc(S.data.settings.tg_token || '')}" placeholder="123456789:AA..."></div>
        <div><label>Chat ID</label><input id="tgc" value="${esc(S.data.settings.tg_chat || '')}" placeholder="123456789"></div>
      </div>
      <div class="row" style="margin-top:12px"><button class="btn n" onclick="tgSave()">Lưu</button><button class="btn g n" onclick="tgTest()">Gửi tin thử</button></div>
    </div>

    <div class="card">
      <h2>Điều khiển thiết bị</h2>
      <div class="row">
        <button class="btn g n" onclick="go('restart_proxy',{},{ask:'Khởi động lại bộ định tuyến Proxy?'})">Khởi động lại Proxy</button>
        <button class="btn g n" onclick="go('restart_net',{},{ask:'Khởi động lại mạng?'})">Khởi động lại mạng</button>
        <button class="btn a n" onclick="go('reboot',{},{ask:'Khởi động lại router?'})">Khởi động lại Router</button>
      </div>
    </div>

    <div class="card">
      <h2>Khôi phục cài đặt gốc</h2>
      <p class="hint" style="margin-top:0">Xóa dữ liệu tài khoản, proxy, quy tắc và đưa Khanh Router OS về trạng thái ban đầu (cần xác nhận mật khẩu).</p>
      <div class="row" style="margin-top:10px"><button class="btn r n" onclick="sysReset('fresh')">Reset Khanh Router</button></div>
    </div>
  </div>`;
}

const UPDS = { d: null, poll: false };
function updHTML() {
  const u = UPDS.d;
  if (!u) return '<h2>Cập nhật phần mềm</h2><span class="mute">Đang tải…</span>';
  const x = u.upd, c = u.cfg, bk = u.backups || [];
  const st = x.restarting ? '<span class="tag a">Đang khởi động lại…</span>'
    : x.busy ? `<span class="tag a">${esc(x.msg || 'Đang xử lý…')}</span>`
    : x.available ? `<span class="tag g">Có bản mới ${esc(x.latest)}</span>`
    : x.checked ? '<span class="tag g">Đã là bản mới nhất</span>' : '<span class="tag">Chưa kiểm tra</span>';
  const dis = x.busy || x.restarting ? 'disabled' : '';
  return `<h2>Cập nhật phần mềm ${st}</h2>
    <div class="tbl"><table class="mono"><tr><td class="mute">Phiên bản hiện tại</td><td><b>${esc(u.ver)}</b></td></tr>
      <tr><td class="mute">Phiên bản mới nhất</td><td>${esc(x.latest || '—')}</td></tr>
      <tr><td class="mute">Kiểm tra lần cuối</td><td>${x.checked ? ts2str(x.checked) : 'Chưa'}</td></tr>
      <tr><td class="mute">Đường kết nối</td><td>${esc(x.via || '—')}</td></tr></table></div>
    ${x.err ? `<div class="note" style="margin-top:12px">${esc(x.err)}</div>` : ''}
    ${x.available && x.notes ? `<div class="note info" style="margin-top:10px"><b>Thay đổi ở bản ${esc(x.latest)}:</b><br>${esc(x.notes)}</div>` : ''}
    <div class="row" style="margin-top:12px">
      <button class="btn n" ${dis} onclick="updCheck()">Kiểm tra cập nhật</button>
      ${x.available ? `<button class="btn a n" ${dis} onclick="updInstall(false)">Cập nhật lên ${esc(x.latest)}</button>` : ''}
      <button class="btn g n" ${dis} onclick="updInstall(true)">Cài lại bản mới nhất</button>
      ${bk.length ? `<button class="btn r n" ${dis} onclick="updRollback()">Khôi phục bản cũ (${esc(bk[0].name.split('_')[0])})</button>` : ''}
    </div>
    <div class="sep"></div>
    <label class="chk"><input type="checkbox" id="uc" ${c.check ? 'checked' : ''}>Tự kiểm tra cập nhật mỗi 24 giờ</label>
    <label class="chk"><input type="checkbox" id="ua" ${c.auto ? 'checked' : ''}>Tự động cài khi có bản mới</label>
    <div class="row"><button class="btn s n" onclick="updSave()">Lưu cài đặt</button></div>
    <p class="hint">Tự động đi qua Proxy/VPN dự phòng khi mạng chính không truy cập được máy chủ cập nhật. Luôn tự sao lưu bản cũ trước khi nâng cấp.</p>`;
}
function updRedraw() {
  const e = $('#upd-box');
  if (e && page == 'sys' && !e.contains(document.activeElement)) e.innerHTML = updHTML();
}
async function updLoad() {
  const r = await call('/api/do', { a: 'upd_status' }).catch(() => null);
  if (r && r.ok) { UPDS.d = r; updRedraw(); if ((r.upd.busy || r.upd.restarting) && !UPDS.poll) updPoll(); }
}
async function updPoll() {
  if (UPDS.poll) return;
  UPDS.poll = true;
  let down = false, saw = false;
  const t0 = Date.now();
  while (Date.now() - t0 < 180000) {
    await new Promise(x => setTimeout(x, 1500));
    let r = null;
    try { r = await call('/api/do', { a: 'upd_status' }); } catch (e) { down = true; continue; }
    if (!r || !r.ok) { down = true; continue; }
    UPDS.d = r; updRedraw();
    if (r.upd.restarting) { saw = true; continue; }
    if (saw || down) { UPDS.poll = false; toast('Đã áp dụng phiên bản ' + r.ver); setTimeout(() => location.reload(), 800); return; }
    if (!r.upd.busy) break;
  }
  UPDS.poll = false;
  const x = UPDS.d && UPDS.d.upd;
  if (x && x.restarting) toast('Chưa thấy router khởi động lại xong, hãy thử khởi động lại thiết bị', true);
  else if (x && x.err) toast(x.err, true);
  else if (x && x.available) toast('Có bản mới ' + x.latest);
  else toast('Bạn đang dùng bản mới nhất');
  try { await load(); } catch (e) {}
}
async function updCheck() {
  const r = await go('upd_check', {}, { reload: false });
  if (r && r.ok) { if (UPDS.d) { UPDS.d.upd.busy = true; UPDS.d.upd.msg = 'Đang kiểm tra…'; updRedraw(); } updPoll(); }
}
async function updInstall(force) {
  if (!confirm(force ? 'Tải và cài lại bản mới nhất từ máy chủ? Giao diện quản trị sẽ khởi động lại vài giây.' : 'Cập nhật phần mềm? Giao diện sẽ khởi động lại vài giây (không ngắt mạng thiết bị).')) return;
  const r = await go('upd_install', { force }, { reload: false });
  if (r && r.ok) { if (UPDS.d) { UPDS.d.upd.busy = true; UPDS.d.upd.msg = 'Đang tải…'; updRedraw(); } updPoll(); }
}
async function updRollback() {
  if (!confirm('Khôi phục phần mềm về bản sao lưu gần nhất? Giao diện sẽ khởi động lại.')) return;
  const r = await go('upd_rollback', {}, { reload: false });
  if (r && r.ok) { if (UPDS.d) { UPDS.d.upd.restarting = true; updRedraw(); } updPoll(); }
}
async function updSave() {
  const r = await go('upd_save', { check: val('uc'), auto: val('ua') }, { reload: false });
  if (r && r.ok) updLoad();
}

const SU = { shown: false, items: [], pm: '', net: true, sel: {}, running: false, log: '', fails: [], scanning: false, finished: false };
const GRP = { core: 'Bắt buộc', opt: 'Khuyên dùng', usb: 'Tùy chọn' };
async function setupOpen() { $('#setup').style.display = 'block'; SU.finished = false; setupDraw(); await setupScan(); }
async function setupScan() {
  SU.scanning = true; setupDraw();
  try {
    const r = await call('/api/do', { a: 'setup_scan' });
    if (r.ok) {
      SU.items = r.items; SU.pm = r.pm; SU.net = r.net;
      SU.items.forEach(i => { if (i.ok) delete SU.sel[i.id]; else if (SU.sel[i.id] === undefined) SU.sel[i.id] = i.grp != 'usb'; });
    }
  } catch (e) {}
  SU.scanning = false; setupDraw();
}
function setupDraw() {
  const el = $('#setup-box'); if (!el) return;
  const it = SU.items, miss = it.filter(i => !i.ok), core = miss.filter(i => i.grp == 'core'), tot = it.length, okn = tot - miss.length;
  const pick = miss.filter(i => SU.sel[i.id]).length;
  const rows = it.map(i => `<tr>
    <td style="width:30px">${i.ok ? '' : `<label class="chk" style="margin:0"><input type="checkbox" ${SU.sel[i.id] ? 'checked' : ''} ${SU.running ? 'disabled' : ''} onchange="SU.sel['${i.id}']=this.checked;setupDraw()"></label>`}</td>
    <td><b>${esc(i.name)}</b> <span class="tag ${i.grp == 'core' ? 'r' : i.grp == 'opt' ? 'a' : ''}">${GRP[i.grp]}</span><div class="mute" style="font-size:12px">${esc(i.why)}</div></td>
    <td>${i.ok ? '<span class="tag g">Sẵn sàng</span>' : '<span class="tag r">Chưa cài</span>'}</td></tr>`).join('');
  el.innerHTML = `<div class="card"><h1>KHỞI TẠO HỆ THỐNG</h1>
    <p class="mute" style="margin:0 0 6px">Kiểm tra các thành phần cần thiết để Khanh Router OS hoạt động đầy đủ.</p>
    <div class="row" style="margin:10px 0"><span class="pill n ${SU.net ? 'up' : 'dn'}">${SU.net ? 'Có Internet' : 'Chưa có Internet'}</span><span class="pill n ${core.length ? 'dn' : 'up'}">${core.length ? 'Thiếu ' + core.length + ' thành phần bắt buộc' : 'Đủ thành phần bắt buộc'}</span></div>
    <div class="prog"><i style="width:${tot ? Math.round(okn / tot * 100) : 0}%"></i></div>
    ${SU.scanning && !it.length ? '<p class="mute">Đang kiểm tra…</p>' : `<div class="tbl"><table><tr><th></th><th>Thành phần</th><th>Trạng thái</th></tr>${rows}</table></div>`}
    <div class="row" style="margin-top:14px">
      <button class="btn n" ${SU.running || !pick ? 'disabled' : ''} onclick="setupInstall()">${SU.running ? 'Đang cài…' : 'Cài ' + pick + ' mục đã chọn'}</button>
      <button class="btn g n" ${SU.running || SU.scanning ? 'disabled' : ''} onclick="setupScan()">Kiểm tra lại</button>
      <button class="btn g n" ${SU.running ? 'disabled' : ''} onclick="setupFinish(${core.length ? 'true' : 'false'})">${core.length ? 'Bỏ qua' : 'Hoàn tất'}</button>
    </div>
    ${SU.fails.length ? `<div class="note err" style="margin-top:12px">Không thể cài một số thành phần: <span class="mono">${esc(SU.fails.join(', '))}</span>. Hãy kiểm tra kết nối Internet.</div>` : ''}
  </div>`;
}
async function setupInstall() {
  const ids = SU.items.filter(i => !i.ok && SU.sel[i.id]).map(i => i.id);
  if (!ids.length) return;
  const r = await call('/api/do', { a: 'setup_install', ids }).catch(() => null);
  if (!r || !r.ok) { toast((r && r.error) || 'Lỗi', true); return; }
  SU.running = true; SU.fails = []; setupDraw();
  while (SU.running) {
    await new Promise(x => setTimeout(x, 2500));
    const l = await call('/api/do', { a: 'setup_log' }).catch(() => null);
    if (!l) continue;
    SU.fails = l.fails || [];
    if (l.done) SU.running = false;
    setupDraw();
  }
  toast('Cài đặt hoàn tất, đang kiểm tra lại…'); await setupScan();
}
async function setupFinish(force) {
  if (force && !confirm('Còn thiếu thành phần bắt buộc, một số chức năng có thể chưa hoạt động. Vẫn tiếp tục?')) return;
  const r = await go('setup_finish', {}, { reload: false });
  if (r && r.ok) { $('#setup').style.display = 'none'; S.setup_done = true; }
}

async function boot(def) { nav(); await load(); if (def) toast('Đang dùng mật khẩu mặc định, hãy đổi ở mục Hệ thống', true); }
setInterval(poll, 4000);
setInterval(pollTraffic, 5000);

function sysReset(mode) {
  modal(`<h2>Reset Khanh Router</h2>
    <p class="hint" style="margin-top:0">Xóa tài khoản, kho proxy, quy tắc định tuyến và đưa thiết bị về cấu hình mặc định ban đầu${S && S.snap === false ? ' (chỉ xóa dữ liệu cấu hình Khanh Router)' : ''}. Bạn sẽ cần đăng ký tài khoản lại sau khi khởi động xong.</p>
    <label>Nhập mật khẩu đăng nhập để xác nhận</label>
    <input type="password" id="rs_pw" autocomplete="current-password" onkeydown="if(event.key==='Enter')sysResetGo('fresh')">
    <div class="row" style="margin-top:12px"><button class="btn r n" onclick="sysResetGo('fresh')">Xác nhận reset</button><button class="btn g n" onclick="closeModal()">Hủy</button></div>`);
  setTimeout(() => { const i = $('#rs_pw'); if (i) i.focus(); }, 60);
}
async function sysResetGo(mode) {
  const pw = val('rs_pw');
  if (!pw) return toast('Nhập mật khẩu để xác nhận', true);
  try {
    const r = await call('/api/do', { a: 'sys_reset', mode, password: pw });
    if (!r.ok) return toast(r.error || 'Không reset được', true);
    closeModal();
    document.body.insertAdjacentHTML('beforeend', `<div style="position:fixed;inset:0;z-index:99999;background:#0c0f13;color:#edf2f7;display:grid;place-items:center;text-align:center;padding:24px;font:15px/1.6 sans-serif"><div><h2>Đang khôi phục cài đặt gốc…</h2><p>${esc(r.msg)}</p><p>Vui lòng chờ khoảng 1–2 phút, không tắt nguồn thiết bị.</p></div></div>`);
  } catch (e) {}
}

(function () {
  const block = e => { e.preventDefault(); e.stopPropagation(); return false; };
  document.addEventListener('keydown', e => {
    const k = String(e.key || '').toLowerCase();
    if (e.key === 'F12' || e.keyCode === 123) return block(e);
    if (e.ctrlKey && !e.shiftKey && !e.altKey && k === 'u') return block(e);
    if (e.ctrlKey && e.shiftKey && ['i', 'j', 'c', 'k'].includes(k)) return block(e);
    if (e.metaKey && e.altKey && ['i', 'j', 'u', 'c'].includes(k)) return block(e);
  }, true);
  document.addEventListener('contextmenu', block, true);
})();

nav();
loginScreen();

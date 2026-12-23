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
    <div class="tbl"><table><tr><th>Thiết bị</th><th>Hôm nay</th><th>Tổng ${u.days.length} ngày</th></tr>${rows.map(r => `<tr><td><b>${esc(nameOf(r.mac))}</b><div class="mono mute" style="font-size:11px">${esc(r.mac)}</div></td><td class="mono">${bytes(r.trx + r.ttx)}</td><td class="mono">↓${bytes(r.rx)} ↑${bytes(r.tx)}</td></tr>`).join('') || '<tr><td colspan=3 class="mute">Chưa có dữ liệu (số liệu bắt đầu ghi từ lúc cập nhật).</td></tr>'}</table></div>`;
}
async function loadUsage() {
  if (USG.d && Date.now() - USG.t < 60000) return;
  USG.t = Date.now();
  const r = await call('/api/do', { a: 'usage', days: 7 }).catch(() => null);
  if (r && r.ok) { USG.d = r; const e = $('#usage-box'); if (e && page == 'clients') e.innerHTML = usageHTML(); }
}
async function speedTest() {
  const e = $('#st-out'); e.hidden = false; e.textContent = 'Đang đo (tối đa khoảng 30 giây)…';
  const r = await go('speedtest', { proxy_id: val('stp') }, { reload: false });
  e.textContent = r && r.out ? r.out : ((r && r.error) || 'Không đo được');
}
const tgSave = () => go('tg_save', { on: val('tgon'), token: val('tgt'), chat: val('tgc') });
const tgTest = () => go('tg_test', { token: val('tgt'), chat: val('tgc') }, { reload: false });

const GUIDE = [
['1. Bắt đầu nhanh', `<ol>
<li>Mở trình duyệt, vào địa chỉ IP của router (mặc định <b>http://192.168.1.1</b>; nếu cổng 80 bị LuCI chiếm thì thêm <b>:8080</b> hoặc <b>:8888</b>).</li>
<li><b>Lần đầu:</b> nhập Tên đăng nhập, Số điện thoại/Zalo và Mật khẩu (tối thiểu 6 ký tự) rồi bấm "Gửi đăng ký". Admin duyệt bản quyền xong thì ô đăng nhập tự hiện ra (màn hình tự kiểm tra lại mỗi 30 giây).</li>
<li><b>Router mới chưa có Internet?</b> Ở màn hình đăng ký bấm <b>📶 Kết nối Wi-Fi để có mạng</b> → Quét Wi-Fi → chọn mạng → nhập mật khẩu → Kết nối. Có Internet rồi thì đăng ký bình thường. Mục này chỉ hiện khi router chưa đăng ký; sau khi đăng nhập, kết nối nằm ở <b>Wi-Fi → Thu sóng Wi-Fi làm WAN ảo</b> (có nút Sửa / Tắt / Xóa).</li>
<li>Đăng nhập xong, trình <b>Cài đặt ban đầu</b> tự quét các gói OpenWrt còn thiếu (xray, iptables, conntrack, ipset, TPROXY...). Chọn mục thiếu rồi bấm "Cài". Cần Internet qua WAN cáp. Gói "Bắt buộc" nên cài đủ.</li>
<li>Vào <b>Proxy &amp; VPN</b> thêm server (VMess/VLESS/HTTP/Socks).</li>
<li>Chọn cách dùng: cho từng thiết bị ở <b>Thiết bị</b>, cho cả Wi-Fi ảo ở <b>Wi-Fi</b>, hoặc cho toàn mạng ở <b>Định tuyến</b>.</li>
<li>Vào <b>Hệ thống</b> → đồng bộ giờ (Xray/TLS cần giờ chuẩn), đổi mật khẩu, bật tự khởi động.</li></ol>`],
['2. Bản quyền (kiểm tra, hết hạn, đi qua proxy/VPN)', `<ul>
<li>Bản quyền có thể là <b>vĩnh viễn</b> hoặc có <b>ngày hết hạn</b>. Hết hạn hoặc bị thu hồi thì phiên đang mở bị đăng xuất.</li>
<li>Router phải xác minh online với máy chủ bản quyền ít nhất <b>6 giờ một lần</b>. Hệ thống tự hỏi lại trước khi hết cửa sổ này. Quá 6 giờ không xác minh được thì màn hình đăng nhập bị khóa cho tới khi có mạng.</li>
<li><b>Tự động đi qua proxy/VPN:</b> nếu router không vào được máy chủ bản quyền trực tiếp (ví dụ chỉ ra Internet được qua VPN), hệ thống tự thử lần lượt qua proxy/VPN bạn đã thêm (ưu tiên proxy chính, rồi proxy đang dùng, dự phòng, còn lại). Đường thành công gần nhất được ghi nhớ và hiện ở <b>Tổng quan → Kiểm tra bản quyền qua</b>. Server đánh dấu "Die" sẽ bị bỏ qua.</li>
<li>Đăng ký, quên mật khẩu và gia hạn cũng dùng cùng cơ chế đó.</li>
<li><b>Mã thiết bị</b> (KR-...) hiện ở Tổng quan, gửi cho Admin khi cần gắn bản quyền vào máy.</li>
<li><b>Quên mật khẩu:</b> ở màn hình đăng nhập bấm "Quên mật khẩu?" → nhập SĐT đã đăng ký → "Gửi yêu cầu" → liên hệ Admin lấy mã → nhập mã và mật khẩu mới.</li></ul>`],
['3. Tổng quan', `<ul>
<li>Thẻ trên cùng: WAN IP, độ trễ Internet, uptime, nhiệt độ, số thiết bị / số kết nối.</li>
<li>Biểu đồ CPU, RAM và lưu lượng WAN cập nhật mỗi 2 giây.</li>
<li><b>Thiết bị dùng nhiều băng thông</b>: top 5 theo tốc độ hiện tại.</li>
<li><b>Proxy Engine</b>: trạng thái Xray, chế độ định tuyến, DNS, UDP, Mux. Nút "Restart Proxy" nạp lại toàn bộ luật.</li>
<li><b>Sự kiện gần đây</b>: thiết bị mới, xoay proxy, proxy chết, đổi đường ra Internet.</li></ul>`],
['4. Thiết bị (định tuyến từng máy)', `<h4>Mỗi thẻ thiết bị</h4>
<ul><li><b>Mạng gốc</b>: đi thẳng ra Internet, không qua proxy.</li>
<li><b>Qua proxy</b>: chọn 1 proxy/VPN riêng cho thiết bị. Mỗi thiết bị có thể dùng proxy khác nhau, nhờ vậy mỗi máy có IP thoát riêng.</li>
<li><b>Theo toàn mạng</b> (chỉ hiện khi bật chế độ toàn mạng): đi theo proxy chính.</li>
<li><b>Chặn WebRTC</b>: chặn gói STUN để trình duyệt không lộ IP thật. Không bật cho điện thoại xem camera P2P.</li>
<li><b>Cô lập thiết bị</b>: thiết bị chỉ ra Internet và tới router, không truy cập được máy khác trong LAN.</li>
<li><b>Chặn / Bỏ chặn</b>: cắt Internet của thiết bị theo MAC (vẫn vào được trang quản trị này).</li>
<li><b>⏱ Hẹn giờ chặn</b>: chọn ngày và khung giờ, hỗ trợ qua đêm (22:00 → 06:00).</li>
<li><b>📊 Hạn mức</b>: giới hạn dung lượng (tải xuống + tải lên) mỗi ngày cho thiết bị. Dùng hết thì thiết bị bị chặn mạng tới 0h, bỏ hạn mức hoặc tăng hạn mức để mở lại ngay.</li>
<li><b>Gắn IP</b>: giữ IP tĩnh theo MAC. <b>✎</b>: đổi tên hiển thị.</li>
<li><b>Tự xoay proxy riêng</b> (khi chọn Qua proxy): xoay mỗi N phút và/hoặc tự đổi khi proxy của máy đó chết; có nút "Xoay ngay".</li>
<li>Bấm <b>Áp dụng</b> sau khi đổi lựa chọn. Thiết bị vừa chuyển về Mạng gốc mà app còn treo thì tắt/bật Wi-Fi của thiết bị một lần.</li></ul>
<h4>Khác</h4>
<ul><li>Dưới danh sách có bảng <b>dung lượng sử dụng 7 ngày</b> theo từng thiết bị (ghi từ lúc cập nhật).</li>
<li>Mục <b>Thiết bị đã biết (offline)</b>: hiện "Thấy lần cuối", có nút đánh thức (Wake-on-LAN), bỏ chặn, hẹn giờ.</li></ul>`],
['5. Wi-Fi ảo và thu sóng Wi-Fi', `<ul>
<li><b>Wi-Fi ảo</b> là mạng Wi-Fi riêng có dải IP độc lập (192.168.x.0/24). Mỗi Wi-Fi ảo gán được 1 proxy riêng, mọi thiết bị kết nối vào đều đi qua proxy đó.</li>
<li>Tùy chọn: WPA2/WPA3/Mở, băng 2.4 hoặc 5 GHz, ẩn SSID, Client isolation, giới hạn số thiết bị, giả lập MAC theo hãng (Apple, Samsung...), chặn WebRTC.</li>
<li>Thiết bị thuộc Wi-Fi ảo có proxy thì định tuyến bị khóa theo Wi-Fi đó (đổi ở trang Wi-Fi).</li>
<li><b>Wi-Fi gốc mặc định</b>: nếu chỉ dùng Wi-Fi ảo có thể xóa. Cẩn thận: nếu đang kết nối router bằng chính Wi-Fi đó bạn sẽ mất kết nối, hãy dùng dây LAN hoặc tạo Wi-Fi ảo trước.</li>
<li><b>Kênh &amp; độ phủ sóng</b> (thẻ trên cùng trang Wi-Fi, áp dụng cho cả băng tần): chọn kênh cố định hoặc Tự động, độ rộng kênh (HT20/HT40/VHT80...), <b>công suất phát</b> (thấp = phủ nhỏ, ít nhiễu; cao/tối đa = phủ xa), mã quốc gia, Beacon interval. "Gợi ý kênh" quét sóng xung quanh và chọn kênh ít bị chồng lấn nhất. Công suất tối đa thực tế còn phụ thuộc phần cứng và quy định từng nước.</li>
<li><b>Tùy chọn nâng cao từng Wi-Fi ảo</b>: PMF (bảo vệ khung quản lý), DTIM, WMM, <b>lọc MAC</b> (chỉ cho phép hoặc cấm danh sách MAC), <b>lịch bật/tắt phát</b> (vd tắt 23:00 → 06:00, qua đêm được hỗ trợ). Wi-Fi tắt theo lịch sẽ tự bật lại đúng giờ.</li>
<li><b>Thiết bị đang kết nối Wi-Fi</b> (cuối trang): xem tín hiệu, tốc độ liên kết và <b>đá</b> thiết bị khỏi Wi-Fi (tùy chọn cấm kết nối lại 5 phút).</li>
<li><b>Thu sóng Wi-Fi làm WAN ảo (Repeater)</b>: chọn băng tần → "Quét Wi-Fi" → "Nối" → nhập mật khẩu. Muốn đổi mạng khác phải "Xóa kết nối" cái cũ trước.</li></ul>`],
['6. Proxy &amp; VPN', `<ul>
<li><b>+ VMess/VLESS</b>: nhập đủ thông số (UUID, Network tcp/ws/grpc/h2/httpupgrade/xhttp, Bảo mật none/tls/reality, SNI, Fingerprint, Reality key...).</li>
<li><b>Dán link</b>: dán link <span class="mono">vmess://</span> hoặc <span class="mono">vless://</span> (mỗi dòng một link). <b>+ HTTP/Socks</b>: thêm từng proxy. <b>Hàng loạt</b>: dán nhiều dòng IP:Port:User:Pass hoặc socks5://user:pass@ip:port.</li>
<li><b>Link Sub</b>: nhập link subscription; bật "Tự động (24h)" để tự cập nhật. Cập nhật Sub giữ nguyên các liên kết thiết bị đã gán.</li>
<li><b>Test</b>: kiểm tra Live/Die, ping, quốc gia, IP thoát và <b>DNS</b> thực tế ("KHỚP IP" nghĩa là DNS cùng quốc gia với IP proxy). <b>TCP ping tất cả</b> kiểm tra nhanh cổng của mọi server. <b>Dọn server chết</b> xóa các server Die.</li>
<li><b>Link</b>: lấy lại link chia sẻ. <b>+ Dự phòng</b>: đưa server vào danh sách dự phòng/xoay. <b>Sửa</b>, <b>Xóa</b>.</li></ul>`],
['7. Định tuyến (toàn mạng, DNS, UDP, chặn, đi thẳng)', `<ul>
<li><b>Chế độ toàn mạng</b>: mọi thiết bị trong LAN đi qua proxy chính. Thiết bị đặt "Mạng gốc" sẽ bỏ qua. Proxy chết thì kết nối bị chặn chứ không đi thẳng (kill-switch). Khi proxy chính chết 2 lần kiểm tra liên tiếp, hệ thống tự chuyển sang server dự phòng nhanh nhất.</li>
<li><b>DNS "Theo IP thoát"</b>: router không tự hỏi DNS mà gửi tên miền cho server proxy phân giải, nên DNS trên các trang kiểm tra luôn khớp IP thoát. <b>DNS cố định</b>: luôn hỏi 1 DNS (vd 1.1.1.1) qua proxy.</li>
<li><b>UDP</b>: "đi thẳng" (khuyên dùng, camera/game/gọi video chạy tốt), "qua proxy (TPROXY)" (cần gói tproxy), "chặn toàn bộ" (không lộ IP thật tuyệt đối). QUIC (UDP 443) luôn bị từ chối ngay để app chuyển sang TCP.</li>
<li><b>Mux</b>: gộp nhiều kết nối nhỏ, nhanh hơn với Facebook/trang nhiều request. Tắt nếu mạng chập chờn.</li>
<li><b>Chặn tên miền</b> (quảng cáo/theo dõi): mỗi dòng <span class="mono">domain:</span>, <span class="mono">full:</span> hoặc <span class="mono">keyword:</span>.</li>
<li><b>Đi thẳng, không qua proxy</b>: tên miền, IP/CIDR và cổng cho camera hoặc thiết bị đặc biệt. Nút "Preset Camera" thêm sẵn DMSS/Dahua/Imou/EZVIZ/Hik/Tuya/XMEye.</li>
<li>Bấm <b>Lưu &amp; áp dụng</b> để có hiệu lực.</li></ul>`],
['8. Thiết bị mới và tự xoay proxy', `<h4>Khi có thiết bị MỚI kết nối</h4>
<ul><li><b>Cho dùng bình thường</b> / <b>Chặn mạng ngay</b> (chờ bạn duyệt: vào Thiết bị bấm "Bỏ chặn") / <b>Tự gán 1 proxy chưa thiết bị nào dùng</b>.</li>
<li>Hết proxy trống: chọn chặn hoặc cho đi Mạng gốc.</li>
<li><b>Bỏ qua thiết bị có tên chứa...</b>: camera, đầu ghi... luôn giữ Mạng gốc (mặc định cam, ipc, nvr, hik, dahua...).</li>
<li>Thiết bị có sẵn lúc bật tính năng được coi là "đã biết". Có độ trễ tối đa khoảng 5 giây từ lúc thiết bị vào mạng.</li></ul>
<h4>Tự xoay proxy</h4>
<ul><li>Thẻ ở trang Định tuyến lo <b>proxy toàn mạng và Wi-Fi ảo</b>: xoay theo số phút, hoặc tự đổi khi proxy chết (TCP ping hỏng 2 lần liên tiếp). Xoay trong danh sách "Dự phòng" hoặc tất cả server. Có nút "Xoay ngay".</li>
<li><b>Từng thiết bị</b> có cài đặt xoay riêng trong thẻ thiết bị (trang Thiết bị).</li>
<li>Xoay ưu tiên server chưa ai dùng, nên các thiết bị không bị trùng proxy.</li></ul>`],
['9. Xem camera P2P (Dahua, Imou, Hik, EZVIZ, Tuya, XMEye...)', `<ul>
<li>Camera P2P dựa vào UDP và STUN, đổi IP quốc gia giữa chừng hoặc chặn STUN sẽ làm hỏng.</li>
<li><b>Cách chắc chắn nhất:</b> đặt <b>điện thoại/máy tính dùng để xem camera</b> ở <b>Mạng gốc</b> (trang Thiết bị) và <b>không tick Chặn WebRTC</b> cho nó.</li>
<li>Camera và đầu ghi cũng nên ở Mạng gốc. Thêm từ khóa tên camera vào ô "Bỏ qua thiết bị có tên chứa" để không bị chặn/gán proxy khi mới vào mạng.</li>
<li>Ở trang Định tuyến bấm "Preset Camera" rồi "Lưu &amp; áp dụng" để các domain/cổng camera đi thẳng.</li>
<li>Tắt "Chặn WebRTC/STUN cho mọi thiết bị" nếu thiết bị xem camera nằm trong diện đó. Nếu camera bị chặn nhầm: Thiết bị → Bỏ chặn.</li></ul>`],
['10. Chống rò rỉ IP / DNS', `<ul>
<li>DNS của thiết bị qua proxy luôn bị chuyển hướng vào proxy (UDP/TCP 53, DoT 853). DNS-over-QUIC (UDP 853) và QUIC (UDP 443) bị từ chối ngay.</li>
<li>IPv6 bị chặn cho thiết bị qua proxy, kể cả DNS IPv6 hỏi thẳng router.</li>
<li>Tên miền "đi thẳng" luôn dùng DNS thật của nhà mạng (đúng ý muốn, dành cho camera...).</li>
<li>Chế độ UDP "đi thẳng" cho UDP khác ra bằng IP thật; muốn tuyệt đối thì chọn "Chặn toàn bộ UDP" và bật "Chặn WebRTC/STUN cho mọi thiết bị".</li>
<li>Kiểm tra bằng các trang kiểm tra IP/DNS leak ở thiết bị đã gán proxy.</li></ul>`],
['11. Mạng (WAN, LAN, DNS, Port Forward, DHCP)', `<ul>
<li><b>WAN</b>: DHCP, PPPoE hoặc IP tĩnh. Lưu sẽ khởi động lại mạng.</li>
<li><b>LAN gateway</b>: đổi IP router, sau đó truy cập lại bằng IP mới.</li>
<li><b>DNS tùy chỉnh</b>: DNS cho WAN (để trống = dùng của nhà mạng).</li>
<li><b>Port Forwarding</b>: mở cổng từ WAN vào thiết bị trong LAN (TCP, UDP hoặc cả hai).</li>
<li><b>DHCP – IP tĩnh</b>: gắn IP theo MAC, có nút đánh thức WOL.</li></ul>`],
['12. USB 4G', `<ul>
<li>Cắm USB 4G (nên cắm trực tiếp hoặc dùng hub có nguồn) → <b>Quét USB</b> → bấm gợi ý để điền cấu hình → <b>Lưu &amp; kết nối 4G</b>.</li>
<li>Thiếu driver thì bấm <b>Cài driver</b> (cần Internet qua WAN cáp). Modem đang ở chế độ ổ đĩa ảo thì bấm "Chuyển chế độ modem".</li>
<li>Vai trò: <b>WAN dự phòng</b> (cáp ưu tiên) hoặc <b>WAN chính</b>. Có thể bật tự chuyển sang 4G khi WAN cáp mất Internet và tự quay lại khi cáp sống lại.</li>
<li>Dongle HiLink/RNDIS có trang quản trị riêng (thường 192.168.8.1). Nếu IP dongle trùng dải LAN router, hãy đổi IP LAN router sang dải khác.</li>
<li>Bảng cuối trang liệt kê chế độ phù hợp cho các dòng USB 4G phổ biến.</li></ul>`],
['13. Hệ thống, sao lưu, thông báo', `<ul>
<li><b>Đồng bộ giờ</b>: theo SNI (viettel.vn...) hoặc theo giờ của trình duyệt. Sai giờ trên 90 giây có thể làm VMess lỗi.</li>
<li><b>Sao lưu / khôi phục</b>: tải dữ liệu proxy (gồm luật thiết bị, cài đặt, Telegram) hoặc cấu hình hệ thống. File sao lưu chứa token nên cất cẩn thận.</li>
<li><b>Autostart</b>: tự chạy cùng router. <b>Lịch reboot</b>: khởi động lại mỗi ngày vào giờ chọn.</li>
<li><b>Gói phần mềm OpenWrt</b>: mở lại trình quét/cài gói bất cứ lúc nào.</li>
<li><b>Đo tốc độ Internet</b>: đo trực tiếp qua WAN hoặc qua một proxy cụ thể (tải khoảng 25 MB).</li>
<li><b>Thông báo Telegram</b>: nhập Bot Token và Chat ID, bấm "Gửi tin thử". Router sẽ báo thiết bị mới, proxy chết/xoay, đổi đường ra Internet.</li>
<li><b>Công cụ</b>: Ping, Traceroute, NSLookup. <b>Nhật ký</b>: log hệ thống và log Xray.</li>
<li><b>Điều khiển</b>: Restart Proxy, Restart Network, Reboot.</li></ul>`],
['14. Cập nhật phần mềm', `<ul>
<li>Vào <b>Hệ thống → Cập nhật phần mềm</b>. Bấm <b>Kiểm tra cập nhật</b> để so phiên bản đang chạy với bản trên máy chủ. Khi có bản mới, góc trên hiện nhãn "Có bản mới".</li>
<li>Bấm <b>Cập nhật lên ...</b>: router tải gói <span class="mono">phần mềm</span>, kiểm tra hợp lệ, sao lưu bản cũ + dữ liệu proxy, ghi đè rồi tự khởi động lại giao diện (Internet của các thiết bị không bị ngắt). Trang tự tải lại khi xong.</li>
<li>Router không vào được máy chủ trực tiếp thì tự đi qua proxy/VPN còn sống.</li>
<li><b>Khôi phục bản cũ</b>: lùi về bản sao lưu gần nhất (giữ 3 bản). Nếu bản mới lỗi và khởi động lại liên tục, hệ thống tự khôi phục.</li>
<li><b>Tự kiểm tra mỗi 24 giờ</b>: báo qua Telegram / Sự kiện khi có bản mới. <b>Tự cài</b> mặc định tắt.</li></ul>`],
['15. Xử lý sự cố thường gặp', `<ul>
<li><b>Không vào được trang quản trị</b>: thử cổng :8080 hoặc :8888; kiểm tra Autostart đã bật chưa.</li>
<li><b>Đăng nhập báo chưa có bản quyền / quá 6 giờ</b>: kiểm tra Internet của router. Nếu chỉ ra được qua VPN, hãy thêm proxy/VPN còn sống ở trang Proxy &amp; VPN, hệ thống sẽ tự đi qua đó.</li>
<li><b>Thiết bị mất mạng sau khi gán proxy</b>: bấm Test ở proxy xem còn Live không; xem Log Xray; thử đổi sang proxy khác hoặc về Mạng gốc.</li>
<li><b>App treo sau khi chuyển từ proxy về Mạng gốc</b>: tắt/bật Wi-Fi của thiết bị; cài gói conntrack.</li>
<li><b>Không xem được camera P2P</b>: xem mục 9.</li>
<li><b>Thiết bị mới bị chặn nhầm</b>: Thiết bị → Bỏ chặn, hoặc đổi chế độ "thiết bị mới" về cho dùng bình thường.</li>
<li><b>Tốc độ chậm qua proxy</b>: bật Mux, đổi server gần hơn, dùng "Đo tốc độ" để so sánh các server.</li>
<li><b>Xray không chạy</b>: kiểm tra đã cài gói xray-core; xem Log Xray; đồng bộ giờ.</li>
<li>Cần hỗ trợ: liên hệ nhà phát triển <b>Văn Khánh</b> qua Zalo hoặc Facebook ở màn hình đăng nhập.</li></ul>`]
];
function vGuide() {
  return `<div class="card"><h2>Hướng dẫn sử dụng chi tiết <span class="row"><button class="btn s g n" onclick="document.querySelectorAll('details.gd').forEach(d=>d.open=true)">Mở tất cả</button><button class="btn s g n" onclick="document.querySelectorAll('details.gd').forEach(d=>d.open=false)">Đóng tất cả</button></span></h2>
    <p class="hint" style="margin:0 0 14px">Bấm vào từng mục để xem. Hướng dẫn nằm sẵn trong giao diện, không cần Internet.</p>
    ${GUIDE.map((g, i) => `<details class="gd" ${i == 0 ? 'open' : ''}><summary>${g[0]}</summary><div class="bd">${g[1]}</div></details>`).join('')}</div>`;
}
function vSys() {
  return `<div class="grid g2">
    <div class="card">
      <h2>Đồng bộ giờ hệ thống</h2>
      <p class="hint" style="margin-top:0">Xray/TLS cần giờ chuẩn. Đồng bộ theo thiết bị hiện tại hoặc nhập thủ công.</p>
      
      <div class="grid g2" style="margin-bottom:12px">
        <div>
          <label>Múi giờ</label>
          <select id="tz_sel">
            <option value="UTC-7">Asia/Ho_Chi_Minh (GMT+7)</option>
            <option value="UTC-0">UTC (GMT+0)</option>
          </select>
        </div>
        <div style="display: flex; align-items: flex-end;">
          <button class="btn g n" style="width: 100%" onclick="go('time_web',{ts: Math.floor(Date.now()/1000), tz: val('tz_sel')})">Đồng bộ theo thiết bị này (Khuyên dùng)</button>
        </div>
      </div>

      <details class="gd"><summary>Nhập giờ thủ công</summary><div class="bd">
        <div class="grid g2">
          <div><label>Ngày (YYYY-MM-DD)</label><input type="date" id="manual_date"></div>
          <div><label>Giờ (HH:MM:SS)</label><input type="time" step="1" id="manual_time_input"></div>
        </div>
        <div class="row" style="margin-top:12px">
          <button class="btn n" onclick="const d=$('#manual_date').value, t=$('#manual_time_input').value; if(d&&t) go('time_web', {manual_time: d+' '+t, tz: val('tz_sel')}); else alert('Vui lòng nhập đủ ngày và giờ!')">Lưu giờ thủ công</button>
        </div>
      </div></details>
    </div>
    <div class="card"><h2>Đổi mật khẩu đăng nhập</h2><div class="row"><input type="password" id="po" placeholder="Hiện tại"><input type="password" id="pn2" placeholder="Mới (≥ 6 ký tự)"><button class="btn n" onclick="go('password',{old:val('po'),new:val('pn2')})">Đổi</button></div></div>
    <div class="card"><h2>Sao lưu / khôi phục</h2><div class="row"><a class="btn g n" href="/api/backup/proxy">⬇ Dữ liệu proxy</a><a class="btn g n" href="/api/backup/system">⬇ Cấu hình hệ thống</a></div><div class="row" style="margin-top:12px"><input type="file" id="rf" accept=".json"><button class="btn n a" onclick="restore()">Khôi phục proxy</button></div></div>
    <div class="card"><h2>Tự khởi động &amp; lịch</h2><div class="row"><span class="pill n ${S.svc ? 'up' : 'dn'}">Autostart: ${S.svc ? 'BẬT' : 'TẮT'}</span><button class="btn g n" onclick="go('service',{on:${!S.svc}})">${S.svc ? 'Tắt' : 'Bật'} autostart</button></div><div class="row" style="margin-top:12px"><input id="chr" type="number" inputmode="numeric" min="0" max="23" placeholder="Giờ reboot mỗi ngày (0-23, trống = tắt)" value="${esc(S.cron || '')}"><button class="btn n" onclick="go('cron',{hour:val('chr')})">Lưu lịch</button></div></div>
    <div class="card" id="upd-box">${updHTML()}</div>
    <div class="card" id="diag-box">${diagHTML()}</div>
    <div class="card"><h2>Gói phần mềm OpenWrt</h2><p class="hint" style="margin-top:0">Quét và cài các gói cần thiết (xray, iptables, conntrack, ipset, TPROXY, nft bridge...).</p><button class="btn n" onclick="setupOpen()">Mở trình cài đặt gói</button></div>
    <div class="card"><h2>Đo tốc độ Internet</h2><p class="hint" style="margin-top:0">Tải thử khoảng 25 MB từ Cloudflare. Chọn proxy để đo tốc độ đi qua proxy đó.</p><div class="row"><select id="stp"><option value="">Trực tiếp (WAN của router)</option>${S.data.proxies.map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join('')}</select><button class="btn n" onclick="speedTest()">Đo tốc độ</button></div><pre id="st-out" hidden></pre></div>
    <div class="card"><h2>Thông báo Telegram</h2><p class="hint" style="margin-top:0">Gửi tin khi có thiết bị mới, proxy chết / tự xoay, đổi đường ra Internet. Tạo bot bằng @BotFather để lấy Token, lấy Chat ID từ @userinfobot. Nếu không vào được Telegram trực tiếp, router tự đi qua proxy.</p><label class="chk"><input type="checkbox" id="tgon" ${S.data.settings.tg_on ? 'checked' : ''}>Bật thông báo</label><div class="grid g2"><div><label>Bot Token</label><input id="tgt" type="password" value="${esc(S.data.settings.tg_token || '')}" placeholder="123456789:AA..."></div><div><label>Chat ID</label><input id="tgc" value="${esc(S.data.settings.tg_chat || '')}" placeholder="123456789"></div></div><div class="row" style="margin-top:12px"><button class="btn n" onclick="tgSave()">Lưu</button><button class="btn g n" onclick="tgTest()">Gửi tin thử</button></div></div>
    <div class="card"><h2>Điều khiển</h2><div class="row"><button class="btn g n" onclick="go('restart_proxy',{},{ask:'Khởi động lại Proxy Engine?'})">Restart Proxy</button><button class="btn g n" onclick="go('restart_net',{},{ask:'Khởi động lại mạng?'})">Restart Network</button><button class="btn a n" onclick="go('reboot',{},{ask:'Khởi động lại router?'})">Reboot</button></div></div>
    <div class="card"><h2>Reset hệ thống</h2><p class="hint" style="margin-top:0">Cả hai đều cần nhập mật khẩu đăng nhập để xác nhận và sẽ khởi động lại router.</p><div class="row"><button class="btn r n" onclick="sysReset('fresh')">Reset như mới cài Khanh Router</button><button class="btn r n" onclick="sysReset('openwrt')">Reset về OpenWrt mặc định</button></div></div>
  </div>
  <div class="card"><h2>Công cụ chẩn đoán</h2><div class="row"><input id="tt" placeholder="google.com hoặc IP"><button class="btn n" onclick="tool('ping')">Ping</button><button class="btn g n" onclick="tool('trace')">Traceroute</button><button class="btn g n" onclick="tool('dns')">NSLookup</button></div><pre id="to" ${out.tool ? '' : 'hidden'}>${esc(out.tool)}</pre></div>
  <div class="card"><h2>Nhật ký hệ thống <span class="row"><button class="btn s g n" onclick="logs('sys')">Log hệ thống</button><button class="btn s g n" onclick="logs('xray')">Log Xray</button></span></h2><pre id="lo" ${out.log ? '' : 'hidden'}>${esc(out.log)}</pre></div>`;
}



const UPDS = { d: null, poll: false };
function updHTML() {
  const u = UPDS.d;
  if (!u) return '<h2>Cập nhật phần mềm</h2><span class="mute">Đang tải…</span>';
  const x = u.upd, c = u.cfg, bk = u.backups || [];
  const st = x.restarting ? '<span class="tag a">Đang khởi động lại…</span>'
    : x.busy ? `<span class="tag a">${esc(x.msg || 'Đang xử lý…')}</span>`
    : x.available ? `<span class="tag g">Có bản mới ${esc(x.latest)}</span>`
    : x.checked ? '<span class="tag g">Đang dùng bản mới nhất</span>' : '<span class="tag">Chưa kiểm tra</span>';
  const dis = x.busy || x.restarting ? 'disabled' : '';
  return `<h2>Cập nhật phần mềm ${st}</h2>
    <div class="tbl"><table class="mono"><tr><td class="mute">Phiên bản đang chạy</td><td><b>${esc(u.ver)}</b></td></tr>
      <tr><td class="mute">Phiên bản mới nhất</td><td>${esc(x.latest || '—')}</td></tr>
      <tr><td class="mute">Kiểm tra lần cuối</td><td>${x.checked ? ts2str(x.checked) : 'Chưa'}</td></tr>
      <tr><td class="mute">Tải qua</td><td>${esc(x.via || '—')}</td></tr></table></div>
    ${x.err ? `<div class="note" style="margin-top:12px">${esc(x.err)}</div>` : ''}
    ${x.available && x.notes ? `<label style="margin-top:12px">Có gì mới trong ${esc(x.latest)}</label><pre style="margin-top:4px;max-height:160px">${esc(x.notes)}</pre>` : ''}
    <div class="row" style="margin-top:12px">
      <button class="btn n" ${dis} onclick="updCheck()">Kiểm tra cập nhật</button>
      ${x.available ? `<button class="btn a n" ${dis} onclick="updInstall(false)">Cập nhật lên ${esc(x.latest)}</button>` : ''}
      <button class="btn g n" ${dis} onclick="updInstall(true)">Cài lại bản trên máy chủ</button>
      ${bk.length ? `<button class="btn r n" ${dis} onclick="updRollback()">Khôi phục bản cũ (${esc(bk[0].name.split('_')[0])})</button>` : ''}
    </div>
    <div class="sep"></div>
    <label class="chk"><input type="checkbox" id="uc" ${c.check ? 'checked' : ''}>Tự kiểm tra cập nhật mỗi 24 giờ (báo qua Telegram / Sự kiện)</label>
    <label class="chk"><input type="checkbox" id="ua" ${c.auto ? 'checked' : ''}>Tự cài ngay khi có bản mới (không khuyên dùng nếu bạn không tin nguồn cập nhật)</label>
    <div class="row"><button class="btn s n" onclick="updSave()">Lưu cài đặt</button></div>
    <p class="hint">Bản cập nhật được tải từ máy chủ (tự đi qua proxy/VPN nếu router không vào được trực tiếp), kiểm tra cú pháp rồi mới ghi đè. Bản cũ và dữ liệu proxy được sao lưu tự động (giữ 3 bản gần nhất). Nếu bản mới lỗi và khởi động lại liên tục, hệ thống tự khôi phục bản cũ.</p>`;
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
  if (x && x.restarting) toast('Chưa thấy router khởi động lại xong, hãy bấm Reboot ở mục Điều khiển', true);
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
  if (!confirm(force ? 'Tải và cài lại bản đang có trên máy chủ? Router sẽ khởi động lại giao diện quản trị.' : 'Cập nhật phần mềm? Giao diện sẽ khởi động lại trong vài giây (Internet của thiết bị không bị ngắt).')) return;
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
    <td><b>${esc(i.name)}</b> <span class="tag ${i.grp == 'core' ? 'r' : i.grp == 'opt' ? 'a' : ''}">${GRP[i.grp]}</span><div class="mute" style="font-size:12px">${esc(i.why)}</div><div class="mono mute" style="font-size:11px">${esc(i.pkgs.join(' '))}</div></td>
    <td>${i.ok ? '<span class="tag g">Đã có</span>' : '<span class="tag r">Thiếu</span>'}</td></tr>`).join('');
  el.innerHTML = `<div class="card"><h1>CÀI ĐẶT BAN ĐẦU</h1>
    <p class="mute" style="margin:0 0 6px">Kiểm tra các gói OpenWrt mà Khanh Router cần để chạy đầy đủ chức năng. Gói nào thiếu sẽ được cài tự động.</p>
    <div class="row" style="margin:10px 0"><span class="pill n ${SU.net ? 'up' : 'dn'}">${SU.net ? 'Có Internet' : 'Chưa có Internet (cần WAN cáp để tải gói)'}</span><span class="pill n">Trình quản lý gói: ${esc(SU.pm || '…')}</span><span class="pill n ${core.length ? 'dn' : 'up'}">${core.length ? 'Thiếu ' + core.length + ' gói bắt buộc' : 'Đủ gói bắt buộc'}</span></div>
    <div class="prog"><i style="width:${tot ? Math.round(okn / tot * 100) : 0}%"></i></div>
    ${SU.scanning && !it.length ? '<p class="mute">Đang quét…</p>' : `<div class="tbl"><table><tr><th></th><th>Thành phần</th><th>Trạng thái</th></tr>${rows}</table></div>`}
    <div class="row" style="margin-top:14px">
      <button class="btn n" ${SU.running || !pick ? 'disabled' : ''} onclick="setupInstall()">${SU.running ? 'Đang cài…' : 'Cài ' + pick + ' mục đã chọn'}</button>
      <button class="btn g n" ${SU.running || SU.scanning ? 'disabled' : ''} onclick="setupScan()">Quét lại</button>
      <button class="btn g n" ${SU.running ? 'disabled' : ''} onclick="setupFinish(${core.length ? 'true' : 'false'})">${core.length ? 'Bỏ qua' : 'Hoàn tất'}</button>
    </div>
    ${SU.fails.length ? `<div class="note" style="margin-top:12px">Không cài được: <span class="mono">${esc(SU.fails.join(', '))}</span>. Tên gói có thể khác trên bản OpenWrt của bạn, hoặc router chưa có Internet. Chức năng liên quan có thể chưa dùng được.</div>` : ''}
    <pre id="su-log" ${SU.log ? '' : 'hidden'}>${esc(SU.log)}</pre>
  </div>`;
  const lg = $('#su-log'); if (lg) lg.scrollTop = lg.scrollHeight;
}
async function setupInstall() {
  const ids = SU.items.filter(i => !i.ok && SU.sel[i.id]).map(i => i.id);
  if (!ids.length) return;
  const r = await call('/api/do', { a: 'setup_install', ids }).catch(() => null);
  if (!r || !r.ok) { toast((r && r.error) || 'Lỗi', true); return; }
  SU.running = true; SU.log = 'Đang chạy…'; SU.fails = []; setupDraw();
  while (SU.running) {
    await new Promise(x => setTimeout(x, 2500));
    const l = await call('/api/do', { a: 'setup_log' }).catch(() => null);
    if (!l) continue;
    SU.log = l.out.replace(/__DONE__/, '— XONG —'); SU.fails = l.fails || [];
    if (l.done) SU.running = false;
    setupDraw();
  }
  toast('Cài xong, đang quét lại…'); await setupScan();
}
async function setupFinish(force) {
  if (force && !confirm('Còn thiếu gói bắt buộc, một số chức năng sẽ không chạy đúng. Vẫn bỏ qua?')) return;
  const r = await go('setup_finish', {}, { reload: false });
  if (r && r.ok) { $('#setup').style.display = 'none'; S.setup_done = true; }
}


async function boot(def) { nav(); await load(); if (def) toast('Đang dùng mật khẩu mặc định, hãy đổi ở Hệ thống', true); }
setInterval(poll, 2000);
setInterval(pollTraffic, 3000);

function sysReset(mode) {
  const fresh = mode === 'fresh';
  modal(`<h2>${fresh ? 'Reset như mới cài Khanh Router' : 'Reset về OpenWrt mặc định'}</h2>
    <p class="hint" style="margin-top:0">${fresh
      ? 'Xóa tài khoản, proxy, quy tắc, thiết lập và Tailscale của Khanh Router; khôi phục cấu hình mạng/Wi-Fi về lúc mới cài' + (S && S.snap === false ? ' (router này chưa có bản chụp cấu hình gốc nên chỉ xóa dữ liệu Khanh Router)' : '') + '. Các gói đã cài được giữ lại. Bạn sẽ phải đăng ký lại tài khoản.'
      : 'Xóa TOÀN BỘ cấu hình và gói đã cài (gồm cả Khanh Router), đưa router về OpenWrt gốc rồi khởi động lại. Muốn dùng lại phải chạy lại install.sh.'}</p>
    <label>Nhập mật khẩu đăng nhập để xác nhận</label>
    <input type="password" id="rs_pw" autocomplete="current-password" onkeydown="if(event.key==='Enter')sysResetGo('${mode}')">
    <div class="row" style="margin-top:12px"><button class="btn r n" onclick="sysResetGo('${mode}')">Xác nhận reset</button><button class="btn g n" onclick="closeModal()">Hủy</button></div>`);
  setTimeout(() => { const i = $('#rs_pw'); if (i) i.focus(); }, 60);
}
async function sysResetGo(mode) {
  const pw = val('rs_pw');
  if (!pw) return toast('Nhập mật khẩu để xác nhận', true);
  try {
    const r = await call('/api/do', { a: 'sys_reset', mode, password: pw });
    if (!r.ok) return toast(r.error || 'Không reset được', true);
    closeModal();
    document.body.insertAdjacentHTML('beforeend', `<div style="position:fixed;inset:0;z-index:99999;background:#080d0c;color:#e8f1ec;display:grid;place-items:center;text-align:center;padding:24px;font:16px/1.6 sans-serif"><div><h2>Router đang reset…</h2><p>${esc(r.msg)}</p><p>Vui lòng chờ vài phút, không rút điện.</p></div></div>`);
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

"""Unit & integration test suite cho KHANH OS Lite v14.0.0 (Card 4G/USB 4G, VPN, Wi-Fi, LAN, GMT+7)."""

import io
import os
import pathlib
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


class TestKhanhOsLite(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        import core.config as cfg
        import core.store as store
        self.db_path = os.path.join(self.tmp.name, 'proxy_data.json')
        self.auth_path = os.path.join(self.tmp.name, 'auth.json')
        self.lte_path = os.path.join(self.tmp.name, 'lte.json')
        self.sms_sent_path = os.path.join(self.tmp.name, 'sms_sent.json')
        self._patches = [
            patch.object(cfg, 'PROXY_DB', self.db_path),
            patch.object(store, 'PROXY_DB', self.db_path),
            patch.object(cfg, 'AUTH_DB', self.auth_path),
            patch.object(store, 'AUTH_DB', self.auth_path),
            patch.object(cfg, 'LTE_DB', self.lte_path),
            patch.object(cfg, 'SMS_SENT_DB', self.sms_sent_path),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self.tmp.cleanup()

    def test_01_default_admin_auth_and_first_run_guide(self):
        """Tài khoản mặc định admin/admin hoạt động ngay lập tức, đổi mật khẩu & đánh dấu first_run_done."""
        import core.auth as auth
        from core.store import load_auth

        a = load_auth()
        self.assertEqual(a['user'], 'admin')
        self.assertTrue(a['is_default_pw'])
        self.assertFalse(a['first_run_done'])

        ok, _ = auth.verify_login('admin', 'admin', '127.0.0.1')
        self.assertTrue(ok)
        ok_bad, _ = auth.verify_login('admin', 'wrong', '127.0.0.1')
        self.assertFalse(ok_bad)

        r_fr = auth.act_first_run_done({})
        self.assertTrue(r_fr['ok'])
        self.assertTrue(load_auth()['first_run_done'])

        r_pw = auth.act_password({'old': 'admin', 'new': 'Khanh@2026'})
        self.assertTrue(r_pw['ok'])
        self.assertFalse(load_auth()['is_default_pw'])
        self.assertTrue(auth.verify_login('admin', 'Khanh@2026', '127.0.0.1')[0])

    def test_02_gmt7_forced_and_zero_data_nitz_time_sync(self):
        """Luôn ép GMT+7 (ICT-7) & lấy giờ tự động từ sóng trạm 4G NITZ (AT+CCLK?) kể cả khi SIM không có data."""
        import core.time_sync as ts
        import network.lte_modem as lm

        ts.enforce_gmt7()
        self.assertEqual(os.environ.get('TZ'), 'ICT-7')
        formatted = ts.format_gmt7(1766548800)  # 2025-12-24 04:00:00 UTC == 11:00:00 GMT+7
        self.assertIn('11:00:00', formatted)
        self.assertIn('GMT+7', formatted)

        # Kiểm tra parser AT+CCLK? (NITZ từ trạm 4G không tốn 1 byte data!)
        with patch.object(lm, 'find_at_port', return_value='/dev/ttyUSB1'), \
             patch.object(lm, 'at_send', side_effect=lambda p, c, to=1.5: '+CCLK: "26/12/24,11:05:12+28"\r\nOK' if 'CCLK' in c else 'OK'):
            ep, desc = lm.modem_get_network_time()
            self.assertGreater(ep, 1790000000)
            self.assertIn('NITZ', desc)
            # 11:05:12 GMT+7 == 04:05:12 UTC
            self.assertIn('11:05:12 · 24/12/2026 (GMT+7)', ts.format_gmt7(ep))

        # Khi Internet trực tiếp lỗi -> auto_sync_time tự rơi xuống Tầng NITZ 4G thành công!
        ts.TIME_STATE.update(synced=False, last_sync=0.0, source='')
        with patch.object(ts, '_try_sync_via_direct_net', return_value=(False, 0.0, '')), \
             patch.object(lm, 'modem_get_network_time', return_value=(ep, 'NITZ /dev/ttyUSB1')), \
             patch.object(ts, 'run', return_value='ok'), \
             patch.object(ts, 'uci', return_value='ICT-7'):
            ok, _, src = ts.auto_sync_time(force=True)
            self.assertTrue(ok)
            self.assertIn('Sóng trạm 4G', src)

    def test_03_card4g_dw5821e_sms_and_no_umbim_kill(self):
        """Bảo toàn 100% logic Card 4G, Dell DW5821e PIN2 patch, xung đột usb-modeswitch & SMS."""
        import network.lte as lte
        import network.lte_modem as lm

        # 1. DW5821e pin2 patch
        mbim_path = os.path.join(self.tmp.name, 'mbim.sh')
        with open(mbim_path, 'w', encoding='utf-8') as f:
            f.write('#!/bin/sh\n\tumbim $DBG -n -t $tid -d $device pinstate || {\n\t\treturn 1\n\t}\n')
        patched, _ = lte.patch_openwrt_mbim_pin2(mbim_path)
        self.assertTrue(patched)
        self.assertIn('KHANH_DW5821E_PIN2_FIX', open(mbim_path).read())

        # 2. Không gọi umbim khi đang có cổng AT & wwan up
        with patch.object(lm, 'find_at_port', return_value='/dev/ttyUSB1'), \
             patch.object(lm, 'at_send', return_value='OK'), \
             patch.object(lm, 'run') as m_run, \
             patch('shutil.which', return_value='/sbin/umbim'), \
             patch('os.path.exists', return_value=True):
            lm.modem_full_info(proto='mbim', dev='/dev/cdc-wdm0', wwan_up=True)
            m_run.assert_not_called()

        # 3. SMS retry CGSMS=1 + +84 khi gặp +CMS ERROR: 500
        with patch.object(lm, 'find_at_port', return_value='/dev/ttyUSB1'), \
             patch.object(lm, 'at_send', side_effect=lambda p, c, to=1.5: '+CSCA: "+8491020005",145\r\nOK' if 'CSCA' in c else 'OK'), \
             patch('shutil.which', return_value=None), \
             patch.object(lm, '_at_cmgs_once', side_effect=lambda p, num, txt: (True, '7', '+CMGS: 7\r\nOK') if num == '+84912345678' else (False, '', '+CMS ERROR: 500')):
            r = lm.sms_send('0912345678', 'Test 4G')
            self.assertTrue(r['ok'])

    def test_04_vpn_low_ping_isolation_and_mss_clamp(self):
        """Kiểm tra VPN low-ping (tcpNoDelay, tcpFastOpen, GOGC=100, edge RTT, MSS clamp 4G, đuôi .json)."""
        import proxy.firewall as fw
        import proxy.parser as parser
        import proxy.smart_egress as se
        import proxy.xray_mgr as xm
        import network.system_info as si
        from core.store import load_proxy_data, save_proxy_data

        ob = parser.build_outbound({"type": "vless", "ip": "1.1.1.1", "port": "443", "uuid": "11111111-1111-1111-1111-111111111111"}, 'out_1')
        self.assertTrue(ob['streamSettings']['sockopt']['tcpNoDelay'])
        self.assertTrue(ob['streamSettings']['sockopt']['tcpFastOpen'])
        self.assertEqual(ob['streamSettings']['sockopt']['tcpKeepAliveInterval'], 30)

        with patch('builtins.open', return_value=io.StringIO('MemTotal:         512000 kB\n')):
            self.assertEqual(xm._optimal_gogc(), '100')

        with patch.object(se, 'run', return_value='204 0.042'):
            self.assertEqual(se._measure_edge_rtt_ms(['-x', 'http://127.0.0.1:38888']), 42)

        d = load_proxy_data()
        d['proxies'].append({"id": "px1", "name": "VN-VPN", "type": "vless", "ip": "1.1.1.1", "port": "443", "uuid": "11111111-1111-1111-1111-111111111111"})
        d['settings']['global_on'] = True
        d['settings']['global_proxy'] = 'px1'
        save_proxy_data(d)

        cmds = []
        with patch.object(fw, 'run_batch', side_effect=lambda c: cmds.extend(c) or 0), \
             patch.object(fw, 'run_cmd', return_value=''), \
             patch.object(si, 'all_seen_devices', return_value=[]), \
             patch.object(si, 'lan_net', return_value=('192.168.5', '192.168.5.1')), \
             patch.object(si, 'has_tproxy', return_value=False), \
             patch.object(si, 'has_ipset', return_value=False), \
             patch.object(si, 'has_ipt_ext', return_value=True):
            fw.sync_iptables(load_proxy_data(), {'px1': {'web': 10000, 'dns': 10001, 'udp': 20000}}, {'px1'})
        self.assertIn('--clamp-mss-to-pmtu', '\n'.join(cmds))

    def test_05_wifi_lan_wan_and_rom_defaults(self):
        """Kiểm tra lưu Wi-Fi (KHANH), LAN (192.168.5.1), WAN (DHCP/PPPoE) và cấu hình ROM mặc định."""
        import network.system_info as si
        import network.wifi as wf

        uci_calls = []
        with patch.object(si, 'uci', side_effect=lambda *a: uci_calls.append(a) or ''), \
             patch.object(si, 'later'), \
             patch('proxy.engine.reapply_later'):
            r1 = si.act_wan({'proto': 'pppoe', 'user': 'ftth_khanh', 'pass': '123456'})
            self.assertTrue(r1['ok'])
            r2 = si.act_lan({'ip': '192.168.5.1', 'mask': '255.255.255.0', 'dhcp_start': 100, 'dhcp_limit': 150, 'dns': '1.1.1.1'})
            self.assertTrue(r2['ok'])

        with patch.object(wf, 'uci_dump', return_value={'radio0': {'.type': 'wifi-device', 'band': '2g'}}), \
             patch.object(wf, 'uci', return_value=''), \
             patch.object(wf, 'later'):
            r3 = wf.act_wifi_save({'radio': 'radio0', 'ssid': 'KHANH', 'enc': 'psk2', 'key': '12345678', 'channel': 'auto'})
            self.assertTrue(r3['ok'])

        # Kiểm tra cấu hình ROM mặc định
        prep = pathlib.Path(ROOT, 'rom', 'prepare_rootfs.sh').read_text(encoding='utf-8')
        self.assertIn("ipaddr='192.168.5.1'", prep)
        self.assertIn("ssid='Van Khanh'", prep)
        self.assertIn("encryption='none'", prep)
        self.assertIn("timezone='ICT-7'", prep)
        self.assertIn("Asia/Ho_Chi_Minh", prep)
        self.assertIn("KHANH_DW5821E_PIN2_FIX", prep)

    def test_06_flask_app_js_parity_and_whitelabel(self):
        """Kiểm tra Flask app, 100% khớp action JS <-> Backend, và 0 từ khóa thương hiệu cũ."""
        import app as main_app
        from web.actions import ACTIONS

        client = main_app.app.test_client()
        self.assertEqual(client.get('/').status_code, 200)
        self.assertEqual(client.get('/static/css/main.css').status_code, 200)
        self.assertEqual(client.get('/static/js/app.js').status_code, 200)
        self.assertEqual(client.get('/static/js/views_wan_lte.js').status_code, 200)
        self.assertEqual(client.get('/static/js/views_vpn_net.js').status_code, 200)

        # Kiểm tra mọi action gọi từ JS đều tồn tại trong backend ACTIONS
        js_files = sorted(pathlib.Path(ROOT, 'static', 'js').glob('*.js'))
        all_js = '\n'.join(f.read_text(encoding='utf-8') for f in js_files)
        js_actions = set(re.findall(r"\bgo\(\s*'([a-z0-9_]+)'", all_js))
        js_actions |= set(re.findall(r"\{\s*a:\s*'([a-z0-9_]+)'", all_js))
        self.assertEqual(sorted(js_actions - set(ACTIONS.keys())), [])

        # Kiểm tra 100% thương hiệu độc lập (zero openwrt/github/luci/eko.one.pl/opkg)
        forbidden = re.compile(r'openwrt|github|luci|eko\.one\.pl|\bopkg\b', re.I)
        for uf in [pathlib.Path(ROOT, 'templates', 'index.html')] + js_files:
            m = forbidden.search(uf.read_text(encoding='utf-8'))
            if m:
                self.fail(f'Phát hiện từ không hợp lệ {m.group(0)!r} trong {uf.name}')

    def test_07_sub_vpn_whole_system_anti_leak_and_developer_info(self):
        """Kiểm tra v13.0.0: Link Sub VPN, VPN toàn hệ thống (không gán lẻ thiết bị), Chặn DNS Leak & IP Leak, và Thông tin nhà phát triển."""
        import proxy.engine as eng
        import proxy.firewall as fw
        import network.system_info as si
        from core.store import load_proxy_data, save_proxy_data
        from web.actions import ACTIONS

        for a in ('sub_add', 'sub_del', 'sub_update', 'vpn_toggle'):
            self.assertIn(a, ACTIONS)
        self.assertNotIn('vpn_rule', ACTIONS)

        # 1. Thêm Link Sub VPN
        fake_items = [{"name": "Sub-VN-1", "type": "vless", "ip": "1.1.1.1", "port": "443", "uuid": "11111111-1111-1111-1111-111111111111"}]
        with patch.object(eng, 'parse_sub', return_value=(fake_items, 'Trực tiếp')):
            r = eng.act_sub_add({'url': 'https://example.com/sub.txt', 'auto': True})
            self.assertTrue(r['ok'])
            d = load_proxy_data()
            self.assertEqual(len(d['subs']), 1)
            self.assertEqual(len(d['proxies']), 1)

        # 2. Bật VPN toàn hệ thống (act_vpn_toggle) -> tự xóa rules lẻ & bật chống rò rỉ DNS/IP!
        d = load_proxy_data()
        d['rules']['AA:BB:CC:DD:EE:01'] = {'ip': '192.168.5.101', 'use_proxy': True, 'proxy_id': d['proxies'][0]['id']}
        save_proxy_data(d)
        with patch.object(eng, 'apply_all', return_value={'ready_pids': {d['proxies'][0]['id']}, 'failed_pids': set()}):
            rt = eng.act_vpn_toggle({'on': True})
            self.assertTrue(rt['ok'])
        d2 = load_proxy_data()
        self.assertTrue(d2['settings']['global_on'])
        self.assertEqual(d2['rules'], {})

        # 3. Kiểm tra firewall chống DNS Leak (chặn TCP/UDP 53 & 853) + Chống lộ IP (STUN/WebRTC + TCP REJECT)
        cmds = []
        pid = d2['proxies'][0]['id']
        with patch.object(fw, 'run_batch', side_effect=lambda c: cmds.extend(c) or 0), \
             patch.object(fw, 'run_cmd', return_value=''), \
             patch.object(si, 'all_seen_devices', return_value=[]), \
             patch.object(si, 'lan_net', return_value=('192.168.5', '192.168.5.1')), \
             patch.object(si, 'has_tproxy', return_value=False), \
             patch.object(si, 'has_ipset', return_value=False), \
             patch.object(si, 'has_ipt_ext', return_value=True):
            fw.sync_iptables(d2, {pid: {'web': 10000, 'dns': 10001, 'udp': 20000}}, {pid})
        joined = '\n'.join(cmds)
        self.assertIn('-p tcp --dport 53', joined)
        self.assertIn('-p udp --dport 53', joined)
        self.assertIn('-p tcp --dport 853', joined)
        self.assertIn('-p udp --dport 853', joined)
        self.assertIn('3478,3479,5349,5350,19302:19309', joined)

        # 4. Kiểm tra thông tin nhà phát triển Văn Khánh & Donate MB Bank trong UI
        ui_txt = pathlib.Path(ROOT, 'static', 'js', 'views_vpn_net.js').read_text(encoding='utf-8')
        self.assertIn('Văn Khánh', ui_txt)
        self.assertIn('https://www.facebook.com/vankhanhdigital/', ui_txt)
        self.assertIn('0325456250', ui_txt)
        self.assertIn('MB Bank', ui_txt)

    def test_08_direct_check_wan_mode_outbox_hidden_ssh_and_no_passwords_in_ui(self):
        """Kiểm tra v14.0.0: Check VPN trực tiếp (không mượn relay), chọn chế độ Internet, Hộp thư đi SMS, mật khẩu SSH ẩn & không lộ mật khẩu trên UI."""
        import network.lte as lte
        import network.system_info as si
        import proxy.smart_egress as se
        from core.store import load_proxy_data

        # 1. Check VPN trực tiếp - KHÔNG BAO GIỜ mượn proxy/VPN khác làm relay!
        import proxy.parser as parser
        with patch.object(parser, 'proxy_session', return_value=([], lambda: None)), \
             patch.object(se, '_probe_ip_over_curl_args', return_value=({}, 0, '', '')), \
             patch.object(se, 'wan_direct_healthy', return_value=False), \
             patch.object(se, '_ordered_relay_candidates', side_effect=AssertionError('KHÔNG ĐƯỢC mượn VPN khác!')):
            res = se.check_proxy_multi_endpoint({'id': 'p1', 'type': 'vless', 'ip': '1.1.1.1', 'port': '443'})
            self.assertFalse(res['ok'])

        # 2. Chọn phương thức đầu vào Internet (card4g / usb4g / dhcp / pppoe)
        with patch.object(si, 'uci', return_value=''), \
             patch.object(si, 'later'), \
             patch('proxy.engine.reapply_later'):
            for mode in ('card4g', 'usb4g', 'dhcp', 'pppoe'):
                r = si.act_wan_mode({'mode': mode})
                self.assertTrue(r['ok'])
                self.assertEqual(load_proxy_data()['settings']['internet_mode'], mode)

        # 3. Hộp thư đi (Sent SMS) lưu bền vững, trả về kèm Hộp thư đến, và xóa được
        with patch.object(lte, 'SMS_SENT_DB', self.sms_sent_path), \
             patch.object(lte, 'sms_send', return_value={'ok': True, 'msg': 'Đã gửi thành công!'}), \
             patch.object(lte, 'sms_list', return_value={'ok': True, 'messages': [{'index': '1', 'sender': 'Viettel', 'time': '24/12', 'text': 'Hello', 'box': 'inbox'}], 'storage': {}}):
            rs = lte.act_lte_sms_send({'phone': '0325456250', 'text': 'Test hop thu di'})
            self.assertTrue(rs['ok'])
            rl = lte.act_lte_sms_list({})
            self.assertTrue(rl['ok'])
            self.assertEqual(len(rl['messages']), 1)
            self.assertEqual(len(rl['sent']), 1)
            self.assertEqual(rl['sent'][0]['to'], '0325456250')
            self.assertEqual(rl['sent'][0]['text'], 'Test hop thu di')
            sid = rl['sent'][0]['id']
            rd = lte.act_lte_sms_sent_del({'id': sid})
            self.assertTrue(rd['ok'])
            self.assertEqual(len(lte.act_lte_sms_list({})['sent']), 0)

        # 4. Mật khẩu SSH @Khanh2001 & tối ưu kernel low-latency trong prepare_rootfs.sh
        prep = pathlib.Path(ROOT, 'rom', 'prepare_rootfs.sh').read_text(encoding='utf-8')
        self.assertIn('@Khanh2001', prep)
        self.assertIn('99-khanh-lowlatency.conf', prep)
        self.assertIn('rps_cpus', prep)
        # Banner không được chứa mật khẩu
        banner_part = prep.split('"$OUT_DIR/etc/banner"', 1)[1].split('EOF', 1)[0]
        self.assertNotIn('admin', banner_part.lower())
        self.assertNotIn('@Khanh2001', banner_part)

        # 5. KHÔNG hiển thị bất kỳ mật khẩu mặc định nào trên giao diện người dùng (HTML/JS)
        pw_leak = re.compile(r'@Khanh2001|admin\s*/\s*admin|12345678|Mặc định:\s*admin', re.I)
        ui_files = [pathlib.Path(ROOT, 'templates', 'index.html')] + sorted(pathlib.Path(ROOT, 'static', 'js').glob('*.js'))
        for uf in ui_files:
            m = pw_leak.search(uf.read_text(encoding='utf-8'))
            if m:
                self.fail(f'Phát hiện mật khẩu lộ trên UI ({m.group(0)!r}) trong {uf.name}')

    def test_09_vpn_ping_fix_main_api_combobox_and_realtime_topology(self):
        """Kiểm tra v15.0.0: Fix ping VPN/Proxy, API /api/ping_vpn trang chủ, Combobox loại kết nối & Sơ đồ realtime."""
        import socket
        import threading
        import app as main_app
        import network.system_info as si
        import proxy.parser as parser
        import proxy.smart_egress as se
        from core.store import load_proxy_data, save_proxy_data

        # 1. Kiểm tra tcp_ping thật trên cổng loopback IPv4
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(('127.0.0.1', 0))
        srv.listen(2)
        port = srv.getsockname()[1]

        def _accept_once():
            try:
                c, _ = srv.accept()
                c.close()
            except Exception:
                pass

        t = threading.Thread(target=_accept_once, daemon=True)
        t.start()
        try:
            ms = parser.tcp_ping('127.0.0.1', port, to=2.0)
            self.assertGreaterEqual(ms, 1)
        finally:
            srv.close()

        # 2. Kiểm tra check_proxy_multi_endpoint: Cloudflare trace & fallback tunnel_ok khi IP-geo bị rate-limit
        px = {'id': 'px_test', 'name': 'SG-VLESS', 'type': 'vless', 'ip': '127.0.0.1', 'port': '443', 'uuid': '11111111-1111-1111-1111-111111111111'}
        with patch.object(parser, 'resolve_host_ipv4', return_value='1.1.1.1'), \
             patch.object(parser, 'tcp_ping', return_value=24), \
             patch.object(parser, 'icmp_ping', return_value=22), \
             patch.object(parser, 'proxy_session', return_value=(['-x', 'http://127.0.0.1:38888'], lambda: None)), \
             patch.object(se, '_measure_edge_rtt_ms', return_value=39), \
             patch.object(se, 'run', side_effect=['ip=45.32.10.20\nloc=SG\n', '{}']):
            res = se.check_proxy_multi_endpoint(px)
            self.assertTrue(res['ok'])
            self.assertEqual(res['ping'], '39ms')
            self.assertEqual(res['tcp'], 24)
            self.assertEqual(res['icmp'], 22)
            self.assertEqual(res['ip_out'], '45.32.10.20')
            self.assertEqual(res['country'], 'Singapore')

        # Ngay cả khi mọi IP-geo API trả rỗng/429, nếu generate_204 thành công vẫn trả Live!
        with patch.object(parser, 'resolve_host_ipv4', return_value='1.1.1.1'), \
             patch.object(parser, 'tcp_ping', return_value=31), \
             patch.object(parser, 'icmp_ping', return_value=-1), \
             patch.object(parser, 'proxy_session', return_value=(['-x', 'http://127.0.0.1:38888'], lambda: None)), \
             patch.object(se, '_measure_edge_rtt_ms', return_value=45), \
             patch.object(se, 'run', return_value=''):
            res2 = se.check_proxy_multi_endpoint(px)
            self.assertTrue(res2['ok'])
            self.assertEqual(res2['ping'], '45ms')

        # 3. Kiểm tra endpoint /api/ping_vpn trên Flask (có đăng nhập + CSRF)
        d = load_proxy_data()
        d['proxies'].append(px)
        d['settings']['global_proxy'] = 'px_test'
        save_proxy_data(d)

        client = main_app.app.test_client()
        lr = client.post('/api/login', json={'user': 'admin', 'password': 'admin'})
        self.assertEqual(lr.status_code, 200)
        csrf = lr.get_json()['csrf']

        fake_chk = {'ok': True, 'ip_out': '45.32.10.20', 'country': 'Singapore', 'ping': '36ms', 'tcp': 22, 'icmp': 20, 'dns_ip': '1.1.1.1', 'dns_geo': 'Singapore', 'dns_match': True, 'via_relay': '', 'error': ''}
        with patch.object(se, 'check_proxy_multi_endpoint', return_value=fake_chk):
            pr = client.post(
                '/api/ping_vpn',
                json={},
                headers={'X-CSRF-Token': csrf, 'X-Requested-With': 'XMLHttpRequest'},
            )
            self.assertEqual(pr.status_code, 200)
            pj = pr.get_json()
            self.assertTrue(pj['ok'])
            self.assertEqual(pj['ping'], '36ms')
            self.assertEqual(pj['tcp'], 22)
            self.assertEqual(pj['ip_out'], '45.32.10.20')

        # Kiểm tra /api/state và /api/realtime trả đủ trường cho Sơ đồ realtime & OTA (ẩn rom_security khỏi UI)
        sr = client.get('/api/state')
        self.assertEqual(sr.status_code, 200)
        sj = sr.get_json()
        self.assertIn('model', sj['sys'])
        self.assertNotIn('rom_security', sj)
        self.assertIn('ota', sj)
        self.assertIn('vpn_server', sj)

        rr = client.get('/api/realtime')
        self.assertEqual(rr.status_code, 200)
        rj = rr.get_json()
        for k in ('wan_mode', 'wan_dev', 'vpn_server', 'model', 'clients', 'conns', 'ota'):
            self.assertIn(k, rj)

        # 4. Kiểm tra đủ 5 loại kết nối trong act_wan_mode (kể cả usb_tether)
        with patch.object(si, 'uci', return_value=''), \
             patch.object(si, 'later'), \
             patch('proxy.engine.reapply_later'):
            for mode in ('card4g', 'usb4g', 'usb_tether', 'dhcp', 'pppoe'):
                r = si.act_wan_mode({'mode': mode})
                self.assertTrue(r['ok'])
                self.assertEqual(load_proxy_data()['settings']['internet_mode'], mode)

        # 5. Kiểm tra UI có đủ nút Test Ping VPN, Combobox loại kết nối và Sơ đồ realtime
        app_js = pathlib.Path(ROOT, 'static', 'js', 'app.js').read_text(encoding='utf-8')
        for marker in ('testHomeVpnPing', 'home-wan-mode', 'usb_tether', 'topo-stage', 'tp-n-lan', 'tp-n-rtr', 'tp-n-vpn', 'tp-n-wan'):
            self.assertIn(marker, app_js)

    def test_10_rom_encryption_rsa_signature_anti_tamper_and_r3g_workflow(self):
        """Kiểm tra mã hóa ROM (khanh_os.pkg), chữ ký số RSA-2048 chống bung sửa ROM, và workflow Xiaomi R3P + R3G."""
        import shutil
        import subprocess
        from core.integrity import verify_rsa_sha256
        import rom.seal_rom as seal_rom

        # 1. Dựng cây rootfs giả lập đầy đủ để test seal_rootfs -> boot thật -> tamper thật!
        rootfs = os.path.join(self.tmp.name, 'fake_rootfs')
        key_dir = os.path.join(self.tmp.name, 'keys_outside')
        app_dir = os.path.join(rootfs, 'root', 'router_ui')
        os.makedirs(app_dir, exist_ok=True)
        shutil.copy2(os.path.join(ROOT, 'app.py'), os.path.join(app_dir, 'app.py'))
        for sub in ('core', 'proxy', 'network', 'web', 'workers', 'templates', 'static'):
            shutil.copytree(
                os.path.join(ROOT, sub),
                os.path.join(app_dir, sub),
                ignore=shutil.ignore_patterns('__pycache__', '*.pyc'),
            )

        sys_stub_files = {
            'etc/init.d/khanh-router': '#!/bin/sh\necho khanh\n',
            'etc/rc.local': 'exit 0\n',
            'etc/sysctl.d/99-khanh-lowlatency.conf': 'net.ipv4.tcp_low_latency = 1\n',
            'etc/banner': 'KHANH OS R3G\n',
            'etc/TZ': 'ICT-7\n',
            'etc/uci-defaults/99-khanh-router-os': '#!/bin/sh\nexit 0\n',
        }
        for rel, body in sys_stub_files.items():
            fp = os.path.join(rootfs, rel)
            os.makedirs(os.path.dirname(fp), exist_ok=True)
            with open(fp, 'w', encoding='utf-8', newline='\n') as f:
                f.write(body)

        # Đảm bảo _strip_python_source giữ nguyên f-string tương thích Python 3.9 (không sinh PEP 701 lồng nháy đơn)
        stripped_app = seal_rom._strip_python_source(pathlib.Path(ROOT, 'app.py').read_bytes()).decode('utf-8')
        self.assertIn('f"KHANH OS v{VERSION}', stripped_app)
        self.assertNotIn('# Hạ nhẹ độ ưu tiên CPU', stripped_app)

        info = seal_rom.seal_rootfs(rootfs, 'r3g', '15.0.0', key_dir)
        self.assertGreater(info['pkg_size'], 5000)

        # Mã nguồn plaintext phải bị xóa sạch khỏi rootfs ROM!
        for sub in ('core', 'proxy', 'network', 'web', 'workers', 'templates', 'static'):
            self.assertFalse(os.path.exists(os.path.join(app_dir, sub)), f'{sub} chưa bị xóa sau mã hóa')
        for req in ('app.py', 'khanh_os.pkg', 'rom.manifest', 'rom.sig'):
            self.assertTrue(os.path.isfile(os.path.join(app_dir, req)))

        # Chống dịch ngược: app.py & khanh_os.pkg KHÔNG được lộ chuỗi nhạy cảm hay cấu trúc plaintext
        sealed_loader_txt = pathlib.Path(app_dir, 'app.py').read_text(encoding='utf-8')
        for leak in ('rom.manifest', 'rom.sig', 'khanh_os.pkg', 'RSA-2048', '_K_MASK', '_PUB_N_HEX', 'KHANH-SECURITY'):
            self.assertNotIn(leak, sealed_loader_txt, f'app.py lộ chuỗi {leak!r}')
        pkg_raw = pathlib.Path(app_dir, 'khanh_os.pkg').read_bytes()
        for bin_leak in (b'KHOS1', b'create_app', b'"modules"', b'"assets"'):
            self.assertNotIn(bin_leak, pkg_raw, f'khanh_os.pkg lộ dữ liệu {bin_leak!r}')

        # Ẩn hoàn toàn thông tin mã hóa / chữ ký khỏi bản cập nhật (HUONG_DAN_UP_BREEDWEB.md), banner & CHANGELOG
        rel_notes = pathlib.Path(ROOT, 'rom', 'HUONG_DAN_UP_BREEDWEB.md').read_text(encoding='utf-8').lower()
        prep_banner = pathlib.Path(ROOT, 'rom', 'prepare_rootfs.sh').read_text(encoding='utf-8').split('"$OUT_DIR/etc/banner"', 1)[1].split('EOF', 1)[0].lower()
        for hidden_note in ('rsa-2048', 'hmac-sha256', 'chữ ký số', 'chống bung', 'chống dịch ngược', 'mã hóa gói', 'rom-signing-public.pem', 'sealed rsa'):
            self.assertNotIn(hidden_note, rel_notes, f'Không được lộ {hidden_note!r} trong thông tin bản cập nhật!')
            self.assertNotIn(hidden_note, prep_banner, f'Không được lộ {hidden_note!r} trong /etc/banner!')

        # 2. Chạy thử bản ROM đã mã hóa & ký số trong tiến trình Python độc lập
        probe_script = (
            "import sys, os; "
            f"sys.path.insert(0, {app_dir!r}); "
            "import app as sealed_app; "
            "from core.integrity import get_security_status; "
            "st = get_security_status(); "
            "assert st['sealed'] and st['verified'], st; "
            "c = sealed_app.app.test_client(); "
            "assert c.get('/').status_code == 200; "
            "assert c.get('/static/js/app.js').status_code == 200; "
            "assert c.get('/static/css/main.css').status_code == 200; "
            "print('SEALED_BOOT_OK')"
        )
        env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
        ok_run = subprocess.run([sys.executable, '-c', probe_script], cwd=app_dir, capture_output=True, text=True, env=env, timeout=20)
        self.assertEqual(ok_run.returncode, 0, msg=ok_run.stderr)
        self.assertIn('SEALED_BOOT_OK', ok_run.stdout)

        # Kiểm tra chống debug/inspect khi chạy ROM đã đóng gói
        dbg_env = dict(env, PYTHONINSPECT='1')
        dbg_run = subprocess.run([sys.executable, '-c', probe_script], cwd=app_dir, capture_output=True, text=True, env=dbg_env, timeout=20)
        self.assertEqual(dbg_run.returncode, 77, msg=f'Anti-debug không chặn PYTHONINSPECT! rc={dbg_run.returncode}')

        # 3. Giả lập bung ROM chỉnh sửa từng tệp -> BẮT BUỘC từ chối chạy với exit code 77!
        def assert_tamper_refused(rel_path, mutate_fn):
            target = os.path.join(rootfs, rel_path)
            with open(target, 'rb') as f:
                orig = f.read()
            try:
                with open(target, 'wb') as f:
                    f.write(mutate_fn(orig))
                bad_run = subprocess.run([sys.executable, '-c', probe_script], cwd=app_dir, capture_output=True, text=True, env=env, timeout=20)
                self.assertEqual(bad_run.returncode, 77, msg=f'Sửa {rel_path} không bị chặn! rc={bad_run.returncode} out={bad_run.stdout} err={bad_run.stderr}')
            finally:
                with open(target, 'wb') as f:
                    f.write(orig)

        assert_tamper_refused('etc/banner', lambda b: b + b'HACKED\n')
        assert_tamper_refused('root/router_ui/app.py', lambda b: b + b'\n# patched\n')
        assert_tamper_refused('root/router_ui/khanh_os.pkg', lambda b: b[:-1] + bytes([b[-1] ^ 0xFF]))
        assert_tamper_refused('root/router_ui/rom.sig', lambda b: b[:-1] + bytes([b[-1] ^ 0x01]))
        assert_tamper_refused('etc/uci-defaults/99-khanh-router-os', lambda b: b + b'echo pwn\n')

        # 4. Kiểm tra ký số file ROM .bin
        dummy_bin = os.path.join(self.tmp.name, 'khanh-router-r3g-test.bin')
        with open(dummy_bin, 'wb') as f:
            f.write(b'\x27\x05\x19\x56' + os.urandom(1024))
        seal_rom.sign_binaries([dummy_bin], key_dir)
        self.assertTrue(os.path.isfile(dummy_bin + '.sig'))
        ki = seal_rom._ensure_keypair(key_dir)
        self.assertTrue(verify_rsa_sha256(int(ki['n_hex'], 16), int(ki['e']), open(dummy_bin, 'rb').read(), open(dummy_bin + '.sig', 'rb').read()))

        # 5. Kiểm tra workflow GitHub Actions build cả Xiaomi R3P lẫn Xiaomi R3G bằng Native ELF (/usr/sbin/khanh-core)
        wf = pathlib.Path(ROOT, '.github', 'workflows', 'build-r3p-rom.yml').read_text(encoding='utf-8')
        self.assertIn('PROFILE="xiaomi_mi-router-3-pro"', wf)
        self.assertIn('PROFILE="xiaomi_mi-router-3g"', wf)
        self.assertIn('khanh-router-r3g-v${VER}-breed-factory.bin', wf)
        self.assertIn('usr/sbin/khanh-core', wf)
        self.assertIn('usr/lib/libpython3.9.so.1.0', wf)
        self.assertIn('--sign-bin', wf)

        # 6. Trên Linux (GitHub Actions CI), biên dịch & chạy thử thật file nhị phân Native C ELF (/usr/sbin/khanh-core)!
        if sys.platform.startswith('linux') and shutil.which('gcc'):
            nat_root = os.path.join(self.tmp.name, 'fake_native_rootfs')
            nat_app = os.path.join(nat_root, 'root', 'router_ui')
            os.makedirs(nat_app, exist_ok=True)
            shutil.copy2(os.path.join(ROOT, 'app.py'), os.path.join(nat_app, 'app.py'))
            for sub in ('core', 'proxy', 'network', 'web', 'workers', 'templates', 'static'):
                shutil.copytree(
                    os.path.join(ROOT, sub),
                    os.path.join(nat_app, sub),
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc'),
                )
            for rel, body in sys_stub_files.items():
                fp = os.path.join(nat_root, rel)
                os.makedirs(os.path.dirname(fp), exist_ok=True)
                with open(fp, 'w', encoding='utf-8', newline='\n') as f:
                    f.write(body)
            py_mm = f"{sys.version_info.major}.{sys.version_info.minor}"
            nat_info = seal_rom.seal_rootfs(
                nat_root, 'x86-64', '15.6.0', key_dir,
                native_cc=shutil.which('gcc'),
                native_strip=shutil.which('strip') or '',
                py_ver=py_mm,
                allow_test_root=True,
            )
            self.assertTrue(nat_info.get('native'))
            # Toàn bộ /root/router_ui phải biến mất hoàn toàn khỏi SquashFS!
            self.assertFalse(os.path.exists(nat_app), '/root/router_ui vẫn còn tồn tại sau đóng gói Native ELF!')
            elf_path = os.path.join(nat_root, 'usr', 'sbin', 'khanh-core')
            self.assertTrue(os.path.isfile(elf_path))
            elf_bytes = pathlib.Path(elf_path).read_bytes()
            self.assertTrue(elf_bytes.startswith(b'\x7fELF'))
            for leak in (b'rom.manifest', b'khanh_os.pkg', b'create_app', b'KHANH-SECURITY', b'etc/init.d/khanh-router'):
                self.assertNotIn(leak, elf_bytes, f'Native ELF lộ chuỗi {leak!r}')

            nat_env = {k: v for k, v in os.environ.items() if k not in ('PYTHONPATH', 'LD_PRELOAD', 'PYTHONINSPECT', 'PYTHONSTARTUP')}
            nat_env['_KH_TEST_ROOT'] = nat_root
            nat_env['_KH_TEST_PROBE'] = '1'
            n_ok = subprocess.run([elf_path], capture_output=True, text=True, env=nat_env, timeout=25)
            self.assertEqual(n_ok.returncode, 0, msg=f'Native ELF boot failed: rc={n_ok.returncode} out={n_ok.stdout} err={n_ok.stderr}')
            self.assertIn('NATIVE_SEALED_BOOT_OK', n_ok.stdout)

            # Anti-debug: truyền PYTHONINSPECT=1 hoặc LD_PRELOAD lạ -> phải thoát 77 ngay lập tức từ C!
            n_dbg = subprocess.run([elf_path], capture_output=True, text=True, env=dict(nat_env, PYTHONINSPECT='1'), timeout=15)
            self.assertEqual(n_dbg.returncode, 77, msg=f'Native ELF anti-debug không chặn! rc={n_dbg.returncode}')
            n_lp = subprocess.run([elf_path], capture_output=True, text=True, env=dict(nat_env, LD_PRELOAD='/tmp/evil.so'), timeout=15)
            self.assertEqual(n_lp.returncode, 77, msg=f'Native ELF không chặn LD_PRELOAD lạ! rc={n_lp.returncode}')

            # Anti-tamper: sửa 1 byte trong etc/banner -> phải thoát 77 ngay lập tức từ C!
            b_fp = os.path.join(nat_root, 'etc', 'banner')
            orig_b = pathlib.Path(b_fp).read_bytes()
            try:
                pathlib.Path(b_fp).write_bytes(orig_b + b'X')
                n_tmp = subprocess.run([elf_path], capture_output=True, text=True, env=nat_env, timeout=15)
                self.assertEqual(n_tmp.returncode, 77, msg=f'Native ELF anti-tamper không chặn! rc={n_tmp.returncode}')
            finally:
                pathlib.Path(b_fp).write_bytes(orig_b)

    def test_11_strict_wan_lock_dev_splash_and_hidden_wifi_boost(self):
        """Kiểm tra v15.1.0: Khóa chặt chế độ kết nối (Card 4G tắt hẳn dây WAN), Splash nhà phát triển 3s sau login & Boost sóng Wi-Fi ẩn."""
        import network.system_info as si
        import network.wifi as wf

        # 1. Chọn Card 4G -> BẮT BUỘC đặt network.wan.disabled=1 & auto=0 để cắm dây không tự chạy!
        uci_log = []
        later_log = []

        def fake_uci(*a):
            uci_log.append(a)
            if a == ('get', 'network.wan') or a == ('get', 'network.wwan'):
                return 'interface'
            if a == ('get', 'network.wan.proto'):
                return 'dhcp'
            return ''

        with patch.object(si, 'uci', side_effect=fake_uci), \
             patch.object(si, 'later', side_effect=lambda c, d=2: later_log.append(c)), \
             patch('proxy.engine.reapply_later'):
            r4g = si.act_wan_mode({'mode': 'card4g'})
            self.assertTrue(r4g['ok'])
            self.assertIn(('set', 'network.wan.disabled=1'), uci_log)
            self.assertIn(('set', 'network.wan.auto=0'), uci_log)
            self.assertIn(('delete', 'network.wwan.disabled'), uci_log)
            self.assertTrue(any('ifdown wan' in c for c in later_log))

            # Chọn WAN DHCP -> BẮT BUỘC đặt network.wwan.disabled=1 & auto=0 và mở lại network.wan!
            uci_log.clear()
            later_log.clear()
            rdhcp = si.act_wan_mode({'mode': 'dhcp'})
            self.assertTrue(rdhcp['ok'])
            self.assertIn(('delete', 'network.wan.disabled'), uci_log)
            self.assertIn(('set', 'network.wan.auto=1'), uci_log)
            self.assertIn(('set', 'network.wwan.disabled=1'), uci_log)
            self.assertIn(('set', 'network.wwan.auto=0'), uci_log)

            # Chọn Tự động (auto) -> mở cả wan và wwan
            uci_log.clear()
            rauto = si.act_wan_mode({'mode': 'auto'})
            self.assertTrue(rauto['ok'])
            self.assertIn(('delete', 'network.wan.disabled'), uci_log)
            self.assertIn(('delete', 'network.wwan.disabled'), uci_log)

        # Kiểm tra nhận diện đúng loại kết nối thực tế (tránh báo nhầm Card 4G khi đang chạy dây WAN)
        act_wire = si.detect_actual_wan_source({'up': True, 'name': 'wan', 'dev': 'eth0.2'}, wan_proto='dhcp')
        self.assertEqual(act_wire['kind'], 'dhcp')
        self.assertIn('WAN', act_wire['label'])
        with patch.object(si, 'uci', return_value='mbim'):
            act_4g = si.detect_actual_wan_source({'up': True, 'name': 'wwan', 'dev': 'wwan0'})
            self.assertEqual(act_4g['kind'], 'card4g')

        # 2. Kiểm tra Splash thông tin nhà phát triển 5 giây sau login trong app.js
        app_js = pathlib.Path(ROOT, 'static', 'js', 'app.js').read_text(encoding='utf-8')
        for tok in ('PENDING_DEV_SPLASH = true', 'openDevSplash5s', '5000', 'Vui lòng chờ 5s', 'Văn Khánh', '0325456250', 'MB Bank', '/static/img/bank_qr.jpg'):
            self.assertIn(tok, app_js)
        self.assertNotIn('Đóng ngay', app_js)

        # 3. Kiểm tra nâng cấp ẩn phát sóng Wi-Fi công suất cao (country=BO, txpower=28, Beamforming, LDPC, STBC)
        wf_uci = []
        wf_later = []
        with patch.object(wf, 'uci_dump', return_value={
                 'radio0': {'.type': 'wifi-device', 'band': '2g'},
                 'radio1': {'.type': 'wifi-device', 'band': '5g'},
             }), \
             patch.object(wf, 'uci', side_effect=lambda *a: wf_uci.append(a) or ''), \
             patch.object(wf, 'later', side_effect=lambda c, d=2: wf_later.append(c)):
            r5 = wf.act_wifi_save({'radio': 'radio1', 'ssid': 'KHANH_5G', 'enc': 'psk2', 'key': '12345678', 'channel': '149', 'txpower': 'max'})
            self.assertTrue(r5['ok'])
        self.assertIn(('set', 'wireless.radio1.country=BO'), wf_uci)
        self.assertIn(('set', 'wireless.radio1.txpower=28'), wf_uci)
        self.assertIn(('set', 'wireless.radio1.mu_beamformer=1'), wf_uci)
        self.assertIn(('set', 'wireless.radio1.ldpc=1'), wf_uci)
        self.assertTrue(any('iw reg set BO' in c for c in wf_later))

        prep = pathlib.Path(ROOT, 'rom', 'prepare_rootfs.sh').read_text(encoding='utf-8')
        for tok in ("country='BO'", "txpower='28'", "channel='149'", "mu_beamformer='1'", 'iw reg set BO'):
            self.assertIn(tok, prep)

    def test_12_ota_server_updater_button_spinners_5s_splash_and_hidden_integrity_ui(self):
        """Kiểm tra v15.2.0: OTA cập nhật từ máy chủ (R3P/R3G, tự động/thủ công/thông báo, không lộ GitHub),
        vòng quay & chống nhấn đúp nút bấm, ẩn mục Toàn vẹn Firmware khỏi UI, và Splash 5 giây sau login.
        """
        import hashlib
        import json
        import core.updater as upd
        import proxy.smart_egress as se

        ota_db = os.path.join(self.tmp.name, 'ota.json')
        fake_bin = os.path.join(self.tmp.name, 'khanh-router-r3g-v16.0.0-sysupgrade.bin')
        bin_data = b'KHANH_TEST_SYSUPGRADE' + (b'\xAA' * (5 * 1024 * 1024 + 128))
        with open(fake_bin, 'wb') as f:
            f.write(bin_data)
        bin_sha = hashlib.sha256(bin_data).hexdigest()

        fake_release = {
            "tag_name": "v16.0.0-r3p-r3g",
            "published_at": "2026-12-26T12:00:00Z",
            "assets": [
                {"name": "khanh-router-r3p-v16.0.0-sysupgrade.bin", "size": 20700000, "browser_download_url": "https://example.invalid/r3p.bin"},
                {"name": "khanh-router-r3g-v16.0.0-sysupgrade.bin", "size": len(bin_data), "browser_download_url": "https://example.invalid/r3g.bin"},
                {"name": "SHA256SUMS.txt", "size": 200, "browser_download_url": "https://example.invalid/SHA256SUMS.txt"},
            ],
        }
        fake_sha_txt = f"{bin_sha}  khanh-router-r3g-v16.0.0-sysupgrade.bin\n"

        with patch.object(upd, 'OTA_DB', ota_db), \
             patch.object(upd, 'detect_board_id', return_value='r3g'), \
             patch.object(se, 'smart_fetch', side_effect=[
                 (json.dumps(fake_release).encode('utf-8'), 'Trực tiếp'),
                 (fake_sha_txt.encode('utf-8'), 'Trực tiếp'),
             ]):
            res = upd.act_ota_check({})
            self.assertTrue(res['ok'])
            self.assertNotIn('github', res['msg'].lower())
            self.assertIn('máy chủ', res['msg'].lower())
            st = res['ota']
            self.assertTrue(st['has_update'])
            self.assertEqual(st['latest_ver'], '16.0.0')
            self.assertEqual(st['board'], 'r3g')
            self.assertEqual(st['asset_name'], 'khanh-router-r3g-v16.0.0-sysupgrade.bin')
            # Public OTA state tuyệt đối không lộ URL hay tên GitHub
            self.assertNotIn('github', json.dumps(st).lower())
            self.assertNotIn('download_url', st)

            # Kiểm tra cấu hình Tự động / Thủ công
            rc1 = upd.act_ota_config({'auto_update': False})
            self.assertTrue(rc1['ok'])
            self.assertFalse(rc1['ota']['auto_update'])

        # Kiểm tra xác thực file .bin (đúng SHA-256 -> pass, sai SHA-256 -> từ chối)
        with patch('shutil.which', return_value=None):
            ok_v, sha_v = upd.verify_sysupgrade_bin(fake_bin, expected_sha256=bin_sha)
            self.assertTrue(ok_v)
            self.assertEqual(sha_v, bin_sha)
            bad_v, err_v = upd.verify_sysupgrade_bin(fake_bin, expected_sha256='0' * 64)
            self.assertFalse(bad_v)
            self.assertIn('SHA-256', err_v)

        # Kiểm tra giao diện: Ẩn hoàn toàn mục Toàn vẹn Firmware & Chữ ký số ROM, KHÔNG lộ GitHub,
        # có vòng quay nút bấm (lockBtn/BUSY_ACTIONS/.spin), có OTA máy chủ, và Splash 5 giây
        all_ui = '\n'.join(
            f.read_text(encoding='utf-8')
            for f in [pathlib.Path(ROOT, 'templates', 'index.html')] + sorted(pathlib.Path(ROOT, 'static', 'js').glob('*.js'))
        )
        for hidden_txt in ('Toàn vẹn Firmware', 'Chữ ký số ROM', 'RSA-2048', 'HMAC-SHA256-CTR', 'github'):
            self.assertNotIn(hidden_txt.lower(), all_ui.lower(), f'Không được hiển thị {hidden_txt!r} trên giao diện!')
        for req_ui in ('lockBtn', 'BUSY_ACTIONS', 'is-loading', 'openDevSplash5s', 'otaCheck', 'otaSetMode', 'otaApply', 'otaUpload', 'Cập nhật tự động', 'Cập nhật thủ công', 'Kiểm tra cập nhật', 'otapill'):
            self.assertIn(req_ui, all_ui)

        # Kiểm tra /etc/sysupgrade.conf chỉ giữ dữ liệu người dùng, KHÔNG giữ khanh_os.pkg cũ
        prep = pathlib.Path(ROOT, 'rom', 'prepare_rootfs.sh').read_text(encoding='utf-8')
        self.assertIn('/etc/sysupgrade.conf', prep)
        sysup_block = prep.split('/etc/sysupgrade.conf', 1)[1].split('EOF', 1)[0]
        self.assertIn('/root/router_ui/proxy_data.json', sysup_block)
        self.assertIn('/root/router_ui/ota.json', sysup_block)
        self.assertNotIn('khanh_os.pkg', sysup_block)

    def test_13_dmss_ultraviewer_udp_tproxy_and_no_tcp_sniffing(self):
        """Kiểm tra fix Camera DMSS & UltraViewer qua VPN/Proxy:
        - UDP TPROXY chuyển tiếp P2P DMSS & UltraViewer UDP 2112 qua đường hầm VPN/Proxy
          (không đụng DNS chống rò rỉ cổng 53, giữ nguyên chặn WebRTC & Kill-Switch).
        - Tắt TCP payload sniffing (http/tls) tránh treo giao thức nhị phân UltraViewer & DMSS,
          tăng bộ đệm (bufferSize) và thời gian giữ kết nối (handshake/connIdle).
        """
        import json
        import network.system_info as si
        import proxy.firewall as fw
        import proxy.xray_mgr as xm
        from core.store import load_proxy_data, save_proxy_data

        # 1. Kiểm tra phát hiện has_tproxy() thực tế
        with patch.object(si, 'run_cmd', side_effect=['TPROXY target options:\n  --on-port port\n  --on-ip ip', 'KH_TP_OK']), \
             patch('os.path.exists', return_value=False):
            self.assertTrue(si.has_tproxy())
        with patch.object(si, 'run_cmd', return_value='iptables: No target by that name'):
            self.assertFalse(si.has_tproxy())

        # 2. Kiểm tra Xray config: tắt HOÀN TOÀN sniffing trên cả TCP & UDP, không FakeDNS, tăng buffer & timeouts, mở in_udp TPROXY
        px = {'id': 'px_cam', 'name': 'VN-VPN', 'type': 'vless', 'ip': '203.0.113.10', 'port': '443', 'uuid': '11111111-1111-1111-1111-111111111111'}
        pt = {'web': 10000, 'dns': 10001, 'udp': 20000}

        for dm in ('exit', 'custom'):
            conf = xm.build_proxy_config(px, pt, {'dns_mode': dm, 'udp_mode': 'tproxy'}, use_tproxy=True, compat_tier=0)
            lvl0 = conf['policy']['levels']['0']
            self.assertGreaterEqual(lvl0['bufferSize'], 64)
            self.assertGreaterEqual(lvl0['connIdle'], 300)
            self.assertGreaterEqual(lvl0['handshake'], 8)
            self.assertNotIn('fakedns', conf)
            in_web = next(i for i in conf['inbounds'] if i['tag'] == 'in_web_px_cam')
            in_udp = next(i for i in conf['inbounds'] if i['tag'] == 'in_udp_px_cam')
            self.assertEqual(in_web['listen'], '0.0.0.0')
            self.assertEqual(in_web['sniffing'], {'enabled': False})
            self.assertEqual(in_udp['listen'], '0.0.0.0')
            self.assertEqual(in_udp['settings'], {'network': 'udp', 'followRedirect': True})
            self.assertEqual(in_udp['streamSettings']['sockopt']['tproxy'], 'tproxy')
            self.assertEqual(in_udp['sniffing'], {'enabled': False})
            # Route đưa cả in_web, in_dns và in_udp vào out_px_cam
            last_rule = conf['routing']['rules'][-1]
            self.assertIn('in_web_px_cam', last_rule['inboundTag'])
            self.assertIn('in_dns_px_cam', last_rule['inboundTag'])
            self.assertIn('in_udp_px_cam', last_rule['inboundTag'])
            self.assertEqual(last_rule['outboundTag'], 'out_px_cam')

        # 3. Kiểm tra Firewall iptables UDP TPROXY + DNS 53 + WebRTC + Kill-Switch
        d = load_proxy_data()
        self.assertEqual(d['settings']['udp_mode'], 'tproxy')
        d['proxies'].append(px)
        d['settings']['global_on'] = True
        d['settings']['global_proxy'] = 'px_cam'
        d['settings']['anti_dns_leak'] = True
        d['settings']['anti_ip_leak'] = True
        save_proxy_data(d)

        cmds = []
        with patch.object(fw, 'run_batch', side_effect=lambda c: cmds.extend(c) or 0), \
             patch.object(fw, 'run_cmd', return_value=''), \
             patch.object(si, 'all_seen_devices', return_value=[]), \
             patch.object(si, 'lan_net', return_value=('192.168.5', '192.168.5.1')), \
             patch.object(si, 'has_tproxy', return_value=True), \
             patch.object(si, 'has_ipset', return_value=False), \
             patch.object(si, 'has_ipt_ext', return_value=True):
            fw.sync_iptables(load_proxy_data(), {'px_cam': pt}, {'px_cam'})
        joined = '\n'.join(cmds)

        # Phải bật policy routing & TPROXY UDP (cổng 20000, mark 0x20000/0x20000)
        self.assertIn('ip rule add fwmark 0x20000/0x20000 lookup 233', joined)
        self.assertIn('ip route replace local 0.0.0.0/0 dev lo table 233', joined)
        self.assertIn('-p udp -j TPROXY --on-port 20000 --on-ip 127.0.0.1 --tproxy-mark 0x20000/0x20000', joined)
        # Loại trừ IP máy chủ VPN và cổng 53,443,853 trước TPROXY để không đụng DNS chống rò rỉ cổng 53
        self.assertIn('-p udp -d 203.0.113.10 -j RETURN', joined)
        self.assertIn('-p udp -m multiport --dports 53,443,853 -j RETURN', joined)
        # Chặn WebRTC STUN PHẢI đứng TRƯỚC TPROXY trong PROXY_MANGLE!
        idx_stun = joined.index('-p udp -m multiport --dports 3478,3479,5349,5350,19302:19309 -j DROP')
        idx_tproxy = joined.index('-p udp -j TPROXY --on-port 20000')
        self.assertLess(idx_stun, idx_tproxy)
        # Giữ nguyên chuyển hướng DNS 53 -> 5353 & Kill-Switch chặn rò UDP/TCP trên FORWARD
        self.assertIn('-p udp --dport 53 -j REDIRECT --to-ports 5353', joined)
        self.assertIn('-s 192.168.5.0/24 -p tcp -j REJECT --reject-with tcp-reset', joined)
        self.assertIn('-s 192.168.5.0/24 -p udp -j REJECT --reject-with icmp-port-unreachable', joined)

        # 4. Kiểm tra nâng cấp 1 lần từ cấu hình cũ udp_mode='direct' -> 'tproxy' (giữ nguyên 'block')
        with open(self.db_path, 'w', encoding='utf-8') as f:
            json.dump({'settings': {'udp_mode': 'direct'}}, f)
        migrated = load_proxy_data()
        self.assertEqual(migrated['settings']['udp_mode'], 'tproxy')
        self.assertTrue(migrated['settings']['udp_tproxy_migrated'])
        # Nếu người dùng chủ động đặt lại 'direct' sau migration thì phải tôn trọng
        migrated['settings']['udp_mode'] = 'direct'
        save_proxy_data(migrated)
        self.assertEqual(load_proxy_data()['settings']['udp_mode'], 'direct')

        # 5. Kiểm tra gói TPROXY có mặt trong CI build các dòng máy, sysctl UDP timeout, và UI có lựa chọn TPROXY
        wf = pathlib.Path(ROOT, '.github', 'workflows', 'build-r3p-rom.yml').read_text(encoding='utf-8')
        self.assertGreaterEqual(wf.count('iptables-mod-tproxy kmod-ipt-tproxy'), 2)
        prep = pathlib.Path(ROOT, 'rom', 'prepare_rootfs.sh').read_text(encoding='utf-8')
        self.assertIn('nf_conntrack_udp_timeout = 60', prep)
        ui_vpn = pathlib.Path(ROOT, 'static', 'js', 'views_vpn_net.js').read_text(encoding='utf-8')
        self.assertIn('value="tproxy"', ui_vpn)

    def test_14_multi_model_ota_detection_and_build_matrix(self):
        """Kiểm tra v15.4.0: Build đa dòng máy (Xiaomi, Newifi, JCG, HiWiFi, x86/x64 BIOS+UEFI, ARM64)
        và OTA tự nhận diện đúng bo mạch + định dạng .bin / .img.gz ngay trong Cài đặt.
        """
        import hashlib
        import json
        import core.updater as upd
        import network.system_info as si
        import proxy.smart_egress as se

        # 1. Kiểm tra nhận diện bo mạch qua rom.manifest (kể cả x86_64 BIOS vs UEFI!)
        with patch.object(upd, '_manifest_board_id', return_value='newifi-d2'):
            self.assertEqual(upd.detect_board_id(), 'newifi-d2')
        with patch.object(upd, '_manifest_board_id', return_value='redmi-ac2100'):
            self.assertEqual(upd.detect_board_id(), 'redmi-ac2100')
        with patch.object(upd, '_manifest_board_id', return_value='x86-64'), \
             patch.object(upd, '_is_uefi_boot', return_value=False):
            self.assertEqual(upd.detect_board_id(), 'x86-64')
        with patch.object(upd, '_manifest_board_id', return_value='x86-64'), \
             patch.object(upd, '_is_uefi_boot', return_value=True):
            self.assertEqual(upd.detect_board_id(), 'x86-64-efi')
        with patch.object(upd, '_manifest_board_id', return_value='x86-32'), \
             patch.object(upd, '_is_uefi_boot', return_value=True):
            self.assertEqual(upd.detect_board_id(), 'x86-32-efi')

        # 2. Kiểm tra fallback nhận diện theo model / platform.machine() khi không có rom.manifest
        with patch.object(upd, '_manifest_board_id', return_value=''), \
             patch('os.path.exists', return_value=False), \
             patch.object(si, 'get_board_model', return_value='Newifi D2'):
            self.assertEqual(upd.detect_board_id(), 'newifi-d2')
        with patch.object(upd, '_manifest_board_id', return_value=''), \
             patch('os.path.exists', return_value=False), \
             patch.object(si, 'get_board_model', return_value='Xiaomi Redmi Router AC2100'):
            self.assertEqual(upd.detect_board_id(), 'redmi-ac2100')
        with patch.object(upd, '_manifest_board_id', return_value=''), \
             patch('os.path.exists', return_value=False), \
             patch.object(si, 'get_board_model', return_value='Xiaomi Mi Router AC2100'):
            self.assertEqual(upd.detect_board_id(), 'mi-ac2100')
        with patch.object(upd, '_manifest_board_id', return_value=''), \
             patch('os.path.exists', return_value=False), \
             patch.object(si, 'get_board_model', return_value='Intel NUC'), \
             patch('platform.machine', return_value='x86_64'), \
             patch.object(upd, '_is_uefi_boot', return_value=True):
            self.assertEqual(upd.detect_board_id(), 'x86-64-efi')

        # 3. Kiểm tra _select_board_assets() chọn ĐÚNG file .bin / .img.gz cho từng model (không nhầm BIOS/UEFI)
        assets = [
            {"name": "khanh-router-r3p-v16.0.0-sysupgrade.bin", "size": 20000000, "browser_download_url": "https://x/r3p.bin"},
            {"name": "khanh-router-r3g-v16.0.0-sysupgrade.bin", "size": 20000000, "browser_download_url": "https://x/r3g.bin"},
            {"name": "khanh-router-mi4-v16.0.0-sysupgrade.bin", "size": 20000000, "browser_download_url": "https://x/mi4.bin"},
            {"name": "khanh-router-mi-ac2100-v16.0.0-sysupgrade.bin", "size": 20000000, "browser_download_url": "https://x/mi-ac2100.bin"},
            {"name": "khanh-router-redmi-ac2100-v16.0.0-sysupgrade.bin", "size": 20000000, "browser_download_url": "https://x/redmi-ac2100.bin"},
            {"name": "khanh-router-newifi-d2-v16.0.0-sysupgrade.bin", "size": 20000000, "browser_download_url": "https://x/d2.bin"},
            {"name": "khanh-router-newifi-d1-v16.0.0-sysupgrade.bin", "size": 20000000, "browser_download_url": "https://x/d1.bin"},
            {"name": "khanh-router-jcg-q20-v16.0.0-sysupgrade.bin", "size": 20000000, "browser_download_url": "https://x/q20.bin"},
            {"name": "khanh-router-hiwifi-hc5962-v16.0.0-sysupgrade.bin", "size": 20000000, "browser_download_url": "https://x/b70.bin"},
            {"name": "khanh-router-x86-64-v16.0.0-combined.img.gz", "size": 28000000, "browser_download_url": "https://x/x64.img.gz"},
            {"name": "khanh-router-x86-64-v16.0.0-combined-efi.img.gz", "size": 29000000, "browser_download_url": "https://x/x64-efi.img.gz"},
            {"name": "khanh-router-x86-32-v16.0.0-combined.img.gz", "size": 27000000, "browser_download_url": "https://x/x32.img.gz"},
            {"name": "khanh-router-x86-32-v16.0.0-combined-efi.img.gz", "size": 28000000, "browser_download_url": "https://x/x32-efi.img.gz"},
            {"name": "khanh-router-nanopi-r2s-v16.0.0-sysupgrade.img.gz", "size": 25000000, "browser_download_url": "https://x/r2s.img.gz"},
            {"name": "khanh-router-rpi4-v16.0.0-sysupgrade.img.gz", "size": 26000000, "browser_download_url": "https://x/rpi4.img.gz"},
            {"name": "SHA256SUMS.txt", "size": 1200, "browser_download_url": "https://x/SHA256SUMS.txt"},
        ]
        expected_map = {
            'r3p': 'khanh-router-r3p-v16.0.0-sysupgrade.bin',
            'r3g': 'khanh-router-r3g-v16.0.0-sysupgrade.bin',
            'mi4': 'khanh-router-mi4-v16.0.0-sysupgrade.bin',
            'mi-ac2100': 'khanh-router-mi-ac2100-v16.0.0-sysupgrade.bin',
            'redmi-ac2100': 'khanh-router-redmi-ac2100-v16.0.0-sysupgrade.bin',
            'newifi-d2': 'khanh-router-newifi-d2-v16.0.0-sysupgrade.bin',
            'newifi-d1': 'khanh-router-newifi-d1-v16.0.0-sysupgrade.bin',
            'jcg-q20': 'khanh-router-jcg-q20-v16.0.0-sysupgrade.bin',
            'hiwifi-hc5962': 'khanh-router-hiwifi-hc5962-v16.0.0-sysupgrade.bin',
            'x86-64': 'khanh-router-x86-64-v16.0.0-combined.img.gz',
            'x86-64-efi': 'khanh-router-x86-64-v16.0.0-combined-efi.img.gz',
            'x86-32': 'khanh-router-x86-32-v16.0.0-combined.img.gz',
            'x86-32-efi': 'khanh-router-x86-32-v16.0.0-combined-efi.img.gz',
            'nanopi-r2s': 'khanh-router-nanopi-r2s-v16.0.0-sysupgrade.img.gz',
            'rpi4': 'khanh-router-rpi4-v16.0.0-sysupgrade.img.gz',
        }
        for bid, want_fn in expected_map.items():
            sel, sha_a, _, _ = upd._select_board_assets(assets, bid)
            self.assertIsNotNone(sel, f'Không chọn được asset cho {bid}')
            self.assertEqual(sel['name'], want_fn, f'Sai asset cho {bid}')
            self.assertIsNotNone(sha_a)

        # 4. Kiểm tra OTA check trên x86_64 UEFI (.img.gz)
        ota_db = os.path.join(self.tmp.name, 'ota_x64.json')
        fake_sha = hashlib.sha256(b'x86-64-efi-test').hexdigest()
        fake_rel = {"tag_name": "v16.0.0", "published_at": "2026-12-30T12:00:00Z", "assets": assets}
        with patch.object(upd, 'OTA_DB', ota_db), \
             patch.object(upd, 'detect_board_id', return_value='x86-64-efi'), \
             patch.object(se, 'smart_fetch', side_effect=[
                 (json.dumps(fake_rel).encode('utf-8'), 'Trực tiếp'),
                 (f"{fake_sha}  khanh-router-x86-64-v16.0.0-combined-efi.img.gz\n".encode('utf-8'), 'Trực tiếp'),
             ]):
            r = upd.act_ota_check({})
            self.assertTrue(r['ok'])
            self.assertTrue(r['ota']['has_update'])
            self.assertEqual(r['ota']['board'], 'x86-64-efi')
            self.assertEqual(r['ota']['asset_name'], 'khanh-router-x86-64-v16.0.0-combined-efi.img.gz')

        # 5. Kiểm tra CI workflow chứa đủ toàn bộ dòng máy & ký cả .bin lẫn .img.gz
        wf = pathlib.Path(ROOT, '.github', 'workflows', 'build-r3p-rom.yml').read_text(encoding='utf-8')
        for tok in (
            'xiaomi_mi-router-3-pro', 'xiaomi_mi-router-3g', 'xiaomi_mi-router-4',
            'xiaomi_mi-router-ac2100', 'xiaomi_redmi-router-ac2100',
            'd-team_newifi-d2', 'lenovo_newifi-d1', 'jcg_q20', 'hiwifi_hc5962',
            'x86-64', 'x86-32', 'friendlyarm_nanopi-r2s', 'rpi-4',
            '*.bin "$OUT"/*.img.gz', 'sha256sum *.bin *.img.gz',
        ):
            self.assertIn(tok, wf)

    def test_15_vpn_test_only_tunnel_fix_and_net_ping_tab(self):
        """Kiểm tra v15.5.0: Fix lỗi test đường hầm VPN/Proxy (tự retry compat/socks5 + probe 1.1.1.1),
        gọn nút Test không kèm + DNS trong Tab VPN, và thêm tab Kiểm tra Ping tới địa chỉ / IP.
        """
        import network.system_info as si
        import proxy.parser as parser
        import proxy.smart_egress as se
        from web.actions import ACTIONS

        # 1. Kiểm tra tự động retry compat=True cho VLESS khi TCP mở nhưng lần đầu tunnel chưa phản hồi
        px_vless = {'id': 'px_retry', 'name': 'VN-VLESS', 'type': 'vless', 'ip': '203.0.113.5', 'port': '443', 'uuid': '11111111-1111-1111-1111-111111111111'}
        calls = []

        def fake_sess(p, force_compat=False, socks_local_dns=False):
            calls.append((force_compat, socks_local_dns))
            return (['-x', f'http://127.0.0.1:{39001 if force_compat else 39000}'], lambda: None)

        def fake_probe(args, check_dns=False):
            self.assertFalse(check_dns)
            if '39001' in ' '.join(args):
                return {'ip': '103.1.2.3', 'country': 'Vietnam'}, 42, '', ''
            return {}, 0, '', ''

        with patch.object(parser, 'resolve_host_ipv4', return_value='203.0.113.5'), \
             patch.object(parser, 'tcp_ping', return_value=77), \
             patch.object(parser, 'icmp_ping', return_value=70), \
             patch.object(parser, 'proxy_session', side_effect=fake_sess), \
             patch.object(se, '_probe_ip_over_curl_args', side_effect=fake_probe):
            res = se.check_proxy_multi_endpoint(px_vless)
            self.assertTrue(res['ok'])
            self.assertEqual(res['ping'], '42ms')
            self.assertEqual(res['ip_out'], '103.1.2.3')
            self.assertEqual(calls, [(False, False), (True, False)])

        # 2. Kiểm tra tự động retry socks5:// khi socks5h:// thất bại
        px_s5 = {'id': 'px_s5', 'name': 'S5', 'type': 'socks5', 'ip': '203.0.113.6', 'port': '1080'}
        s5_calls = []

        def fake_s5_sess(p, force_compat=False, socks_local_dns=False):
            s5_calls.append(socks_local_dns)
            return (['-x', f"{'socks5' if socks_local_dns else 'socks5h'}://203.0.113.6:1080"], lambda: None)

        def fake_s5_probe(args, check_dns=False):
            if 'socks5://' in ' '.join(args):
                return {'ip': '203.0.113.6', 'country': 'Singapore'}, 55, '', ''
            return {}, 0, '', ''

        with patch.object(parser, 'resolve_host_ipv4', return_value='203.0.113.6'), \
             patch.object(parser, 'tcp_ping', return_value=50), \
             patch.object(parser, 'icmp_ping', return_value=-1), \
             patch.object(parser, 'proxy_session', side_effect=fake_s5_sess), \
             patch.object(se, '_probe_ip_over_curl_args', side_effect=fake_s5_probe):
            res_s5 = se.check_proxy_multi_endpoint(px_s5)
            self.assertTrue(res_s5['ok'])
            self.assertEqual(s5_calls, [False, True])

        # 3. Kiểm tra action `net_ping` cho Tab Kiểm tra Ping
        self.assertIn('net_ping', ACTIONS)
        bad_r = si.act_net_ping({'host': 'bad host; rm -rf /'})
        self.assertFalse(bad_r['ok'])

        fake_ping_out = (
            "PING 1.1.1.1 (1.1.1.1): 56 data bytes\n"
            "64 bytes from 1.1.1.1: seq=0 ttl=57 time=12.4 ms\n"
            "64 bytes from 1.1.1.1: seq=1 ttl=57 time=14.6 ms\n"
            "2 packets transmitted, 2 packets received, 0% packet loss\n"
            "round-trip min/avg/max = 12.4/13.5/14.6 ms\n"
        )
        with patch('shutil.which', return_value='/bin/ping'), \
             patch.object(si, 'run', return_value=fake_ping_out), \
             patch.object(parser, 'resolve_host_ipv4', return_value='1.1.1.1'), \
             patch.object(parser, 'tcp_ping', return_value=15):
            ok_r = si.act_net_ping({'host': 'https://1.1.1.1/', 'count': 2, 'port': 443})
            self.assertTrue(ok_r['ok'])
            self.assertTrue(ok_r['reachable'])
            self.assertEqual(ok_r['host'], '1.1.1.1')
            self.assertEqual(ok_r['received'], 2)
            self.assertEqual(ok_r['loss_pct'], 0)
            self.assertEqual(ok_r['avg_ms'], 13.5)
            self.assertEqual(ok_r['tcp_ms'], 15)

        # 4. Kiểm tra UI: Tab VPN chỉ còn nút Test (không còn Test ping + DNS), và có tab Kiểm tra Ping
        ui_vpn = pathlib.Path(ROOT, 'static', 'js', 'views_vpn_net.js').read_text(encoding='utf-8')
        ui_app = pathlib.Path(ROOT, 'static', 'js', 'app.js').read_text(encoding='utf-8')
        self.assertNotIn('Test ping + DNS', ui_vpn)
        self.assertNotIn('Test + DNS tất cả', ui_vpn)
        self.assertIn('function vPing()', ui_vpn)
        self.assertIn("go('net_ping'", ui_vpn)
        self.assertIn("['ping', 'activity', 'Kiểm tra Ping']", ui_app)

    def test_16_unified_vpn_test_sub_over_vpn_and_visual_ping_ipv4(self):
        """Kiểm tra v15.6.0:
        - Hợp nhất Test VPN giữa Trang chủ & Tab VPN (dùng chung /api/ping_vpn + tái sử dụng cổng HTTP nội bộ VPN đang chạy).
        - Thêm/tải Link Sub thành công khi đang bật VPN (đi trực tiếp qua đường hầm VPN đang chạy, tự vượt captive portal).
        - Tab Kiểm tra Ping trực quan (biểu đồ cột từng gói TCP qua VPN/WAN + ICMP) & Kiểm tra IPv4 thực tế (`net_ip`).
        """
        import app as main_app
        import network.system_info as si
        import proxy.parser as parser
        import proxy.smart_egress as se
        import proxy.xray_mgr as xm
        from core.store import get_proxy_ports, load_proxy_data, save_proxy_data
        from web.actions import ACTIONS

        # 1. Cổng HTTP nội bộ 127.0.0.1:30000+slot trong Xray config & proxy_session tái sử dụng ngay
        d = load_proxy_data()
        px = {'id': 'px_live', 'name': 'SG-Live', 'type': 'vless', 'ip': '203.0.113.20', 'port': '443', 'uuid': '11111111-1111-1111-1111-111111111111'}
        d['proxies'].append(px)
        d['settings']['global_on'] = True
        d['settings']['global_proxy'] = 'px_live'
        save_proxy_data(d)

        ports = get_proxy_ports(load_proxy_data())
        self.assertEqual(ports['px_live']['http'], 30000)
        conf = xm.build_proxy_config(px, ports['px_live'], {'dns_mode': 'exit', 'udp_mode': 'tproxy'}, use_tproxy=True)
        in_http = next(i for i in conf['inbounds'] if i['tag'] == 'in_http_px_live')
        self.assertEqual(in_http['listen'], '127.0.0.1')
        self.assertEqual(in_http['port'], 30000)
        self.assertEqual(in_http['protocol'], 'http')
        self.assertIn('in_http_px_live', conf['routing']['rules'][-1]['inboundTag'])

        with patch.object(xm, 'get_running_http_port', return_value=30000), \
             patch.object(xm, 'xray_bin', side_effect=AssertionError('Không được spawn Xray thứ 2 khi VPN đang chạy!')):
            args, done = parser.proxy_session(px)
            self.assertEqual(args, ['-x', 'http://127.0.0.1:30000'])
            done()

        # 2. parse_sub tự đi qua VPN đang chạy & tự vượt captive portal HTML ở đường trực tiếp
        sample_link = b'vless://11111111-1111-1111-1111-111111111111@203.0.113.30:443?type=ws&security=tls#SubVPN1\n'
        with patch.object(parser, 'fetch_url_smart', side_effect=[(b'<html>Viettel het data</html>', 'Trực tiếp'), (sample_link, 'VPN đang chạy: SG-Live')]):
            items, via = parser.parse_sub('https://sub.example.com/list', with_via=True)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]['name'], 'SubVPN1')
            self.assertIn('VPN đang chạy', via)

        # 3. Cả POST /api/ping_vpn ({id}) lẫn GET /api/check_vpn/<id> đều trả về kết quả hợp nhất đồng bộ
        client = main_app.app.test_client()
        lr = client.post('/api/login', json={'user': 'admin', 'password': 'admin'})
        csrf = lr.get_json()['csrf']
        fake_chk = {'ok': True, 'ip_out': '45.32.10.99', 'country': 'Singapore', 'ping': '35ms', 'tcp': 25, 'icmp': 20, 'dns_ip': '', 'dns_geo': '', 'dns_match': False, 'via_relay': '', 'error': ''}
        with patch.object(se, 'check_proxy_multi_endpoint', return_value=fake_chk):
            r1 = client.post('/api/ping_vpn', json={'id': 'px_live'}, headers={'X-CSRF-Token': csrf, 'X-Requested-With': 'XMLHttpRequest'}).get_json()
            r2 = client.get('/api/check_vpn/px_live').get_json()
            self.assertTrue(r1['ok'] and r2['ok'])
            self.assertEqual(r1['status'], 'Live')
            self.assertEqual(r2['status'], 'Live')
            self.assertEqual(r1['ip_out'], r2['ip_out'])

        # 4. Kiểm tra IPv4 thực tế (`net_ip`) & Ping trực quan qua VPN (`net_ping`)
        self.assertIn('net_ip', ACTIONS)
        with patch.object(xm, 'any_xray_running', return_value=True), \
             patch.object(xm, 'get_active_local_http_proxy', return_value=('px_live', 30000)), \
             patch.object(si, '_probe_public_ipv4', side_effect=[
                 {'ok': True, 'ip': '45.32.10.99', 'country': 'Singapore', 'isp': 'Vultr', 'ms': 38, 'error': ''},
                 {'ok': True, 'ip': '171.224.10.5', 'country': 'Vietnam', 'isp': 'Viettel', 'ms': 25, 'error': ''},
             ]):
            ipr = si.act_net_ip({})
            self.assertTrue(ipr['ok'])
            self.assertTrue(ipr['protected'])
            self.assertEqual(ipr['effective_ip'], '45.32.10.99')
            self.assertEqual(ipr['wan']['ip'], '171.224.10.5')

        with patch.object(xm, 'get_active_local_http_proxy', return_value=('px_live', 30000)), \
             patch.object(se, 'tcp_ping_via_http_proxy', side_effect=[40, 44, 42, 46]), \
             patch.object(parser, 'resolve_host_ipv4', return_value='142.250.199.78'), \
             patch('shutil.which', return_value=None):
            pr = si.act_net_ping({'host': 'google.com', 'count': 4, 'port': 443, 'route': 'vpn'})
            self.assertTrue(pr['ok'])
            self.assertTrue(pr['reachable'])
            self.assertEqual(pr['route_used'], 'vpn')
            self.assertEqual(pr['tcp_samples'], [40, 44, 42, 46])
            self.assertEqual(pr['tcp_ok'], 4)
            self.assertEqual(pr['tcp_avg'], 43.0)

        # 5. Kiểm tra UI: Tab VPN gọi chung /api/ping_vpn và Tab Ping có kiểm tra IPv4 thực tế + biểu đồ cột
        ui_vpn = pathlib.Path(ROOT, 'static', 'js', 'views_vpn_net.js').read_text(encoding='utf-8')
        self.assertIn("call('/api/ping_vpn', { id })", ui_vpn)
        self.assertIn('checkRealIpv4', ui_vpn)
        self.assertIn('_pingBarsHtml', ui_vpn)
        self.assertIn("go('net_ip'", ui_vpn)

    def test_17_hw_nat_qr_splash_and_open_wifi(self):
        """Kiểm tra v15.7.0: Tăng tốc phần cứng NAT, popup tác giả 5s kèm QR không đóng sớm, Wi-Fi mở Van Khanh."""
        import network.system_info as si
        from core.config import DEFAULT_WIFI_PASS, DEFAULT_WIFI_SSID, VERSION
        from web.actions import ACTIONS

        self.assertEqual(VERSION, '15.7.0')
        self.assertEqual(DEFAULT_WIFI_SSID, 'Van Khanh')
        self.assertEqual(DEFAULT_WIFI_PASS, '')
        self.assertIn('hw_nat', ACTIONS)

        # 1. Kiểm tra bật / tắt Tăng tốc phần cứng NAT (UCI flow_offloading + flow_offloading_hw)
        uci_calls = []
        later_calls = []
        with patch.object(si, 'uci', side_effect=lambda *a: (uci_calls.append(a) or ('1' if a[0] == 'get' else ''))), \
             patch.object(si, 'later', side_effect=lambda c, d=1: later_calls.append(c)), \
             patch('proxy.engine.reapply_later'):
            r_on = si.act_hw_nat({'enabled': True})
            self.assertTrue(r_on['ok'])
            self.assertIn(('set', 'firewall.@defaults[0].flow_offloading=1'), uci_calls)
            self.assertIn(('set', 'firewall.@defaults[0].flow_offloading_hw=1'), uci_calls)
            self.assertIn(('commit', 'firewall'), uci_calls)
            self.assertTrue(any('firewall reload' in c for c in later_calls))

            uci_calls.clear()
            r_off = si.act_hw_nat({'enabled': False})
            self.assertTrue(r_off['ok'])
            self.assertIn(('set', 'firewall.@defaults[0].flow_offloading=0'), uci_calls)
            self.assertIn(('set', 'firewall.@defaults[0].flow_offloading_hw=0'), uci_calls)

        # 2. Kiểm tra ảnh QR ngân hàng tồn tại trong static/img/bank_qr.jpg & popup 5s bị khóa
        qr_path = pathlib.Path(ROOT, 'static', 'img', 'bank_qr.jpg')
        self.assertTrue(qr_path.is_file() and qr_path.stat().st_size > 5000)
        app_js = pathlib.Path(ROOT, 'static', 'js', 'app.js').read_text(encoding='utf-8')
        self.assertIn('MODAL_LOCKED', app_js)
        self.assertIn('/static/img/bank_qr.jpg', app_js)
        self.assertNotIn('Đóng ngay', app_js)
        vpn_js = pathlib.Path(ROOT, 'static', 'js', 'views_vpn_net.js').read_text(encoding='utf-8')
        self.assertIn('toggleHwNat', vpn_js)
        self.assertIn('Tăng tốc phần cứng NAT', vpn_js)
        self.assertIn('/static/img/bank_qr.jpg', vpn_js)
        self.assertIn('Van Khanh', vpn_js)


if __name__ == '__main__':
    unittest.main(verbosity=2)

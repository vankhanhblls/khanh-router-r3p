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
        self.assertIn("ssid='KHANH'", prep)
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


if __name__ == '__main__':
    unittest.main(verbosity=2)

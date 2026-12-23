"""Bộ kiểm thử tự động xác minh:
1. Cấu trúc module tách gọn, không lỗi cú pháp, không circular import.
2. Phân bổ cổng cố định (port_slots): xóa/thêm proxy khác không làm dịch cổng proxy đang chạy.
3. Xray cô lập theo từng proxy: chuyển proxy cho thiết bị A KHÔNG dừng/khởi động lại Xray của thiết bị B/C.
4. Chống lộ IP gốc (Fail-Closed Kill-Switch):
   - Proxy bị lỗi/chết hoặc bị xóa -> thiết bị bị khóa hoàn toàn (TCP REJECT, UDP DROP, DNS SERVFAIL, IPv6 REJECT).
   - Thiết bị đổi từ Mạng gốc -> Qua proxy -> PROXY_QUIC_BLOCK cắt ngay kết nối TCP trực tiếp cũ,
     hoán đổi chuỗi nguyên tử (0ms gap), xả conntrack CHỈ cho thiết bị A (không `conntrack -F`).
   - KH_GUARD chỉ khóa ĐÚNG thiết bị A đang chuyển proxy, KHÔNG khóa thiết bị B/C/D!
5. DNS Proxy: hoán đổi bảng nguyên tử, hạ TTL FakeDNS <= 15s, SERVFAIL khi fail-closed,
   không xóa nhầm DNS cache của proxy khác.
6. Rotation: sửa lỗi `rotate_scope='all'` nay xoay đúng cả `rules`, `wifi_proxies`, `global_proxy`,
   và xoay riêng 1 thiết bị chỉ tác động thiết bị đó.
7. Flask routes & static assets & security headers hoạt động đúng.
"""

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


class TestRouterModularIsolation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, 'proxy_data.json')
        self.auth_path = os.path.join(self.tmp.name, 'auth.json')

        import core.config as cfg
        import core.store as store
        import proxy.firewall as fw
        import proxy.xray_mgr as xm
        import proxy.dns_proxy as dp

        self._orig_proxy_db = store.PROXY_DB
        self._orig_auth_db = store.AUTH_DB
        store.PROXY_DB = self.db_path
        store.AUTH_DB = self.auth_path
        cfg.PROXY_DB = self.db_path
        cfg.AUTH_DB = self.auth_path

        # Reset runtime states
        fw.PREV_STATE.update(dev_routes={}, wifi_routes={}, global_opts=None)
        fw.PREV_STATE['global'] = None
        xm._INSTANCES.clear()
        xm._LAST_ERRORS.clear()
        dp.DNS_CACHE.clear()

    def tearDown(self):
        import core.config as cfg
        import core.store as store
        store.PROXY_DB = self._orig_proxy_db
        store.AUTH_DB = self._orig_auth_db
        cfg.PROXY_DB = self._orig_proxy_db
        cfg.AUTH_DB = self._orig_auth_db
        self.tmp.cleanup()

    def _seed_data(self):
        from core.store import save_proxy_data
        data = {
            "proxies": [
                {"id": "px1", "name": "US-1", "type": "socks5", "ip": "1.1.1.1", "port": "1080", "tcp": 20, "status": "Live"},
                {"id": "px2", "name": "SG-2", "type": "socks5", "ip": "2.2.2.2", "port": "1080", "tcp": 25, "status": "Live"},
                {"id": "px3", "name": "JP-3", "type": "socks5", "ip": "3.3.3.3", "port": "1080", "tcp": 30, "status": "Live"},
            ],
            "rules": {
                "AA:AA:AA:AA:AA:01": {"ip": "192.168.1.101", "use_proxy": True, "proxy_id": "px1", "block_webrtc": False},
                "BB:BB:BB:BB:BB:02": {"ip": "192.168.1.102", "use_proxy": True, "proxy_id": "px3", "block_webrtc": True},
                "CC:CC:CC:CC:CC:03": {"ip": "192.168.1.103", "use_proxy": False, "proxy_id": "", "block_webrtc": False},
            },
            "wifi_proxies": {},
            "blocked": [],
            "forwards": [],
            "subs": [],
            "settings": {
                "global_on": False,
                "global_proxy": "",
                "failover": ["px1", "px2", "px3"],
                "dns_mode": "exit",
                "dns_custom": "1.1.1.1",
                "block_domains": [],
                "direct_domains": ["domain:ezvizlife.com"],
                "direct_ips": [],
                "direct_ports": "",
                "udp_mode": "block",
                "mux": False,
                "rotate_pool": "all",
                "rotate_scope": "all",
            },
            "devices": {},
            "known": {},
            "known_seeded": True,
            "vsched": {},
        }
        save_proxy_data(data)
        return data

    def test_01_stable_port_slots_never_shift_on_delete(self):
        """Xóa px1 không làm thay đổi slot/cổng của px2 và px3."""
        from core.store import get_proxy_ports, load_proxy_data, save_proxy_data

        self._seed_data()
        ports_before = get_proxy_ports()
        self.assertEqual(ports_before['px1']['web'], 10000)
        self.assertEqual(ports_before['px2']['web'], 10002)
        self.assertEqual(ports_before['px3']['web'], 10004)

        d = load_proxy_data()
        d['proxies'] = [p for p in d['proxies'] if p['id'] != 'px1']
        save_proxy_data(d)

        ports_after = get_proxy_ports()
        self.assertNotIn('px1', ports_after)
        # px2 và px3 GIỮ NGUYÊN CỔNG!
        self.assertEqual(ports_after['px2']['web'], ports_before['px2']['web'])
        self.assertEqual(ports_after['px2']['dns'], ports_before['px2']['dns'])
        self.assertEqual(ports_after['px3']['web'], ports_before['px3']['web'])
        self.assertEqual(ports_after['px3']['udp'], ports_before['px3']['udp'])

    def test_02_per_proxy_xray_does_not_restart_unaffected_proxy(self):
        """Đổi thiết bị A từ px1 -> px2: CHỈ khởi động px2 và dừng px1, KHÔNG đụng px3 của thiết bị B!"""
        from core.store import get_proxy_ports, load_proxy_data, save_proxy_data
        import proxy.xray_mgr as xm

        self._seed_data()
        started = []
        stopped = []

        def fake_start(p, pt, settings, use_tproxy):
            pid = p['id']
            started.append(pid)
            xm._INSTANCES[pid] = {
                "sig": xm._proxy_sig(p, pt, settings, use_tproxy),
                "proc": None,
                "conf": xm.conf_path_for(pid),
                "web": pt['web'],
                "dns": pt['dns'],
                "udp": pt['udp'],
            }
            return True

        def fake_stop(pid):
            stopped.append(pid)
            xm._INSTANCES.pop(pid, None)

        with patch.object(xm, '_start_instance', side_effect=fake_start), \
             patch.object(xm, '_stop_instance', side_effect=fake_stop), \
             patch.object(xm, '_is_instance_alive', side_effect=lambda pid: pid in xm._INSTANCES), \
             patch.object(xm, '_find_pids_by_conf', return_value=[]), \
             patch.object(xm, '_find_all_managed_pids', return_value={}):

            d = load_proxy_data()
            ports = get_proxy_ports(d)
            ready, failed, _ = xm.prepare_proxies(d, ports, {'px1', 'px3'}, use_tproxy=False)
            self.assertEqual(ready, {'px1', 'px3'})
            self.assertEqual(failed, set())
            started.clear()
            stopped.clear()

            # Thiết bị A chuyển từ px1 -> px2; Thiết bị B vẫn dùng px3
            d['rules']['AA:AA:AA:AA:AA:01']['proxy_id'] = 'px2'
            save_proxy_data(d)
            ready2, failed2, _ = xm.prepare_proxies(d, ports, {'px2', 'px3'}, use_tproxy=False)
            self.assertEqual(ready2, {'px2', 'px3'})
            # CHỈ start px2, KHÔNG start lại px3!
            self.assertEqual(started, ['px2'])

            xm.cleanup_unused_proxies({'px2', 'px3'})
            # CHỈ stop px1, KHÔNG stop px3!
            self.assertEqual(stopped, ['px1'])
            self.assertIn('px3', xm._INSTANCES)

    def test_03_switching_device_A_only_guards_and_flushes_device_A(self):
        """Khi thiết bị A chuyển từ px1 -> px2:
        - KH_GUARD chỉ khóa MAC của thiết bị A (KHÔNG khóa B hay C).
        - Conntrack chỉ xóa IP của thiết bị A (KHÔNG chạy `conntrack -F`).
        - iptables dùng chuỗi nguyên tử `PROXY_REDIRECT_N` -> `-E`.
        - Mỗi Xray instance có DNS đi qua chính `out_<pid>`.
        """
        from core.store import load_proxy_data, save_proxy_data
        import proxy.engine as eng
        import proxy.firewall as fw
        import proxy.xray_mgr as xm
        import network.system_info as si

        self._seed_data()
        batches = []

        fake_devs = [
            {"mac": "AA:AA:AA:AA:AA:01", "ip": "192.168.1.101", "name": "PhoneA"},
            {"mac": "BB:BB:BB:BB:BB:02", "ip": "192.168.1.102", "name": "PhoneB"},
            {"mac": "CC:CC:CC:CC:CC:03", "ip": "192.168.1.103", "name": "LaptopC"},
        ]

        def fake_start(p, pt, settings, use_tproxy):
            pid = p['id']
            xm._INSTANCES[pid] = {
                "sig": xm._proxy_sig(p, pt, settings, use_tproxy),
                "proc": None,
                "conf": xm.conf_path_for(pid),
                "web": pt['web'],
                "dns": pt['dns'],
                "udp": pt['udp'],
            }
            return True

        with patch.object(fw, 'run_batch', side_effect=lambda cmds: batches.append(list(cmds))), \
             patch.object(si, 'all_seen_devices', return_value=fake_devs), \
             patch.object(si, 'get_leases', return_value=[]), \
             patch.object(si, 'lan_net', return_value=('192.168.1', '192.168.1.1')), \
             patch.object(si, 'has_tproxy', return_value=False), \
             patch.object(si, 'has_ipset', return_value=True), \
             patch.object(si, 'has_ipt_ext', return_value=True), \
             patch('network.wifi.get_virtual_wifis', return_value=[]), \
             patch('shutil.which', return_value='/usr/sbin/conntrack'), \
             patch.object(xm, '_start_instance', side_effect=fake_start), \
             patch.object(xm, '_stop_instance', side_effect=lambda pid: xm._INSTANCES.pop(pid, None)), \
             patch.object(xm, '_is_instance_alive', side_effect=lambda pid: pid in xm._INSTANCES), \
             patch.object(xm, '_find_pids_by_conf', return_value=[]), \
             patch.object(xm, '_find_all_managed_pids', return_value={}):

            # Khởi tạo lần đầu
            eng.apply_all(force=False, include_extra=False)
            batches.clear()

            # Bây giờ chuyển RIÊNG thiết bị A sang px2 qua act_rule!
            res = eng.act_rule({
                "mac": "AA:AA:AA:AA:AA:01",
                "ip": "192.168.1.101",
                "use_proxy": True,
                "proxy_id": "px2",
                "webrtc": False,
            })
            self.assertTrue(res['ok'], res)

            # Batch 0 = guard_on_targeted; Batch 1 = sync_iptables; Batch 2 = guard_off
            self.assertGreaterEqual(len(batches), 3)
            guard_cmds = '\n'.join(batches[0])
            ipt_cmds = '\n'.join(batches[1])

            # 1. KH_GUARD chỉ khóa thiết bị A, KHÔNG có thiết bị B hay C!
            self.assertIn('AA:AA:AA:AA:AA:01', guard_cmds)
            self.assertNotIn('BB:BB:BB:BB:BB:02', guard_cmds)
            self.assertNotIn('CC:CC:CC:CC:CC:03', guard_cmds)

            # 2. KHÔNG chạy `conntrack -F`, chỉ xả conntrack của thiết bị A!
            self.assertNotIn('conntrack -F', ipt_cmds)
            self.assertIn('conntrack -D -s 192.168.1.101', ipt_cmds)
            self.assertNotIn('conntrack -D -s 192.168.1.102', ipt_cmds)
            self.assertNotIn('conntrack -D -s 192.168.1.103', ipt_cmds)

            # 3. Dùng hoán đổi chuỗi nguyên tử (0ms gap)
            self.assertIn('PROXY_REDIRECT_N', ipt_cmds)
            self.assertIn('-E PROXY_REDIRECT_N PROXY_REDIRECT', ipt_cmds)

            # 4. Kill-switch chặn TCP rò rỉ trong FORWARD cho cả A và B, KHÔNG chặn C (Mạng gốc)
            self.assertIn('-A PROXY_QUIC_BLOCK_N -m mac --mac-source AA:AA:AA:AA:AA:01 -p tcp -j REJECT', ipt_cmds)
            self.assertIn('-A PROXY_QUIC_BLOCK_N -m mac --mac-source BB:BB:BB:BB:BB:02 -p tcp -j REJECT', ipt_cmds)
            self.assertNotIn('CC:CC:CC:CC:CC:03 -p tcp -j REJECT', ipt_cmds)

            # 5. Kiểm tra cấu hình Xray của từng proxy: DNS đi đúng qua out_<pid> riêng
            d = load_proxy_data()
            p2 = next(x for x in d['proxies'] if x['id'] == 'px2')
            conf2 = xm.build_proxy_config(p2, {'web': 10002, 'dns': 10003, 'udp': 20001}, d['settings'], False)
            port53_rules = [r for r in conf2['routing']['rules'] if r.get('port') == 53]
            self.assertEqual(len(port53_rules), 1)
            self.assertEqual(port53_rules[0]['outboundTag'], 'out_px2')

    def test_04_fail_closed_when_proxy_fails_or_deleted(self):
        """Nếu proxy của thiết bị A bị lỗi khởi động hoặc bị xóa ->
        Thiết bị A bị KHÓA AN TOÀN (Fail-Closed: DROP WAN, BLOCK DNS, SERVFAIL, BLOCK IPv6),
        KHÔNG BAO GIỜ lộ IP gốc, trong khi thiết bị B vẫn chạy bình thường!
        """
        import proxy.dns_proxy as dp
        import proxy.engine as eng
        import proxy.firewall as fw
        import proxy.xray_mgr as xm
        import network.system_info as si

        self._seed_data()
        batches = []
        fake_devs = [
            {"mac": "AA:AA:AA:AA:AA:01", "ip": "192.168.1.101", "name": "PhoneA"},
            {"mac": "BB:BB:BB:BB:BB:02", "ip": "192.168.1.102", "name": "PhoneB"},
        ]

        # Giả lập px2 khởi động THẤT BẠI, còn px3 vẫn sống
        def fake_start(p, pt, settings, use_tproxy):
            pid = p['id']
            if pid == 'px2':
                return False
            xm._INSTANCES[pid] = {
                "sig": xm._proxy_sig(p, pt, settings, use_tproxy),
                "proc": None,
                "conf": xm.conf_path_for(pid),
                "web": pt['web'],
                "dns": pt['dns'],
                "udp": pt['udp'],
            }
            return True

        with patch.object(fw, 'run_batch', side_effect=lambda cmds: batches.append(list(cmds))), \
             patch.object(si, 'all_seen_devices', return_value=fake_devs), \
             patch.object(si, 'get_leases', return_value=[]), \
             patch.object(si, 'lan_net', return_value=('192.168.1', '192.168.1.1')), \
             patch.object(si, 'has_tproxy', return_value=False), \
             patch.object(si, 'has_ipset', return_value=False), \
             patch.object(si, 'has_ipt_ext', return_value=True), \
             patch('network.wifi.get_virtual_wifis', return_value=[]), \
             patch.object(xm, '_start_instance', side_effect=fake_start), \
             patch.object(xm, '_stop_instance', side_effect=lambda pid: xm._INSTANCES.pop(pid, None)), \
             patch.object(xm, '_is_instance_alive', side_effect=lambda pid: pid in xm._INSTANCES), \
             patch.object(xm, '_find_pids_by_conf', return_value=[]), \
             patch.object(xm, '_find_all_managed_pids', return_value={}):

            res = eng.act_rule({
                "mac": "AA:AA:AA:AA:AA:01",
                "ip": "192.168.1.101",
                "use_proxy": True,
                "proxy_id": "px2",
                "webrtc": False,
            })
            # Phải báo lỗi rõ ràng vì px2 không lên được
            self.assertFalse(res['ok'])
            self.assertIn('Fail-Closed', res['error'])

            ipt_cmds = '\n'.join(batches[1])
            # Thiết bị A bị DROP toàn bộ trong FORWARD + chặn DNS trong INPUT + DNS table = -1 (SERVFAIL)
            self.assertIn('-A PROXY_QUIC_BLOCK_N -m mac --mac-source AA:AA:AA:AA:AA:01 -j DROP', ipt_cmds)
            self.assertIn('-A PROXY_KILL_IN_N -m mac --mac-source AA:AA:AA:AA:AA:01 -p udp --dport 53 -j REJECT', ipt_cmds)
            self.assertEqual(dp.resolve_client_dns_port('192.168.1.101'), -1)

            # Trong khi đó Thiết bị B vẫn hoạt động bình thường trên px3!
            self.assertIn('-A PROXY_REDIRECT_N -m mac --mac-source BB:BB:BB:BB:BB:02 -p tcp -j REDIRECT --to-ports 10004', ipt_cmds)
            self.assertEqual(dp.resolve_client_dns_port('192.168.1.102'), 10005)

            # Kiểm tra thêm: xóa px3 -> thiết bị B giữ use_proxy=True (Fail-Closed), KHÔNG tự mở Mạng gốc!
            batches.clear()
            del_res = eng.act_proxy_del({"id": "px3"})
            self.assertTrue(del_res['ok'])
            self.assertIn('khóa an toàn', del_res['msg'])
            self.assertEqual(dp.resolve_client_dns_port('192.168.1.102'), -1)

    def test_05_dns_fakedns_ttl_clamp_and_selective_invalidation(self):
        """FakeDNS (198.18.x.x) phải bị hạ TTL xuống <= 15s; invalidate_dns_cache chỉ xóa đúng cổng chỉ định."""
        import proxy.dns_proxy as dp

        # Tạo gói DNS response mẫu cho example.com -> 198.18.0.5 với TTL = 600
        qname = b'\x07example\x03com\x00'
        hdr = b'\x12\x34\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00'
        question = qname + b'\x00\x01\x00\x01'
        answer = b'\xc0\x0c\x00\x01\x00\x01' + (600).to_bytes(4, 'big') + b'\x00\x04' + bytes([198, 18, 0, 5])
        pkt = hdr + question + answer

        clamped, is_fake = dp.clamp_fakedns_ttl(pkt, max_ttl=15)
        self.assertTrue(is_fake)
        ttl_offset = len(hdr) + len(question) + 6
        new_ttl = int.from_bytes(clamped[ttl_offset:ttl_offset + 4], 'big')
        self.assertEqual(new_ttl, 15)

        # Kiểm tra SERVFAIL builder
        sf = dp.build_servfail(b'\xab\xcd\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00' + question)
        self.assertEqual(sf[:2], b'\xab\xcd')
        self.assertEqual(sf[3] & 0x0F, 2)  # RCODE=2 (SERVFAIL)

        # Kiểm tra xóa cache chọn lọc theo cổng proxy
        dp.DNS_CACHE[(10001, b'q1')] = (9999999999, b'r1')
        dp.DNS_CACHE[(10005, b'q2')] = (9999999999, b'r2')
        dp.invalidate_dns_cache({10001})
        self.assertNotIn((10001, b'q1'), dp.DNS_CACHE)
        self.assertIn((10005, b'q2'), dp.DNS_CACHE)

    def test_06_rotation_scope_all_bug_fixed(self):
        """Sửa lỗi cũ: rotate_apply với glob=True & rotate_scope='all' nay xoay đúng cả thiết bị trong rules."""
        from core.store import load_proxy_data
        from proxy.rotation import rotate_apply

        self._seed_data()
        d = load_proxy_data()
        n, msg, c_macs, c_ips, c_subs, c_glob = rotate_apply(d, dead=None, macs=None, glob=True)
        self.assertGreater(n, 0)
        self.assertIn('AA:AA:AA:AA:AA:01', c_macs)
        self.assertIn('BB:BB:BB:BB:BB:02', c_macs)
        self.assertNotEqual(d['rules']['AA:AA:AA:AA:AA:01']['proxy_id'], 'px1')

    def test_07_flask_app_routes_and_static_assets(self):
        """Kiểm tra Flask app khởi tạo sạch, phục vụ templates/index.html và toàn bộ CSS/JS tách nhỏ."""
        import app as main_app
        from web.actions import ACTIONS

        client = main_app.app.test_client()
        with client.get('/') as r:
            self.assertEqual(r.status_code, 200)
            body = r.data.decode('utf-8')
            self.assertIn('/static/css/main.css', body)
            self.assertIn('/static/js/core.js', body)
            self.assertIn('/static/js/views_clients.js', body)

        for asset in (
            '/static/css/main.css',
            '/static/js/core.js',
            '/static/js/auth.js',
            '/static/js/views_proxy.js',
            '/static/js/views_clients.js',
            '/static/js/views_wifi.js',
            '/static/js/views_net.js',
            '/static/js/views_lte.js',
            '/static/js/views_sys.js',
        ):
            with client.get(asset) as ar:
                self.assertEqual(ar.status_code, 200, f'Asset missing: {asset}')

        # Kiểm tra /api/me và /api/sec/handshake hoạt động
        me = client.get('/api/me')
        self.assertEqual(me.status_code, 200)
        hs = client.get('/api/sec/handshake')
        self.assertEqual(hs.status_code, 200)
        self.assertTrue(hs.get_json().get('ok'))

        # Kiểm tra đủ tất cả các action cốt lõi đã được đăng ký
        for act in ('rule', 'rule_del', 'proxy_save', 'proxy_del', 'settings', 'vwifi_edit', 'dev_rot_now', 'net_diag', 'egress_probe', 'ts_info', 'upd_status'):
            self.assertIn(act, ACTIONS)

    def test_08_smart_egress_discovers_alive_proxy_beyond_top10_when_wan_down(self):
        """Khi WAN chính mất mạng và 11 proxy đầu đều chết, proxy #12 còn sống:
        - Update (`upd_download`), License (`gsheet_call`), Telegram (`tg_send`) phải TỰ DÒ tới proxy #12 và thành công!
        - Lần gọi sau đi thẳng qua proxy #12 đã nhớ trong EGRESS_STATE, không bị treo chờ WAN chết.
        """
        from core.store import save_proxy_data
        import proxy.smart_egress as se
        import proxy.parser as parser
        import core.license as lic
        import network.usage as usage

        proxies = [
            {"id": f"p{i}", "name": f"Dead-{i}", "type": "socks5", "ip": f"10.0.0.{i}", "port": "1080", "status": "Die", "tcp": -1}
            for i in range(1, 12)
        ]
        proxies.append({"id": "p12", "name": "Alive-VPN-12", "type": "socks5", "ip": "9.9.9.12", "port": "1080", "status": "Die", "tcp": -1})
        save_proxy_data({
            "proxies": proxies,
            "rules": {},
            "wifi_proxies": {},
            "blocked": [],
            "forwards": [],
            "subs": [],
            "settings": {"tg_on": True, "tg_token": "123456:ABCDEFGHIJKLMNOPQRSTUVWX", "tg_chat": "123456"},
            "devices": {},
            "known": {},
            "known_seeded": True,
            "vsched": {},
        })

        # Reset EGRESS_STATE với trạng thái WAN chính đang mất mạng
        se.EGRESS_STATE.update(wan_ok=False, wan_t=9999999999, wan_ms=-1, proxy_id='', proxy_name='', via='Trực tiếp')

        def fake_tcp(ip, port, to=3):
            return 35 if ip == '9.9.9.12' else -1

        def fake_curl(url, method='GET', body_bytes=None, headers=None, proxy_args=None, timeout=15, min_size=0, max_size=20000000):
            # Direct (proxy_args=None) luôn thất bại vì WAN chính mất mạng
            if not proxy_args:
                return False, 0, b'', '', 'WAN down'
            if any('9.9.9.12' in a for a in proxy_args):
                if 'telegram.org' in url:
                    return True, 200, b'{"ok":true}', '', ''
                if 'script.google.com' in url:
                    return True, 200, b'{"status":"ok","license":"1"}', '', ''
                return True, 200, b'DATA_OK_FROM_P12', 'Date: Wed, 23 Dec 2026 11:00:00 GMT\r\n', ''
            return False, 0, b'', '', 'Proxy dead'

        with patch.object(parser, 'tcp_ping', side_effect=fake_tcp), \
             patch.object(se, '_exec_curl_request', side_effect=fake_curl), \
             patch('shutil.which', return_value='/usr/bin/curl'):

            # 1. smart_fetch (dùng cho Update & Link Sub) tìm ra p12 dù p12 nằm ở vị trí #12 và từng bị đánh dấu Die!
            data, via = se.smart_fetch('https://api.github.com/repos/test/contents/app.py')
            self.assertEqual(data, b'DATA_OK_FROM_P12')
            self.assertIn('Alive-VPN-12', via)
            self.assertEqual(se.EGRESS_STATE['proxy_id'], 'p12')

            # 2. gsheet_call (Bản quyền / License) đi thẳng qua p12
            r = lic.gsheet_call('check', 'admin', '0912345678')
            self.assertEqual(r, {"status": "ok", "license": "1"})
            self.assertIn('Alive-VPN-12', lic.LIC_ROUTE['name'])

            # 3. tg_send (Telegram) đi thẳng qua p12
            ok_tg = usage.tg_send('Test alert')
            self.assertTrue(ok_tg)

    def test_09_check_proxy_multi_endpoint_and_relay_when_wan_down(self):
        """Check Proxy:
        - Nếu ip-api.com lỗi -> tự chuyển sang ipwho.is và vẫn trả về Live.
        - Nếu WAN chính mất mạng & không nối trực tiếp tới Proxy B được -> tự dò VPN A sống và test xuyên qua relay (dialerProxy)!
        """
        import proxy.smart_egress as se
        import proxy.parser as parser

        self._seed_data()
        se.EGRESS_STATE.update(wan_ok=False, wan_t=9999999999, wan_ms=-1, proxy_id='', proxy_name='', via='Trực tiếp')

        p_target = {"id": "px2", "name": "SG-2", "type": "socks5", "ip": "2.2.2.2", "port": "1080"}
        p_relay = {"id": "px1", "name": "US-1", "type": "vless", "ip": "1.1.1.1", "port": "443", "uuid": "11111111-1111-1111-1111-111111111111"}

        # Trường hợp 1: ip-api.com trả rỗng, ipwho.is trả JSON hợp lệ -> vẫn Live!
        def fake_run_fallback(cmd, timeout=10):
            url = cmd[-1]
            if 'ip-api.com/json/' in url:
                return ''
            if 'ipwho.is' in url:
                return json.dumps({"success": True, "ip": "5.6.7.8", "country": "Singapore"})
            return '{}'

        with patch.object(parser, 'proxy_session', return_value=(['-x', 'socks5h://2.2.2.2:1080'], lambda: None)), \
             patch.object(se, 'run', side_effect=fake_run_fallback):
            res1 = se.check_proxy_multi_endpoint(p_target)
            self.assertTrue(res1['ok'])
            self.assertEqual(res1['ip_out'], '5.6.7.8')
            self.assertEqual(res1['country'], 'Singapore')
            self.assertEqual(res1['via_relay'], '')

        # Trường hợp 2: WAN mất mạng, nối trực tiếp tới px2 thất bại -> tự relay qua px1 (dialerProxy)!
        def fake_probe_args(args):
            if any('127.0.0.1:39999' in a for a in args):
                return {"ip": "22.33.44.55", "country": "Singapore"}, 120, "22.33.44.1", "Singapore"
            return {}, 0, '', ''

        with patch.object(parser, 'proxy_session', return_value=(['-x', 'socks5h://2.2.2.2:1080'], lambda: None)), \
             patch.object(se, '_probe_ip_over_curl_args', side_effect=fake_probe_args), \
             patch.object(se, 'discover_alive_proxies', return_value=[p_relay]), \
             patch.object(se, '_proxy_session_via_relay', return_value=(['-x', 'http://127.0.0.1:39999'], lambda: None)), \
             patch('shutil.which', return_value='/usr/bin/xray'):
            res2 = se.check_proxy_multi_endpoint(p_target)
            self.assertTrue(res2['ok'])
            self.assertEqual(res2['ip_out'], '22.33.44.55')
            self.assertEqual(res2['via_relay'], 'US-1')

    def test_10_time_sync_and_tailscale_and_egress_probe(self):
        """Kiểm tra đồng bộ giờ qua Proxy khi mất mạng và act_egress_probe / act_net_diag."""
        import proxy.smart_egress as se
        import system.maintenance as maint
        import network.tailscale as ts

        self._seed_data()
        se.EGRESS_STATE.update(wan_ok=False, wan_t=9999999999, wan_ms=-1, proxy_id='', proxy_name='', via='Trực tiếp')

        # 1. Đồng bộ giờ từ HTTP Date header qua Proxy/VPN
        date_cmds = []
        with patch.object(se, 'smart_fetch', return_value=(b'', 'Proxy/VPN: US-1', 'HTTP/1.1 204 No Content\r\nDate: Wed, 23 Dec 2026 12:34:56 GMT\r\n')), \
             patch.object(se, 'run', side_effect=lambda cmd, to=8: date_cmds.append(cmd) or ''):
            ok, via = se.smart_sync_time(force=True)
            self.assertTrue(ok)
            self.assertEqual(via, 'Proxy/VPN: US-1')
            self.assertTrue(any('2026-12-23 12:34:56' in ' '.join(c) for c in date_cmds))

        # 2. act_egress_probe tự tìm proxy sống & chuyển Tailscale qua Proxy khi WAN chết
        winner_px = {"id": "px1", "name": "US-1", "type": "socks5", "ip": "1.1.1.1", "port": "1080"}
        ts.TS_STATE['via'] = 'direct'
        with patch.object(se, 'wan_direct_healthy', return_value=False), \
             patch.object(se, 'probe_best_egress_proxy', return_value=(winner_px, [winner_px], [{"id": "px1", "name": "US-1", "ok": True, "ms": 80}])), \
             patch.object(se, 'smart_sync_time', return_value=(False, '')), \
             patch.object(ts, 'ts_bin', return_value='/usr/sbin/tailscale'), \
             patch.object(ts, 'ts_switch', return_value=True) as mock_ts_sw:
            r = maint.act_egress_probe({})
            self.assertTrue(r['ok'])
            self.assertEqual(r['winner'], 'US-1')
            self.assertIn('Tailscale', r['msg'])
            mock_ts_sw.assert_called_once()

    def test_11_lte_missing_driver_detection(self):
        """Tự nhận diện Card 4G (Quectel EC25 + Huawei CD-ROM + M.2 PCIe) và lập đúng danh sách driver còn thiếu."""
        import network.lte as lte

        scan_mock = {
            "usb": True,
            "devices": [
                {
                    "bus": "1-1", "vid": "2c7c", "pid": "0125", "vendor": "Quectel",
                    "prod": "EC25-E", "hint": lte.USB_PROFILES['2c7c:0125'][0],
                    "rec_group": "qmi", "drivers": [], "modem": True,
                    "pcie": False, "cdrom": False, "nodriver": True,
                },
                {
                    "bus": "1-2", "vid": "12d1", "pid": "1f01", "vendor": "Huawei",
                    "prod": "Mass Storage", "hint": lte.USB_PROFILES['12d1:1f01'][0],
                    "rec_group": "rndis", "drivers": ["usb-storage"], "modem": True,
                    "pcie": False, "cdrom": True, "nodriver": False,
                },
                {
                    "bus": "PCI:0000:01:00.0", "vid": "17cb", "pid": "0306", "vendor": "Qualcomm",
                    "prod": "Card M.2/PCIe", "hint": "PCIe",
                    "rec_group": "pcie", "drivers": [], "modem": True,
                    "pcie": True, "cdrom": False, "nodriver": True,
                },
            ],
            "wdm": [],
        }

        missing, reasons, conflicts, conflict_reasons = lte.detect_missing_drivers(scan_mock, inst_pkgs={'kmod-usb-core'})
        for expected in (
            'kmod-usb-net-qmi-wwan', 'uqmi', 'kmod-usb-serial-option', 'sms-tool',
            'usb-modeswitch', 'kmod-usb-net-rndis', 'kmod-mhi-bus', 'kmod-wwan',
        ):
            self.assertIn(expected, missing)
        self.assertEqual(len(missing), len(reasons))
        self.assertEqual(conflicts, [])
        self.assertEqual(conflict_reasons, [])

    def test_12_lte_modem_imei_signal_sms_ucs2_and_ussd(self):
        """Kiểm tra đọc IMEI, IMSI, ICCID, mức sóng RSRP/Band/Nhiệt độ, đọc SMS tiếng Việt UCS2, USSD & AT."""
        import network.lte_modem as lm
        from web.actions import ACTIONS

        for act in ('lte_sms_list', 'lte_sms_send', 'lte_sms_del', 'lte_ussd', 'lte_rotate_ip', 'lte_modem_reboot', 'lte_netmode', 'lte_at'):
            self.assertIn(act, ACTIONS)

        vn_text = "Tài khoản chính 125.000đ"
        vn_hex = lm.encode_ucs2(vn_text)
        sender_hex = lm.encode_ucs2("Viettel")

        def fake_at(port, cmd, timeout=2.5, wait_prompt=None):
            c = cmd.strip().upper()
            if c == 'AT+CGMI':
                return 'Quectel\r\nOK'
            if c == 'AT+CGMM':
                return 'EC25-E\r\nOK'
            if c == 'AT+CGMR':
                return 'EC25EFAR06A08M4G\r\nOK'
            if c == 'AT+CGSN':
                return '861234050123456\r\nOK'
            if c == 'AT+CIMI':
                return '452040987654321\r\nOK'
            if c == 'AT+QCCID':
                return '+QCCID: 89840480001234567890\r\nOK'
            if c == 'AT+CNUM':
                return '+CNUM: "","+84987654321",145\r\nOK'
            if c == 'AT+CPIN?':
                return '+CPIN: READY\r\nOK'
            if c == 'AT+COPS?':
                return '+COPS: 0,0,"Viettel",7\r\nOK'
            if c == 'AT+CSQ':
                return '+CSQ: 26,99\r\nOK'
            if c == 'AT+QENG="SERVINGCELL"':
                return '+QENG: "servingcell","NOCONN","LTE","FDD",452,04,1A2B3C,123,1850,3,5,5,1234,-85,-9,-58,15\r\nOK'
            if c == 'AT+QTEMP':
                return '+QTEMP: 39,38,37\r\nOK'
            if c == 'AT+CMGL="ALL"':
                return f'+CMGL: 1,"REC UNREAD","{sender_hex}","","26/12/23,18:30:00+28"\r\n{vn_hex}\r\nOK'
            if c.startswith('AT+CUSD=1,'):
                return f'+CUSD: 0,"{vn_hex}",72\r\nOK'
            if c.startswith('AT+QNWPREFCFG'):
                return 'OK'
            return 'OK'

        with patch.object(lm, 'find_at_port', return_value='/dev/ttyUSB2'), \
             patch.object(lm, 'at_send', side_effect=fake_at), \
             patch('shutil.which', return_value=None):
            info = lm.modem_full_info(proto='qmi', dev='/dev/cdc-wdm0')
            self.assertEqual(info['manufacturer'], 'Quectel')
            self.assertEqual(info['model'], 'EC25-E')
            self.assertEqual(info['imei'], '861234050123456')
            self.assertEqual(info['imsi'], '452040987654321')
            self.assertEqual(info['iccid'], '89840480001234567890')
            self.assertEqual(info['msisdn'], '+84987654321')
            self.assertEqual(info['operator'], 'Viettel')
            self.assertEqual(info['net_type'], '4G LTE')
            self.assertEqual(info['band'], 'B3')
            self.assertEqual(info['rsrp'], -85)
            self.assertEqual(info['rsrq'], -9)
            self.assertEqual(info['sinr'], 15)
            self.assertEqual(info['bars'], 4)
            self.assertEqual(info['temp'], '39°C')

            sms_res = lm.sms_list()
            self.assertTrue(sms_res['ok'])
            self.assertEqual(len(sms_res['messages']), 1)
            self.assertEqual(sms_res['messages'][0]['sender'], 'Viettel')
            self.assertEqual(sms_res['messages'][0]['text'], vn_text)
            self.assertTrue(sms_res['messages'][0]['unread'])

            ussd_res = lm.ussd_send('*101#')
            self.assertTrue(ussd_res['ok'])
            self.assertEqual(ussd_res['out'], vn_text)

            nm_res = lm.modem_set_netmode('4g')
            self.assertTrue(nm_res['ok'])

            # Chặn lệnh AT không hợp lệ
            bad_at = lm.modem_at_raw('rm -rf /')
            self.assertFalse(bad_at['ok'])

    def test_13_curl_post_no_dash_x_and_core_js_load_guard(self):
        """Regression test:
        - _exec_curl_request KHÔNG được truyền `-X POST` kèm `-L` (gây 405 trên Google Apps Script redirect).
        - static/js/core.js phải kiểm tra `typeof drawAll === 'function'` trước khi gọi ở top-level setTheme().
        """
        import pathlib
        import proxy.smart_egress as se

        seen_cmds = []

        def fake_run(cmd, timeout=10):
            seen_cmds.append(list(cmd))
            # Ghi body giả vào file -o
            if '-o' in cmd:
                out_f = cmd[cmd.index('-o') + 1]
                with open(out_f, 'wb') as f:
                    f.write(b'{"status":"ok","license":"1"}')
            return '200'

        with patch.object(se, 'run', side_effect=fake_run):
            ok, code, data, _, _ = se._exec_curl_request(
                'https://script.google.com/macros/s/test/exec',
                method='POST',
                body_bytes=b'{"action":"register"}',
                headers={'Content-Type': 'application/json'},
            )
            self.assertTrue(ok)
            self.assertEqual(code, 200)
            self.assertEqual(len(seen_cmds), 1)
            self.assertNotIn('-X', seen_cmds[0])
            self.assertIn('--data-binary', seen_cmds[0])

        core_txt = pathlib.Path(ROOT, 'static', 'js', 'core.js').read_text(encoding='utf-8')
        self.assertIn("typeof drawAll === 'function'", core_txt)

    def test_14_no_auto_wipe_on_attack_threshold(self):
        """Đảm bảo ATTACK_AUTO_RESET mặc định TẮT để router KHÔNG bao giờ tự chạy firstboot xóa cấu hình."""
        import core.security as sec

        self.assertFalse(sec.ATTACK_AUTO_RESET)
        with patch.object(sec, 'send_alert', return_value=True) as mock_alert, \
             patch.object(sec, 'spawn_reset') as mock_reset:
            sec.attack_reset('scan', 'test')
            mock_alert.assert_called_once()
            mock_reset.assert_not_called()

    def test_15_crash_safe_store_recovers_from_bak_on_power_loss(self):
        """Nếu mất điện đột ngột làm proxy_data.json / auth.json bị rỗng 0 byte hoặc hỏng JSON ->
        tự động khôi phục 100% từ file .bak, KHÔNG ghi đè bằng cấu hình trống!
        """
        from core.store import load_auth, load_proxy_data, save_auth, save_proxy_data

        # Ghi 2 lần để đảm bảo .bak được tạo cho cả proxy_data.json và auth.json
        self._seed_data()
        d1 = load_proxy_data()
        save_proxy_data(d1)

        auth_obj = {"user": "khanh", "phone": "0325456250", "salt": "00" * 16, "hash": "ab" * 32, "license": "1", "lic_checked": 1700000000}
        save_auth(auth_obj)
        save_auth(auth_obj)

        # Giả lập mất điện làm hỏng file chính
        with open(self.db_path, 'w') as f:
            f.write('')  # 0 bytes!
        with open(self.auth_path, 'w') as f:
            f.write('{corrupt_json')

        recovered_proxy = load_proxy_data()
        recovered_auth = load_auth()
        self.assertEqual(len(recovered_proxy['proxies']), 3)
        self.assertIn('AA:AA:AA:AA:AA:01', recovered_proxy['rules'])
        self.assertEqual(recovered_auth['user'], 'khanh')
        self.assertEqual(recovered_auth['license'], '1')

    def test_16_boot_stale_clock_does_not_lock_out_web_ui(self):
        """Router OpenWrt không có pin CMOS: sau khi rút điện cắm lại đồng hồ có thể chạy sau `lic_checked`.
        Trong 10 phút đầu sau boot (`uptime < 600`), lic_eval không được khóa cứng người dùng có bản quyền hợp lệ.
        """
        import time as _t
        import core.license as lic

        a = {
            "user": "khanh", "hash": "ab" * 32, "license": "1",
            "lic_checked": int(_t.time()) + 86400,  # đồng hồ router đang chậm 1 ngày so với lần xác minh trước
        }
        st = lic.lic_eval(a)
        self.assertTrue(st['ok'])
        self.assertTrue(st.get('clock_unsynced'))

    def test_17_dw5821e_conflict_eko_feed_and_dash_lte_cache(self):
        """Kiểm tra:
        - Dell DW5821e (413c:81d7) + usb-modeswitch đang cài -> cảnh báo xung đột, KHÔNG đề xuất cài usb-modeswitch.
        - act_lte_fix_dw5821e gỡ usb-modeswitch & tắt cờ cảnh báo dw5821e_conflict.
        - build_eko_feed_shell chứa kho https://dl.eko.one.pl/openwrt-21.02/packages & hàm install_eko_ipk.
        - LTE_DASH_CACHE cập nhật sóng 4G + SMS chưa đọc để trả ra /api/state và /api/realtime.
        """
        import network.lte as lte
        from web.actions import ACTIONS

        self.assertIn('lte_fix_dw5821e', ACTIONS)

        dw_scan = {
            "usb": True,
            "devices": [{
                "bus": "2-1", "vid": "413c", "pid": "81d7", "vendor": "Dell (DW58xx)",
                "prod": "DW5821e Snapdragon X20 LTE", "hint": lte.USB_PROFILES['413c:81d7'][0],
                "rec_group": "mbim", "drivers": [], "modem": True,
                "pcie": False, "cdrom": True, "nodriver": True,
            }],
            "wdm": [],
        }

        missing, _, conflicts, conflict_reasons = lte.detect_missing_drivers(
            dw_scan, inst_pkgs={'kmod-usb-core', 'usb-modeswitch'},
        )
        self.assertEqual(conflicts, ['usb-modeswitch'])
        self.assertEqual(len(conflict_reasons), 1)
        self.assertIn('DW5821e', conflict_reasons[0]['why'])
        self.assertNotIn('usb-modeswitch', missing)
        self.assertIn('kmod-usb-net-cdc-mbim', missing)
        self.assertIn('sms-tool', missing)

        # Kiểm tra shell eko.one.pl
        eko_sh = lte.build_eko_feed_shell()
        self.assertIn('https://dl.eko.one.pl/openwrt-21.02/packages', eko_sh)
        self.assertIn('install_eko_ipk', eko_sh)
        self.assertIn('/etc/opkg/customfeeds.conf', eko_sh)

        # Kiểm tra gỡ xung đột DW5821e
        ran = []
        lte.LTE_DASH_CACHE['dw5821e_conflict'] = True
        with patch.object(lte, 'run_cmd', side_effect=lambda c: ran.append(c) or 'Removing usb-modeswitch'), \
             patch.object(lte, 'later'), \
             patch('shutil.which', return_value=None):
            res = lte.act_lte_fix_dw5821e({})
            self.assertTrue(res['ok'])
            self.assertFalse(lte.LTE_DASH_CACHE['dw5821e_conflict'])
            self.assertTrue(any('opkg remove usb-modeswitch' in c for c in ran))

        # Kiểm tra cache sóng 4G & thông báo SMS cho Trang chủ / Topbar
        lte._update_dash_from_status({
            "configured": True, "up": True, "ip": "10.88.12.45",
            "modem": {
                "manufacturer": "Dell", "model": "DW5821e", "imei": "861234050123456",
                "operator": "Viettel", "net_type": "4G LTE", "band": "B3",
                "rsrp": -82, "sinr": 18, "rssi": -55, "bars": 4,
            },
        })
        lte._update_dash_from_sms({
            "ok": True,
            "messages": [
                {"index": "1", "sender": "Viettel", "time": "23/12 20:10", "text": "Tài khoản còn 150.000đ", "unread": True},
                {"index": "2", "sender": "191", "time": "23/12 18:00", "text": "Đăng ký gói cước thành công", "unread": False},
            ],
        })
        cache = lte.get_lte_dash_cache()
        self.assertTrue(cache['present'])
        self.assertEqual(cache['operator'], 'Viettel')
        self.assertEqual(cache['rsrp'], -82)
        self.assertEqual(cache['bars'], 4)
        self.assertEqual(cache['sms_total'], 2)
        self.assertEqual(cache['sms_unread'], 1)
        self.assertEqual(cache['sms_latest']['sender'], 'Viettel')

    def test_18_mbim_no_umbim_kill_wwan4_and_strict_sms_send(self):
        """Regression test cho lỗi thực tế trên Dell DW5821e / OpenWrt:
        1. `modem_full_info(proto='mbim')` TUYỆT ĐỐI KHÔNG gọi `umbim` khi có cổng AT hoặc wwan đang up/pending (tránh gửi MBIM_CLOSE làm ngắt 4G mỗi 25s).
        2. `wwan_merged_status()` hợp nhất IPv4/GW/DNS từ sub-interface `wwan_4` của MBIM/QMI.
        3. `sms_send()` KHÔNG BAO GIỜ báo thành công giả khi `sms_tool` trả rỗng hoặc lỗi; kiểm tra thật exit code & `+CMGS:`.
        4. `act_lte_save()` chặn cấu hình nhầm `dhcp` lên giao diện `cdc_mbim` (`wwan0`), đặt `dhcp=0` cho MBIM và bỏ `auth=none`.
        5. `modem_diagnose()` phát hiện CFUN≠1, bộ nhớ SIM đầy, CNMI=2,2 không lưu SMS mới, thiếu SMSC.
        """
        import subprocess
        import network.lte as lte
        import network.lte_modem as lm
        import network.system_info as si
        from web.actions import ACTIONS

        self.assertIn('lte_diag', ACTIONS)
        self.assertIn('lte_fix_conn', ACTIONS)

        # 1. KHÔNG gọi `umbim` khi proto='mbim' đang up hoặc có cổng AT
        with patch.object(lm, 'find_at_port', return_value='/dev/ttyUSB2'), \
             patch.object(lm, 'at_send', return_value='OK'), \
             patch.object(lm, 'run') as mock_run, \
             patch('shutil.which', return_value='/sbin/umbim'), \
             patch('os.path.exists', return_value=True):
            lm.modem_full_info(proto='mbim', dev='/dev/cdc-wdm0', wwan_up=True)
            mock_run.assert_not_called()

        # 2. wwan_merged_status() lấy được IP/GW/DNS từ wwan_4
        def fake_wan_info(name):
            if name == 'wwan':
                return {"up": True, "l3_device": "wwan0"}
            if name == 'wwan_4':
                return {
                    "up": True, "l3_device": "wwan0",
                    "ipv4-address": [{"address": "10.66.77.88", "mask": 30}],
                    "route": [{"target": "0.0.0.0", "nexthop": "10.66.77.89"}],
                    "dns-server": ["1.1.1.1"],
                }
            return {}

        with patch.object(si, 'wan_info', side_effect=fake_wan_info):
            merged = si.wwan_merged_status()
            self.assertEqual(merged['ipv4-address'][0]['address'], '10.66.77.88')
            self.assertEqual(si._gw_of(merged), '10.66.77.89')
            self.assertEqual(merged['dns-server'], ['1.1.1.1'])

        # 3. sms_send() KHÔNG báo thành công giả khi sms_tool trả rỗng hoặc lỗi!
        fake_fail = subprocess.CompletedProcess(args=['sms_tool'], returncode=1, stdout='', stderr='Failed')
        with patch.object(lm, 'find_at_port', return_value='/dev/ttyUSB2'), \
             patch.object(lm, 'at_send', side_effect=lambda p, c, to=2.5: '+CSCA: "+84980200030",145\r\nOK' if 'CSCA' in c else 'OK'), \
             patch('shutil.which', return_value='/usr/bin/sms_tool'), \
             patch('subprocess.run', return_value=fake_fail), \
             patch('os.open', side_effect=OSError('serial busy')):
            res = lm.sms_send('0987654321', 'Test SMS')
            self.assertFalse(res['ok'])

        # 3b. Khi sms_tool trả rc=0 và có "SMS sent succesfully: 12" -> thành công thật!
        fake_ok = subprocess.CompletedProcess(args=['sms_tool'], returncode=0, stdout='SMS sent succesfully: 12\n', stderr='')
        with patch.object(lm, 'find_at_port', return_value='/dev/ttyUSB2'), \
             patch.object(lm, 'at_send', return_value='+CSCA: "+84980200030",145\r\nOK'), \
             patch('shutil.which', return_value='/usr/bin/sms_tool'), \
             patch('subprocess.run', return_value=fake_ok):
            res_ok = lm.sms_send('0987654321', 'Test SMS')
            self.assertTrue(res_ok['ok'])

        # 4. act_lte_save() chặn dhcp nhầm trên giao diện cdc_mbim, đặt dhcp=0 cho mbim & bỏ auth=none
        with patch.object(lte, '_drv', return_value='cdc_mbim'), \
             patch.object(lte, 'uci', return_value=''):
            bad_res = lte.act_lte_save({"mode": "dhcp", "device": "wwan0", "apn": "v-internet"})
            self.assertFalse(bad_res['ok'])
            self.assertIn('MBIM', bad_res['error'])

        uci_calls = []
        with patch.object(lte, 'uci', side_effect=lambda *a: uci_calls.append(a) or ''), \
             patch.object(lte, 'fw_add_wwan', return_value=True), \
             patch.object(lte, 'lte_save_cfg'), \
             patch.object(lte, 'later'), \
             patch.object(lte, 'reapply_later'), \
             patch.object(lte, 'find_at_port', return_value=''):
            ok_res = lte.act_lte_save({"mode": "mbim", "device": "/dev/cdc-wdm0", "apn": "v-internet", "auth": "none", "pdptype": "ipv4", "role": "primary"})
            self.assertTrue(ok_res['ok'])
            self.assertIn(('set', 'network.wwan.dhcp=0'), uci_calls)
            self.assertNotIn(('set', 'network.wwan.auth=none'), uci_calls)

        # 5. modem_diagnose() phát hiện đủ lỗi CFUN=4, bộ nhớ SIM đầy, CNMI=2,2, thiếu SMSC
        def fake_diag_at(port, cmd, timeout=1.5):
            if 'CFUN' in cmd: return '+CFUN: 4\r\nOK'
            if 'CPIN' in cmd: return '+CPIN: READY\r\nOK'
            if 'CREG' in cmd and 'CEREG' not in cmd: return '+CREG: 0,2\r\nOK'
            if 'CEREG' in cmd: return '+CEREG: 0,1\r\nOK'
            if 'CGATT' in cmd: return '+CGATT: 0\r\nOK'
            if 'CSCA' in cmd: return '+CSCA: "",145\r\nOK'
            if 'CPMS' in cmd: return '+CPMS: "SM",20,20,"SM",20,20,"SM",20,20\r\nOK'
            if 'CNMI' in cmd: return '+CNMI: 2,2,0,0,0\r\nOK'
            return 'OK'

        with patch.object(lm, 'find_at_port', return_value='/dev/ttyUSB2'), \
             patch.object(lm, 'at_send', side_effect=fake_diag_at), \
             patch.object(lm, 'run_cmd', return_value=''):
            dg = lm.modem_diagnose(proto='mbim', dev='/dev/cdc-wdm0', apn='v-internet')
            self.assertTrue(dg['ok'])
            joined = ' '.join(dg['issues'])
            self.assertIn('CFUN=4', joined)
            self.assertIn('ĐẦY', joined)
            self.assertIn('SMSC', joined)
            self.assertIn('CNMI', joined)

    def test_19_patch_openwrt_mbim_pin2_dw5821e(self):
        """Vá tự động lỗi kinh điển OpenWrt + Dell DW5821e: `required pin: 3 - pin2` trong /lib/netifd/proto/mbim.sh."""
        import network.lte as lte

        sample_mbim = """#!/bin/sh
\techo "mbim[$$]" "Checking pin"
\tumbim $DBG -n -t $tid -d $device pinstate || {
\t\techo "mbim[$$]" "PIN required"
\t\tproto_notify_error "$interface" PIN_FAILED
\t\tproto_block_restart "$interface"
\t\treturn 1
\t}
\ttid=$((tid + 1))
"""
        mbim_path = os.path.join(self.tmp.name, 'mbim.sh')
        with open(mbim_path, 'w', encoding='utf-8') as f:
            f.write(sample_mbim)

        # Lần 1: vá thành công & tạo file backup .orig
        patched, msg = lte.patch_openwrt_mbim_pin2(mbim_path)
        self.assertTrue(patched, msg)
        self.assertTrue(os.path.exists(mbim_path + '.orig'))
        with open(mbim_path, encoding='utf-8') as f:
            out = f.read()
        self.assertIn('KHANH_DW5821E_PIN2_FIX', out)
        self.assertIn('grep -qi "pin2"', out)
        self.assertIn('"$_kh_prc" -eq 3', out)
        self.assertIn('PIN required', out)

        # Lần 2: idempotent (không vá lặp lại)
        patched2, _ = lte.patch_openwrt_mbim_pin2(mbim_path)
        self.assertFalse(patched2)

    def test_20_lte_conn_log_and_error_explanations(self):
        """Kiểm tra phân tích log lỗi kết nối 4G (`lte_conn_log` / `_analyze_lte_conn_log`) in đúng lý do tiếng Việt."""
        import network.lte as lte
        from web.actions import ACTIONS

        self.assertIn('lte_conn_log', ACTIONS)

        failed1, reason1 = lte._analyze_lte_conn_log(
            'mbim[11654] Checking pin\nrequired pin: 3 - pin2\nmbim[11654] PIN required\nmbim bringup failed',
            [], proto='mbim', dev='',
        )
        self.assertTrue(failed1)
        self.assertIn('PIN2', reason1)
        self.assertIn('DW5821e', reason1)

        failed2, reason2 = lte._analyze_lte_conn_log(
            'mbim[123]: MBIM_CONNECT_FAILED',
            ['MBIM_CONNECT_FAILED'], proto='mbim', dev='',
        )
        self.assertTrue(failed2)
        self.assertIn('APN', reason2)

        with patch.object(lte, 'wwan_merged_status', return_value={"up": False, "pending": False, "errors": [{"code": "PIN_FAILED"}]}), \
             patch.object(lte, 'uci', side_effect=lambda *a: 'mbim' if a[1].endswith('.proto') else ''), \
             patch.object(lte, 'run_cmd', return_value='required pin: 3 - pin2\nmbim bringup failed'):
            res = lte.act_lte_conn_log({})
            self.assertTrue(res['ok'])
            self.assertFalse(res['up'])
            self.assertTrue(res['failed'])
            self.assertIn('DW5821e', res['reason'])
            self.assertIn('3 - pin2', res['log'])

    def test_21_dw5821e_sms_cemode_smsc_and_storage_fix(self):
        """Sửa lỗi +CMS ERROR: 500 & không nhận SMS trên Dell DW5821e:
        - Phát hiện CEMODE=0 (PS-only / chỉ data) -> tự chuyển sang AT+CEMODE=2 (Combined EPS/IMSI Attach).
        - Tự phát hiện & cài SMSC Viettel (+84980200030) từ IMSI 45204 khi AT+CSCA trống.
        - Không chọn bộ nhớ ME nếu max=0, tự chuyển sang SM có chỗ trống thật.
        """
        import network.lte_modem as lm
        from web.actions import ACTIONS

        self.assertIn('lte_fix_sms', ACTIONS)

        sent_cmds = []

        def fake_at(port, cmd, timeout=1.5):
            sent_cmds.append(cmd)
            if cmd == 'AT+CEMODE?':
                return '+CEMODE: 0\r\nOK'
            if cmd == 'AT+CSCA?':
                return '+CSCA: "",145\r\nOK'
            if cmd == 'AT+CIMI':
                return '452040123456789\r\nOK'
            if cmd == 'AT+CPMS="ME","ME","ME"':
                return '+CPMS: 0,0,0,0,0,0\r\nOK'  # ME max=0!
            if cmd == 'AT+CPMS="SM","SM","SM"':
                return '+CPMS: 5,30,5,30,5,30\r\nOK'  # SM còn 25 chỗ trống!
            if cmd == 'AT+CPMS?':
                return '+CPMS: "SM",5,30,"SM",5,30,"SM",5,30\r\nOK'
            if cmd == 'AT+CREG?':
                return '+CREG: 0,2\r\nOK'
            if cmd == 'AT+CEREG?':
                return '+CEREG: 0,1\r\nOK'
            return 'OK'

        with patch.object(lm, 'find_at_port', return_value='/dev/ttyUSB2'), \
             patch.object(lm, 'at_send', side_effect=fake_at), \
             patch('time.sleep'):
            res = lm.modem_fix_sms(reattach=True)
            self.assertTrue(res['ok'])
            self.assertTrue(res['reattached'])
            self.assertIn('AT+CEMODE=2', sent_cmds)
            self.assertIn('AT+CSCA="+84980200030",145', sent_cmds)
            self.assertIn('AT+CPMS="MT","SM","SM"', sent_cmds)
            self.assertIn('AT+CFUN=0', sent_cmds)
            self.assertIn('AT+CFUN=1', sent_cmds)

    def test_22_no_device_heal_dw5821e_port_rank_and_sms_cgsms_retry(self):
        """Kiểm tra:
        - `_heal_wwan_device('mbim')` tự chuyển từ `/dev/cdc-wdm0` (đã biến mất) sang `/dev/cdc-wdm1` đang tồn tại.
        - `_list_serial_candidates()` ưu tiên `/dev/ttyUSB1` khi phát hiện Dell DW5821e.
        - `sms_send()` khi lần đầu gặp `+CMS ERROR: 500` tự chuyển `AT+CGSMS=1` & định dạng `+84` và gửi thành công!
        """
        import network.lte as lte
        import network.lte_modem as lm

        # 1. Auto-heal NO_DEVICE: /dev/cdc-wdm0 mất -> tự đổi sang /dev/cdc-wdm1
        uci_sets = []
        with patch.object(lte, 'uci', side_effect=lambda *a: '/dev/cdc-wdm0' if a == ('get', 'network.wwan.device') else (uci_sets.append(a) or '')), \
             patch('os.path.exists', side_effect=lambda p: p == '/dev/cdc-wdm1'), \
             patch('glob.glob', return_value=['/dev/cdc-wdm1']), \
             patch.object(lte, '_drv', return_value='cdc_mbim'):
            healed = lte._heal_wwan_device('mbim')
            self.assertEqual(healed, '/dev/cdc-wdm1')
            self.assertIn(('set', 'network.wwan.device=/dev/cdc-wdm1'), uci_sets)

        # 2. DW5821e ưu tiên /dev/ttyUSB1 trước /dev/ttyUSB2
        with patch.object(lm, '_has_dw5821e_usb', return_value=True), \
             patch('glob.glob', side_effect=lambda pat: ['/dev/ttyUSB0', '/dev/ttyUSB1', '/dev/ttyUSB2'] if 'ttyUSB' in pat else []):
            cands = lm._list_serial_candidates()
            self.assertEqual(cands[0], '/dev/ttyUSB1')

        # 3. sms_send gặp 500 ở lần đầu -> tự thử CGSMS=1 + +84 và thành công!
        calls = []

        def fake_cmgs(port, num, txt):
            calls.append(num)
            if num == '+84912345678':
                return True, '42', '+CMGS: 42\r\nOK'
            return False, '', '+CMS ERROR: 500'

        with patch.object(lm, 'find_at_port', return_value='/dev/ttyUSB1'), \
             patch.object(lm, 'at_send', side_effect=lambda p, c, to=1.5: '+CSCA: "+8491020005",145\r\nOK' if 'CSCA' in c else 'OK'), \
             patch('shutil.which', return_value=None), \
             patch.object(lm, '_at_cmgs_once', side_effect=fake_cmgs):
            r = lm.sms_send('0912345678', 'Hello Vina')
            self.assertTrue(r['ok'], r)
            self.assertIn('#42', r['msg'])
            self.assertIn('+84912345678', calls)

    def test_23_ping_and_check_proxy_auto_relay_even_when_wan_up_or_down(self):
        """Kiểm tra nâng cấp tự mò Proxy/VPN sống để ping & test khi mất WAN HOẶC kết nối trực tiếp bị lỗi/chặn:
        1. `tcp_ping_via_http_proxy()` giao tiếp HTTP CONNECT thực qua socket cục bộ (200 -> ms>=0, 502 -> -1).
        2. `tcp_all()` + `act_tcp_all()`: khi px2 lỗi TCP ping trực tiếp -> tự mượn px1 sống làm relay ping px2 & lưu `tcp_via='US-1'`.
        3. `check_proxy_multi_endpoint(px2)`: KỂ CẢ KHI WAN đang sống (`wan_direct_healthy() == True`) nhưng nối trực tiếp tới px2 bị lỗi/chặn ->
           vẫn tự mò px1 sống làm relay (Xray dialerProxy) để kiểm tra px2 thành công!
        """
        import socket
        import threading
        import proxy.engine as eng
        import proxy.parser as parser
        import proxy.smart_egress as se
        from core.store import load_proxy_data

        self._seed_data()

        # 1. Test HTTP CONNECT thực trên socket localhost
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(('127.0.0.1', 0))
        port = srv.getsockname()[1]
        srv.listen(5)

        def _fake_connect_proxy():
            for _ in range(2):
                conn, _ = srv.accept()
                req = conn.recv(1024).decode('ascii', 'ignore')
                if '2.2.2.2:1080' in req:
                    conn.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
                else:
                    conn.sendall(b'HTTP/1.1 502 Bad Gateway\r\n\r\n')
                conn.close()

        t = threading.Thread(target=_fake_connect_proxy, daemon=True)
        t.start()
        try:
            ms_ok = se.tcp_ping_via_http_proxy('2.2.2.2', 1080, '127.0.0.1', port, timeout=2.0)
            ms_bad = se.tcp_ping_via_http_proxy('9.9.9.9', 9999, '127.0.0.1', port, timeout=2.0)
            self.assertGreaterEqual(ms_ok, 0)
            self.assertEqual(ms_bad, -1)
        finally:
            t.join(timeout=2)
            srv.close()

        # 2. tcp_all() & act_tcp_all() tự relay khi px2 lỗi trực tiếp
        def fake_direct_tcp(ip, p, to=3):
            return 22 if ip == '1.1.1.1' else -1

        def fake_relay_batch(failed_items, direct_alive_ids=None, max_relays=4):
            self.assertIn('px1', direct_alive_ids)
            return {'px2': 58, 'px3': -1}, 'US-1'

        with patch.object(parser, 'tcp_ping', side_effect=fake_direct_tcp), \
             patch.object(se, 'tcp_ping_batch_via_relay', side_effect=fake_relay_batch):
            res_act = eng.act_tcp_all({})
            self.assertTrue(res_act['ok'])
            self.assertIn('qua relay US-1', res_act['msg'])
            d = load_proxy_data()
            by_id = {p['id']: p for p in d['proxies']}
            self.assertEqual(by_id['px1']['tcp'], 22)
            self.assertEqual(by_id['px1']['tcp_via'], '')
            self.assertEqual(by_id['px2']['tcp'], 58)
            self.assertEqual(by_id['px2']['tcp_via'], 'US-1')
            self.assertEqual(by_id['px3']['tcp'], -1)

        # 3. check_proxy_multi_endpoint(px2) tự relay KỂ CẢ KHI WAN đang sống (wan_direct_healthy=True) nhưng px2 lỗi trực tiếp!
        p_target = {"id": "px2", "name": "SG-2", "type": "socks5", "ip": "2.2.2.2", "port": "1080"}
        p_relay = {"id": "px1", "name": "US-1", "type": "vless", "ip": "1.1.1.1", "port": "443", "uuid": "11111111-1111-1111-1111-111111111111"}

        def fake_probe_args(args):
            if any('127.0.0.1:38888' in a for a in args):
                return {"ip": "44.55.66.77", "country": "Singapore"}, 95, "44.55.66.1", "Singapore"
            return {}, 0, '', ''

        with patch.object(se, 'wan_direct_healthy', return_value=True), \
             patch.object(parser, 'proxy_session', return_value=(['-x', 'socks5h://2.2.2.2:1080'], lambda: None)), \
             patch.object(se, '_probe_ip_over_curl_args', side_effect=fake_probe_args), \
             patch.object(se, '_ordered_relay_candidates', return_value=[p_relay]), \
             patch.object(se, '_proxy_session_via_relay', return_value=(['-x', 'http://127.0.0.1:38888'], lambda: None)), \
             patch('shutil.which', return_value='/usr/bin/xray'):
            res_chk = se.check_proxy_multi_endpoint(p_target)
            self.assertTrue(res_chk['ok'])
            self.assertEqual(res_chk['ip_out'], '44.55.66.77')
            self.assertEqual(res_chk['via_relay'], 'US-1')

    def test_24_xray_legacy_cmd_compat_tiers_and_relay_chaining(self):
        """Kiểm tra bản sửa lỗi Xray trên OpenWrt 21.02:
        1. Tự nhận diện Xray cũ không có subcommand `run` -> chuyển sang `xray -c` / `xray -test -c`.
        2. Nếu `xray -test` báo lỗi ở tier 0 (fakedns mảng/queryStrategy) -> tự lùi sang tier 1 (fakedns object) hoặc tier 2 (không fakedns).
        3. Khi gán proxy có `via_relay` mà trực tiếp lỗi -> `build_proxy_config` tự gắn `dialerProxy` đi qua relay.
        4. Khi thiếu xray-core -> `act_rule()` trả về lý do chi tiết (`Chưa cài gói xray-core`) chứ không che giấu lỗi.
        """
        import subprocess
        import proxy.xray_mgr as xm
        import proxy.engine as eng
        import proxy.firewall as fw
        import network.system_info as si

        self._seed_data()
        xm._XRAY_CAP.update(bin=None, use_run=None)

        # 1. Xray cũ trả "unknown command" cho `xray run -h` -> dùng `xray -c`
        def fake_subproc_legacy(cmd, **kw):
            if 'run' in cmd:
                return subprocess.CompletedProcess(cmd, 1, '', 'unknown command "run"')
            return subprocess.CompletedProcess(cmd, 0, 'Configuration OK', '')

        with patch('shutil.which', side_effect=lambda n: '/usr/bin/xray' if n == 'xray' else None), \
             patch('os.path.exists', return_value=True), \
             patch('subprocess.run', side_effect=fake_subproc_legacy):
            self.assertEqual(xm.xray_cmd('/tmp/a.json', test=False), ['/usr/bin/xray', '-c', '/tmp/a.json'])
            self.assertEqual(xm.xray_cmd('/tmp/a.json', test=True), ['/usr/bin/xray', '-test', '-c', '/tmp/a.json'])

        # 2. Config compat tiers & relay dialerProxy
        p2 = {"id": "px2", "name": "SG-2", "type": "socks5", "ip": "2.2.2.2", "port": "1080", "via_relay": "US-1"}
        p1 = {"id": "px1", "name": "US-1", "type": "vless", "ip": "1.1.1.1", "port": "443", "uuid": "11111111-1111-1111-1111-111111111111"}
        pt = {"web": 10002, "dns": 10003, "udp": 20001}
        c1 = xm.build_proxy_config(p2, pt, {"dns_mode": "exit"}, False, relay_p=p1, compat_tier=1)
        self.assertIsInstance(c1['fakedns'], dict)  # tier 1 dùng object fakedns cho Xray cũ
        self.assertNotIn('queryStrategy', c1['dns'])
        self.assertEqual(c1['outbounds'][0]['streamSettings']['sockopt']['dialerProxy'], 'relay_px2')
        self.assertEqual(c1['outbounds'][1]['tag'], 'relay_px2')

        c2 = xm.build_proxy_config(p2, pt, {"dns_mode": "exit"}, False, compat_tier=2)
        self.assertNotIn('fakedns', c2)  # tier 2 vẫn giữ định tuyến DNS qua out_px2 không cần fakedns

        # 3. Khi thiếu xray-core -> act_rule() báo rõ lỗi chi tiết
        xm._XRAY_CAP.update(bin=None, use_run=None)
        with patch.object(xm, 'xray_bin', return_value=''), \
             patch.object(fw, 'run_batch', return_value=0), \
             patch.object(si, 'all_seen_devices', return_value=[]), \
             patch.object(si, 'get_leases', return_value=[]), \
             patch.object(si, 'lan_net', return_value=('192.168.1', '192.168.1.1')), \
             patch.object(si, 'has_tproxy', return_value=False), \
             patch.object(si, 'has_ipset', return_value=False), \
             patch.object(si, 'has_ipt_ext', return_value=True), \
             patch('network.wifi.get_virtual_wifis', return_value=[]), \
             patch.object(xm, '_find_pids_by_conf', return_value=[]), \
             patch.object(xm, '_find_all_managed_pids', return_value={}):
            r = eng.act_rule({"mac": "AA:AA:AA:AA:AA:01", "ip": "192.168.1.101", "use_proxy": True, "proxy_id": "px2", "webrtc": False})
            self.assertFalse(r['ok'])
            self.assertIn('Proxy/VPN', r['error'])

        # 4. Đảm bảo file tạm truyền vào `xray -test` LUÔN có đuôi `.json` (tránh lỗi Xray 1.7.5: "Failed to get format of ...json.new")
        tested_paths = []
        with patch.object(xm, 'xray_bin', return_value='/usr/bin/xray'), \
             patch.object(xm, '_test_xray_config', side_effect=lambda pth: tested_paths.append(pth) or (False, 'stop')), \
             patch.object(xm, 'XRAY_CONF_PREFIX', os.path.join(self.tmp.name, 'xray_px_')), \
             patch.object(xm, 'XRAY_LOG', os.path.join(self.tmp.name, 'xray.log')):
            xm._start_instance(p2, pt, {"dns_mode": "exit"}, False)
            self.assertTrue(tested_paths)
            for tp in tested_paths:
                self.assertTrue(tp.endswith('.json'), f'Temp Xray config MUST end with .json, got: {tp}')

    def test_25_low_ping_optimizations_and_whitelabel_branding(self):
        """Kiểm tra tối ưu giảm ping Proxy/VPN & thương hiệu ROM độc lập v10.0.0:
        1. `build_outbound()` luôn bật `tcpNoDelay: True` và `tcpKeepAliveInterval: 30`.
        2. `_optimal_gogc()` chọn GOGC=80 trên router RAM >= 240MB (như Xiaomi R3P 512MB) để giảm khựng GC trên MIPS.
        3. `_measure_edge_rtt_ms()` đo độ trễ TTFB thực tế tới edge gần nhất (Cloudflare/Google 204), không cộng overhead fork+exec & ip-api châu Âu.
        4. `sync_iptables()` có luật `PROXY_MSS` `TCPMSS --clamp-mss-to-pmtu` tránh phân mảnh gói trên 4G MBIM.
        5. Giao diện người dùng (`templates/index.html`, `static/js/*.js`) sạch 100%: không còn chữ `openwrt`, `github`, `luci`, `eko.one.pl`, `opkg`.
        """
        import io
        import pathlib
        import re
        import proxy.firewall as fw
        import proxy.parser as parser
        import proxy.smart_egress as se
        import proxy.xray_mgr as xm
        import network.system_info as si

        # 1. TCP NoDelay & KeepAlive trên mọi outbound
        for p in (
            {"type": "vless", "ip": "1.1.1.1", "port": "443", "uuid": "11111111-1111-1111-1111-111111111111"},
            {"type": "socks5", "ip": "2.2.2.2", "port": "1080"},
        ):
            ob = parser.build_outbound(p, 'out_test')
            so = ob['streamSettings']['sockopt']
            self.assertTrue(so.get('tcpNoDelay'))
            self.assertEqual(so.get('tcpKeepAliveInterval'), 30)

        # 2. Adaptive GOGC cho router 512MB RAM (Xiaomi R3P)
        with patch('builtins.open', return_value=io.StringIO('MemTotal:         512000 kB\n')):
            self.assertEqual(xm._optimal_gogc(), '80')
        with patch('builtins.open', return_value=io.StringIO('MemTotal:          64000 kB\n')):
            self.assertEqual(xm._optimal_gogc(), '20')

        # 3. Đo ping thực tế bằng curl time_starttransfer tới edge 204
        with patch.object(se, 'run', return_value='204 0.048'):
            self.assertEqual(se._measure_edge_rtt_ms(['-x', 'http://127.0.0.1:38888']), 48)

        # 4. MSS clamping cho 4G MBIM trong sync_iptables()
        self._seed_data()
        from core.store import load_proxy_data
        cmds_ran = []
        with patch.object(fw, 'run_batch', side_effect=lambda cmds: cmds_ran.extend(cmds) or 0), \
             patch.object(fw, 'run_cmd', return_value=''), \
             patch.object(si, 'all_seen_devices', return_value=[]), \
             patch.object(si, 'get_leases', return_value=[]), \
             patch.object(si, 'lan_net', return_value=('192.168.5', '192.168.5.1')), \
             patch.object(si, 'has_tproxy', return_value=False), \
             patch.object(si, 'has_ipset', return_value=False), \
             patch.object(si, 'has_ipt_ext', return_value=True), \
             patch('network.wifi.get_virtual_wifis', return_value=[]):
            fw.sync_iptables(load_proxy_data(), {'px1': {'web': 10002, 'dns': 10003, 'udp': 20001}}, {'px1'})
        joined_ipt = '\n'.join(cmds_ran)
        self.assertIn('PROXY_MSS', joined_ipt)
        self.assertIn('--clamp-mss-to-pmtu', joined_ipt)

        # 5. Kiểm tra 100% white-label trong frontend (zero openwrt/github/luci/eko.one.pl/opkg)
        ui_files = [pathlib.Path(ROOT, 'templates', 'index.html')] + sorted(pathlib.Path(ROOT, 'static', 'js').glob('*.js'))
        forbidden = re.compile(r'openwrt|github|luci|eko\.one\.pl|\bopkg\b', re.I)
        for uf in ui_files:
            txt = uf.read_text(encoding='utf-8')
            m = forbidden.search(txt)
            if m:
                self.fail(f'Phát hiện từ không hợp lệ {m.group(0)!r} trong {uf.name}')

    def test_26_wifi_scan_fallback_virtual_wifi_and_multi_pppoe_proxy_server(self):
        """Kiểm tra toàn bộ tính năng mới v11.0.0:
        1. Quét Wi-Fi 3 tầng (khi ubus iwinfo vắng mặt -> fallback iwinfo CLI và iw dev scan hoạt động chính xác).
        2. ROM script xóa hẳn `default_radio0`/`default_radio1` và tạo sẵn Wi-Fi ảo `vwifi1001`/`vwifi1002`.
        3. Quay đa luồng PPPoE (`sync_pppoe_uci` tạo MACVLAN `pppoe_dev_1..2` + `pppoe_s1..2`, `sync_pppoe_policy_routes` tạo table 211/212).
        4. Proxy/VPN Server tích hợp (SOCKS5/HTTP/VLESS/VMess) sinh đủ Link Cục bộ (LAN) & Link Công khai (Public IP),
           nhận diện CGNAT, gắn `sendThrough` theo từng luồng PPPoE, mở đúng cổng firewall `KH_PSRV`, và đồng bộ vào Kho Proxy.
        """
        import pathlib
        import network.wifi as wf
        import network.pppoe_multi as pm
        import proxy.server_mgr as sm
        from core.store import load_proxy_data
        from web.actions import ACTIONS

        for act in ('pppoe_save', 'pppoe_redial', 'psrv_status', 'psrv_save', 'psrv_toggle', 'psrv_import_local'):
            self.assertIn(act, ACTIONS)

        # 1. Quét Wi-Fi 3 tầng: ubus lỗi -> fallback iw dev scan
        sample_iw = (
            "BSS aa:bb:cc:dd:ee:01(on wlan0)\n"
            "\tfreq: 2437\n"
            "\tsignal: -52.00 dBm\n"
            "\tSSID: Viettel_Fiber\n"
            "\tRSN:\t * Version: 1\n"
            "BSS aa:bb:cc:dd:ee:02(on wlan0)\n"
            "\tDS Parameter set: channel 11\n"
            "\tsignal: -68.00 dBm\n"
            "\tSSID: Cafe_Free\n"
        )
        with patch.object(wf, 'uci_dump', return_value={'radio0': {'.type': 'wifi-device', 'band': '2g'}}), \
             patch.object(wf, '_ifaces_for_radio', return_value=['wlan0']), \
             patch.object(wf, 'run_cmd', side_effect=lambda c: sample_iw if 'iw dev wlan0 scan' in c else ''):
            res_scan = wf.act_wifi_scan({'band': '2g'})
            self.assertTrue(res_scan['ok'])
            self.assertEqual(len(res_scan['aps']), 2)
            self.assertEqual(res_scan['aps'][0]['ssid'], 'Viettel_Fiber')
            self.assertTrue(res_scan['aps'][0]['enc'])
            self.assertEqual(res_scan['aps'][0]['channel'], 6)
            self.assertEqual(res_scan['aps'][1]['ssid'], 'Cafe_Free')
            self.assertFalse(res_scan['aps'][1]['enc'])

        # 2. ROM prepare_rootfs.sh xóa hẳn 2 Wi-Fi gốc và phát sẵn bằng Wi-Fi ảo
        prep_txt = pathlib.Path(ROOT, 'rom', 'prepare_rootfs.sh').read_text(encoding='utf-8')
        self.assertIn('uci -q delete wireless.default_radio0', prep_txt)
        self.assertIn('uci -q delete wireless.default_radio1', prep_txt)
        self.assertIn('wireless.vwifi1001=wifi-iface', prep_txt)
        self.assertIn('wireless.vwifi1002=wifi-iface', prep_txt)
        self.assertIn('vlan1001', prep_txt)
        self.assertIn('vlan1002', prep_txt)

        # 3. Quay đa luồng PPPoE (MACVLAN + Policy Routing table 211/212)
        self.assertTrue(pm.is_private_or_cgnat('100.64.10.2'))
        self.assertTrue(pm.is_private_or_cgnat('192.168.1.5'))
        self.assertFalse(pm.is_private_or_cgnat('113.190.45.12'))

        uci_ops = []
        with patch.object(pm, 'uci_dump', return_value={}), \
             patch.object(pm, 'uci', side_effect=lambda *a: ("firewall.@zone[1].name='wan'" if a == ('show', 'firewall') else ('wan' if a == ('get', 'network.wan.device') else (uci_ops.append(a) or '')))), \
             patch.object(pm, 'later'):
            ok, msg = pm.sync_pppoe_uci({
                "enabled": True, "mode": "multi", "shared_auth": True,
                "shared_user": "ftth_khanh", "shared_pass": "secret123", "count": 2,
            })
            self.assertTrue(ok, msg)
            joined_uci = ' '.join(f"{a[0]}:{a[1]}" for a in uci_ops if len(a) >= 2)
            self.assertIn('network.pppoe_dev_1.type=macvlan', joined_uci)
            self.assertIn('network.pppoe_dev_2.type=macvlan', joined_uci)
            self.assertIn('network.pppoe_s1.proto=pppoe', joined_uci)
            self.assertIn('network.pppoe_s2.proto=pppoe', joined_uci)

        route_cmds = []
        streams = [
            {"id": 1, "iface": "pppoe_s1", "name": "PPPoE-1", "enabled": True, "up": True, "ip": "113.190.45.11", "gw": "113.190.45.1", "l3_device": "pppoe-pppoe_s1", "is_cgnat": False, "table": 211},
            {"id": 2, "iface": "pppoe_s2", "name": "PPPoE-2", "enabled": True, "up": True, "ip": "113.190.45.22", "gw": "113.190.45.1", "l3_device": "pppoe-pppoe_s2", "is_cgnat": False, "table": 212},
        ]
        with patch.object(pm, 'run_batch', side_effect=lambda cmds: route_cmds.extend(cmds) or 0):
            pm.sync_pppoe_policy_routes(streams)
        rt_txt = '\n'.join(route_cmds)
        self.assertIn('from 113.190.45.11/32 table 211 pref 211', rt_txt)
        self.assertIn('from 113.190.45.22/32 table 212 pref 212', rt_txt)

        # 4. Proxy / VPN Server: sinh Link Cục bộ & Công khai + Xray config gắn sendThrough + Firewall KH_PSRV + Import Kho Proxy
        srv_cfg = sm.normalize_server_cfg({
            "enabled": True, "protocols": ["socks5", "http", "vless", "vmess"],
            "base_port": 10800, "user": "khanh", "pass": "Pass1234",
            "uuid": "11111111-2222-3333-4444-555555555555", "public_access": True,
        })
        entries = sm.build_server_entries(srv_cfg, streams, lan_ip='192.168.5.1')
        self.assertEqual(len(entries), 8)  # 2 luồng × 4 giao thức
        e_s1_socks = entries[0]
        self.assertEqual(e_s1_socks['port'], 10800)
        self.assertIn('socks5://khanh:Pass1234@192.168.5.1:10800', e_s1_socks['local_link'])
        self.assertIn('socks5://khanh:Pass1234@113.190.45.11:10800', e_s1_socks['public_link'])
        self.assertEqual(e_s1_socks['public_short'], '113.190.45.11:10800:khanh:Pass1234')
        e_s2_vless = next(x for x in entries if x['stream_id'] == 2 and x['proto'] == 'vless')
        self.assertEqual(e_s2_vless['port'], 10812)
        self.assertTrue(e_s2_vless['public_link'].startswith('vless://11111111-2222-3333-4444-555555555555@113.190.45.22:10812'))

        xconf = sm.build_server_xray_config(entries, multi_mode=True)
        self.assertEqual(len(xconf['inbounds']), 8)
        ob_by_tag = {o['tag']: o for o in xconf['outbounds']}
        self.assertEqual(ob_by_tag['out_s1']['sendThrough'], '113.190.45.11')
        self.assertEqual(ob_by_tag['out_s2']['sendThrough'], '113.190.45.22')

        fw_cmds = []
        with patch.object(sm, 'run_batch', side_effect=lambda cmds: fw_cmds.extend(cmds) or 0):
            sm.sync_server_firewall(srv_cfg, entries)
        fw_txt = '\n'.join(fw_cmds)
        self.assertIn('KH_PSRV', fw_txt)
        self.assertIn('--dport 10800 -j ACCEPT', fw_txt)
        self.assertIn('--dport 10812 -j ACCEPT', fw_txt)

        # Đồng bộ vào Kho Proxy nội bộ
        with patch.object(sm, 'load_server_cfg', return_value=srv_cfg), \
             patch.object(sm, 'get_pppoe_streams_status', return_value=streams), \
             patch.object(sm, 'lan_net', return_value=('192.168.5', '192.168.5.1')):
            imp = sm.act_psrv_import_local({'proto': 'socks5'})
            self.assertTrue(imp['ok'])
            d = load_proxy_data()
            srv_pxs = [p for p in d['proxies'] if p['id'].startswith('srv_')]
            self.assertEqual(len(srv_pxs), 2)


if __name__ == '__main__':
    unittest.main(verbosity=2)

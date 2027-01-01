"""Bảng đăng ký gọn nhẹ các hành động cốt lõi của KHANH OS (4G, VPN, Đầu vào Internet, Wi-Fi, LAN)."""

from core.auth import act_first_run_done, act_password
from core.shell import good, later
from core.time_sync import act_time_sync
from core.updater import act_ota_apply, act_ota_check, act_ota_config
from network.lte import (
    act_lte_conn_log,
    act_lte_ctl,
    act_lte_diag,
    act_lte_fix_conn,
    act_lte_fix_dw5821e,
    act_lte_fix_sms,
    act_lte_install,
    act_lte_log,
    act_lte_modem_reboot,
    act_lte_netmode,
    act_lte_rotate_ip,
    act_lte_save,
    act_lte_scan,
    act_lte_sms_del,
    act_lte_sms_list,
    act_lte_sms_send,
    act_lte_sms_sent_del,
    act_lte_status,
    act_lte_ussd,
)
from network.system_info import act_block, act_hw_nat, act_lan, act_net_ip, act_net_ping, act_wan, act_wan_mode
from network.wifi import act_wifi_save
from proxy.engine import (
    act_proxy_bulk,
    act_proxy_clean,
    act_proxy_del,
    act_proxy_export,
    act_proxy_link,
    act_proxy_links,
    act_proxy_save,
    act_settings,
    act_sub_add,
    act_sub_del,
    act_sub_update,
    act_tcp_all,
    act_vpn_toggle,
    apply_all,
    reapply_later,
)


def _act_restart_vpn(d):
    apply_all(force=True)
    return good("Đã khởi động lại kết nối VPN")


def _act_restart_net(d):
    later("/etc/init.d/network restart", 1)
    reapply_later(20)
    return good("Đang khởi động lại mạng…")


def _act_reboot(d):
    later("reboot", 1)
    return good("Thiết bị đang khởi động lại…")


ACTIONS = {
    # Đầu vào Internet (Card 4G / USB 4G / DHCP / PPPoE) & LAN & Wi-Fi
    'wan': act_wan,
    'wan_mode': act_wan_mode,
    'lan': act_lan,
    'hw_nat': act_hw_nat,
    'wifi_save': act_wifi_save,
    'block': act_block,
    'net_ping': act_net_ping,
    'net_ip': act_net_ip,
    # VPN toàn hệ thống & Link Sub VPN
    'vpn_save': act_proxy_save,
    'vpn_del': act_proxy_del,
    'vpn_links': act_proxy_links,
    'vpn_bulk': act_proxy_bulk,
    'vpn_link': act_proxy_link,
    'vpn_clean': act_proxy_clean,
    'vpn_export': act_proxy_export,
    'vpn_ping_all': act_tcp_all,
    'vpn_settings': act_settings,
    'vpn_toggle': act_vpn_toggle,
    'sub_add': act_sub_add,
    'sub_del': act_sub_del,
    'sub_update': act_sub_update,
    'restart_vpn': _act_restart_vpn,
    # Card 4G & USB 4G & SMS
    'lte_scan': act_lte_scan,
    'lte_status': act_lte_status,
    'lte_save': act_lte_save,
    'lte_ctl': act_lte_ctl,
    'lte_conn_log': act_lte_conn_log,
    'lte_install': act_lte_install,
    'lte_log': act_lte_log,
    'lte_fix_dw5821e': act_lte_fix_dw5821e,
    'lte_diag': act_lte_diag,
    'lte_fix_conn': act_lte_fix_conn,
    'lte_fix_sms': act_lte_fix_sms,
    'lte_sms_list': act_lte_sms_list,
    'lte_sms_send': act_lte_sms_send,
    'lte_sms_del': act_lte_sms_del,
    'lte_sms_sent_del': act_lte_sms_sent_del,
    'lte_ussd': act_lte_ussd,
    'lte_rotate_ip': act_lte_rotate_ip,
    'lte_modem_reboot': act_lte_modem_reboot,
    'lte_netmode': act_lte_netmode,
    # Hệ thống gọn nhẹ (GMT+7, Cập nhật từ máy chủ, Mật khẩu, Hướng dẫn lần đầu, Khởi động lại)
    'time_sync': act_time_sync,
    'ota_check': act_ota_check,
    'ota_config': act_ota_config,
    'ota_apply': act_ota_apply,
    'password': act_password,
    'first_run_done': act_first_run_done,
    'restart_net': _act_restart_net,
    'reboot': _act_reboot,
}

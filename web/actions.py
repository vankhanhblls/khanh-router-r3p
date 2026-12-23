"""Bảng đăng ký tập trung mọi action cho endpoint `/api/do`."""

from core.security import act_sys_reset
from core.shell import good, later, run_cmd
from network.lte import (
    act_lte_at,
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
    act_lte_status,
    act_lte_ussd,
)
from network.pppoe_multi import act_pppoe_redial, act_pppoe_save
from network.system_info import (
    act_block,
    act_cam_preset,
    act_dev_meta,
    act_dev_wol,
    act_dns,
    act_forward_add,
    act_forward_del,
    act_lan,
    act_lease_add,
    act_lease_del,
    act_wan,
)
from network.tailscale import act_ssh_status, act_ts_ctl, act_ts_info
from network.usage import act_speedtest, act_tg_save, act_tg_test, act_usage
from network.wifi import (
    act_radio_save,
    act_vwifi_add,
    act_vwifi_del,
    act_vwifi_edit,
    act_vwifi_toggle,
    act_wifi_best,
    act_wifi_kick,
    act_wifi_main_remove,
    act_wifi_scan,
    act_wifi_stations,
    act_wifi_wan,
    act_wifi_wan_del,
    act_wifi_wan_edit,
    act_wifi_wan_toggle,
)
from proxy.engine import (
    act_proxy_bulk,
    act_proxy_clean,
    act_proxy_del,
    act_proxy_export,
    act_proxy_fo,
    act_proxy_link,
    act_proxy_links,
    act_proxy_save,
    act_rule,
    act_rule_del,
    act_settings,
    act_sub_add,
    act_sub_del,
    act_sub_update,
    act_tcp_all,
    apply_all,
    reapply_later,
)
from proxy.rotation import act_dev_rot, act_dev_rot_now, act_policy_save, act_rotate_now
from proxy.server_mgr import (
    act_psrv_import_local,
    act_psrv_save,
    act_psrv_status,
    act_psrv_toggle,
)
from proxy.xray_mgr import stop_all_proxy_instances
from system.maintenance import (
    act_cron,
    act_egress_probe,
    act_net_diag,
    act_password,
    act_service,
    act_time,
    act_time_web,
    act_tool,
)
from system.setup_wizard import (
    act_setup_finish,
    act_setup_install,
    act_setup_log,
    act_setup_scan,
)
from system.updater import (
    act_upd_check,
    act_upd_install,
    act_upd_rollback,
    act_upd_save,
    act_upd_status,
)


def _act_logs(d):
    return {"ok": True, "out": run_cmd("logread | tail -n 250") or "(trống)"}


def _act_xray_log(d):
    return {"ok": True, "out": run_cmd("tail -n 200 /tmp/xray.log") or "(trống)"}


def _act_xray_stop(d):
    stop_all_proxy_instances()
    return good("Đã dừng các tiến trình Xray định tuyến")


def _act_restart_proxy(d):
    apply_all(force=True)
    return good("Đã khởi động lại Proxy Engine")


def _act_restart_net(d):
    later("/etc/init.d/network restart")
    reapply_later(25)
    return good("Đang khởi động lại mạng...")


def _act_reboot(d):
    later("reboot", 1)
    return good("Router đang khởi động lại...")


ACTIONS = {
    # Wi-Fi & Radio
    'vwifi_add': act_vwifi_add,
    'vwifi_edit': act_vwifi_edit,
    'vwifi_del': act_vwifi_del,
    'vwifi_toggle': act_vwifi_toggle,
    'wifi_main_remove': act_wifi_main_remove,
    'wifi_scan': act_wifi_scan,
    'wifi_wan': act_wifi_wan,
    'wifi_wan_del': act_wifi_wan_del,
    'wifi_wan_toggle': act_wifi_wan_toggle,
    'wifi_wan_edit': act_wifi_wan_edit,
    'radio_save': act_radio_save,
    'wifi_stations': act_wifi_stations,
    'wifi_kick': act_wifi_kick,
    'wifi_best': act_wifi_best,
    # Mạng & Thiết bị
    'wan': act_wan,
    'dns': act_dns,
    'lan': act_lan,
    'lease_add': act_lease_add,
    'lease_del': act_lease_del,
    'forward_add': act_forward_add,
    'forward_del': act_forward_del,
    'block': act_block,
    'rule': act_rule,
    'rule_del': act_rule_del,
    'dev_meta': act_dev_meta,
    'dev_wol': act_dev_wol,
    'cam_preset': act_cam_preset,
    # Proxy / VPN / Sub / Policy / Rotation
    'proxy_save': act_proxy_save,
    'proxy_del': act_proxy_del,
    'proxy_bulk': act_proxy_bulk,
    'proxy_links': act_proxy_links,
    'proxy_link': act_proxy_link,
    'proxy_fo': act_proxy_fo,
    'proxy_clean': act_proxy_clean,
    'proxy_export': act_proxy_export,
    'tcp_all': act_tcp_all,
    'sub_add': act_sub_add,
    'sub_del': act_sub_del,
    'sub_update': act_sub_update,
    'settings': act_settings,
    'policy_save': act_policy_save,
    'rotate_now': act_rotate_now,
    'dev_rot': act_dev_rot,
    'dev_rot_now': act_dev_rot_now,
    # Proxy / VPN Server & Multi-PPPoE
    'pppoe_save': act_pppoe_save,
    'pppoe_redial': act_pppoe_redial,
    'psrv_status': act_psrv_status,
    'psrv_save': act_psrv_save,
    'psrv_toggle': act_psrv_toggle,
    'psrv_import_local': act_psrv_import_local,
    # Card 4G / LTE / SMS / USSD / Modem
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
    'lte_ussd': act_lte_ussd,
    'lte_rotate_ip': act_lte_rotate_ip,
    'lte_modem_reboot': act_lte_modem_reboot,
    'lte_netmode': act_lte_netmode,
    'lte_at': act_lte_at,
    # Setup wizard
    'setup_scan': act_setup_scan,
    'setup_install': act_setup_install,
    'setup_log': act_setup_log,
    'setup_finish': act_setup_finish,
    # Usage, Speedtest, Telegram
    'usage': act_usage,
    'speedtest': act_speedtest,
    'tg_save': act_tg_save,
    'tg_test': act_tg_test,
    # OTA Updater
    'upd_status': act_upd_status,
    'upd_check': act_upd_check,
    'upd_install': act_upd_install,
    'upd_rollback': act_upd_rollback,
    'upd_save': act_upd_save,
    # Tailscale & SSH & Diagnostics
    'ts_info': act_ts_info,
    'ts_ctl': act_ts_ctl,
    'ssh_status': act_ssh_status,
    'net_diag': act_net_diag,
    'egress_probe': act_egress_probe,
    # System & Maintenance
    'password': act_password,
    'time': act_time,
    'time_web': act_time_web,
    'tool': act_tool,
    'logs': _act_logs,
    'xray_log': _act_xray_log,
    'xray_stop': _act_xray_stop,
    'restart_proxy': _act_restart_proxy,
    'restart_net': _act_restart_net,
    'reboot': _act_reboot,
    'cron': act_cron,
    'service': act_service,
    'sys_reset': act_sys_reset,
}

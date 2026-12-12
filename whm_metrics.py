"""Prometheus text rendering for normalized WHM and CloudLinux data."""

import math
from typing import Dict, Iterable, List, Optional

from cloudlinux_client import AccountResourceUsage, CloudLinuxAccountUsage
from cloudlinux_faults import CloudLinuxFaultSnapshot, FAULT_TYPES
from whm_api_client import Account


def _escape_label(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _format_value(value: object) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _labels(**values: str) -> str:
    return ",".join(
        '{}="{}"'.format(name, _escape_label(value))
        for name, value in values.items()
    )


def _usage_ratio_percent(usage: Optional[float], limit: Optional[float]) -> Optional[float]:
    if usage is None or limit is None or limit <= 0:
        return None
    ratio = (usage / limit) * 100.0
    return ratio if math.isfinite(ratio) else None


def render_whm_metrics(
    accounts: Iterable[Account],
    resource_usage: Optional[Dict[str, AccountResourceUsage]] = None,
    cloudlinux_usage: Optional[Dict[str, CloudLinuxAccountUsage]] = None,
    fault_snapshot: Optional[CloudLinuxFaultSnapshot] = None,
) -> str:
    """Render normalized WHM accounts as Prometheus text exposition."""

    account_list = list(accounts)
    resource_usage = resource_usage or {}
    cloudlinux_usage = cloudlinux_usage or {}
    lines: List[str] = []

    for account in account_list:
        user_labels = _labels(user=account.user)
        info_labels = _labels(
            user=account.user,
            domain=account.domain,
            owner=account.owner,
            plan=account.plan,
        )
        lines.append("cpanel_account_info{{{}}} 1".format(info_labels))
        lines.append(
            "cpanel_account_suspended{{{}}} {}".format(
                user_labels, int(account.suspended)
            )
        )

        optional_metrics = (
            ("cpanel_account_disk_usage_bytes", account.diskused),
            ("cpanel_account_disk_limit_bytes", account.disklimit),
            ("cpanel_account_inodes_used", account.inodesused),
            (
                "cpanel_account_backup_enabled",
                None if account.backup is None else int(account.backup),
            ),
        )
        for metric_name, value in optional_metrics:
            if value is not None:
                lines.append(
                    "{}{{{}}} {}".format(
                        metric_name, user_labels, _format_value(value)
                    )
                )

        account_usage = resource_usage.get(account.user)
        if account_usage is not None:
            resource_metrics = (
                ("cpanel_account_cpu_usage_percent", account_usage.cpu_usage_percent),
                ("cpanel_account_memory_used_bytes", account_usage.memory_used_bytes),
                ("cpanel_account_io_bytes_per_second", account_usage.io_bytes_per_second),
                ("cpanel_account_iops_per_second", account_usage.iops_per_second),
                ("cpanel_account_entry_processes", account_usage.entry_processes),
                ("cpanel_account_processes", account_usage.processes),
            )
            for metric_name, value in resource_metrics:
                if value is not None:
                    lines.append(
                        "{}{{{}}} {}".format(
                            metric_name, user_labels, _format_value(value)
                        )
                    )

        cloudlinux_account = cloudlinux_usage.get(account.user)
        if cloudlinux_account is not None:
            info_values = {
                "user": cloudlinux_account.user,
            }
            if cloudlinux_account.lve_id is not None:
                info_values["lve_id"] = str(cloudlinux_account.lve_id)
            if cloudlinux_account.domain:
                info_values["domain"] = cloudlinux_account.domain
            if cloudlinux_account.reseller:
                info_values["reseller"] = cloudlinux_account.reseller
            lines.append(
                "cpanel_cloudlinux_account_info{{{}}} 1".format(
                    _labels(**info_values)
                )
            )

            cloudlinux_metrics = (
                ("cpanel_cloudlinux_cpu_limit_percent", cloudlinux_account.cpu_limit_percent),
                ("cpanel_cloudlinux_memory_limit_bytes", cloudlinux_account.memory_limit_bytes),
                (
                    "cpanel_cloudlinux_io_limit_bytes_per_second",
                    cloudlinux_account.io_limit_bytes_per_second,
                ),
                ("cpanel_cloudlinux_iops_limit", cloudlinux_account.iops_limit),
                (
                    "cpanel_cloudlinux_entry_process_limit",
                    cloudlinux_account.entry_process_limit,
                ),
                ("cpanel_cloudlinux_process_limit", cloudlinux_account.process_limit),
                (
                    "cpanel_cloudlinux_cpu_usage_ratio_percent",
                    _usage_ratio_percent(
                        cloudlinux_account.cpu_usage_percent,
                        cloudlinux_account.cpu_limit_percent,
                    ),
                ),
                (
                    "cpanel_cloudlinux_memory_usage_ratio_percent",
                    _usage_ratio_percent(
                        cloudlinux_account.memory_used_bytes,
                        cloudlinux_account.memory_limit_bytes,
                    ),
                ),
                (
                    "cpanel_cloudlinux_io_usage_ratio_percent",
                    _usage_ratio_percent(
                        cloudlinux_account.io_bytes_per_second,
                        cloudlinux_account.io_limit_bytes_per_second,
                    ),
                ),
                (
                    "cpanel_cloudlinux_iops_usage_ratio_percent",
                    _usage_ratio_percent(
                        cloudlinux_account.iops_per_second,
                        cloudlinux_account.iops_limit,
                    ),
                ),
                (
                    "cpanel_cloudlinux_entry_process_usage_ratio_percent",
                    _usage_ratio_percent(
                        cloudlinux_account.entry_processes,
                        cloudlinux_account.entry_process_limit,
                    ),
                ),
                (
                    "cpanel_cloudlinux_process_usage_ratio_percent",
                    _usage_ratio_percent(
                        cloudlinux_account.processes,
                        cloudlinux_account.process_limit,
                    ),
                ),
                (
                    "cpanel_cloudlinux_mysql_cpu_usage_percent",
                    cloudlinux_account.mysql_cpu_usage_percent,
                ),
                (
                    "cpanel_cloudlinux_mysql_io_bytes_per_second",
                    cloudlinux_account.mysql_io_bytes_per_second,
                ),
                (
                    "cpanel_cloudlinux_mysql_cpu_limit_percent",
                    cloudlinux_account.mysql_cpu_limit_percent,
                ),
                (
                    "cpanel_cloudlinux_mysql_io_limit_bytes_per_second",
                    cloudlinux_account.mysql_io_limit_bytes_per_second,
                ),
                (
                    "cpanel_cloudlinux_mysql_cpu_usage_ratio_percent",
                    _usage_ratio_percent(
                        cloudlinux_account.mysql_cpu_usage_percent,
                        cloudlinux_account.mysql_cpu_limit_percent,
                    ),
                ),
                (
                    "cpanel_cloudlinux_mysql_io_usage_ratio_percent",
                    _usage_ratio_percent(
                        cloudlinux_account.mysql_io_bytes_per_second,
                        cloudlinux_account.mysql_io_limit_bytes_per_second,
                    ),
                ),
            )
            for metric_name, value in cloudlinux_metrics:
                if value is not None:
                    lines.append(
                        "{}{{user=\"{}\"}} {}".format(
                            metric_name,
                            _escape_label(cloudlinux_account.user),
                            _format_value(value),
                        )
                    )

    suspended = sum(1 for account in account_list if account.suspended)
    lines.extend(
        [
            "cpanel_accounts_total {}".format(len(account_list)),
            "cpanel_accounts_active {}".format(len(account_list) - suspended),
            "cpanel_accounts_suspended {}".format(suspended),
        ]
    )
    if fault_snapshot is not None:
        lines.extend([
            "# TYPE cpanel_cloudlinux_lve_faults gauge",
            "# TYPE cpanel_cloudlinux_fault_last_success_timestamp_seconds gauge",
            "# TYPE cpanel_cloudlinux_fault_last_attempt_timestamp_seconds gauge",
            "# TYPE cpanel_cloudlinux_fault_last_attempt_success gauge",
            "cpanel_cloudlinux_fault_last_success_timestamp_seconds {}".format(
                _format_value(fault_snapshot.last_success_timestamp)
            ),
            "cpanel_cloudlinux_fault_last_attempt_timestamp_seconds {}".format(
                _format_value(fault_snapshot.last_attempt_timestamp)
            ),
            "cpanel_cloudlinux_fault_last_attempt_success {}".format(
                int(fault_snapshot.last_attempt_success)
            ),
        ])
        account_names = {account.user for account in account_list}
        for user, account_faults in fault_snapshot.faults.items():
            if user not in account_names:
                continue
            for fault_type in FAULT_TYPES:
                value = account_faults.values.get(fault_type)
                if value is not None:
                    lines.append(
                        'cpanel_cloudlinux_lve_faults{{user="{}",fault_type="{}"}} {}'.format(
                            _escape_label(user), fault_type, _format_value(value)
                        )
                    )
    return "\n".join(lines) + "\n"

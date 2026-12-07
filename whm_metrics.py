"""Prometheus text rendering for normalized WHM account data."""

from typing import Iterable, List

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


def render_whm_metrics(accounts: Iterable[Account]) -> str:
    """Render normalized WHM accounts as Prometheus text exposition."""

    account_list = list(accounts)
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

    suspended = sum(1 for account in account_list if account.suspended)
    lines.extend(
        [
            "cpanel_accounts_total {}".format(len(account_list)),
            "cpanel_accounts_active {}".format(len(account_list) - suspended),
            "cpanel_accounts_suspended {}".format(suspended),
        ]
    )
    return "\n".join(lines) + "\n"

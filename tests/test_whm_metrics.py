import unittest

from whm_api_client import Account
from cloudlinux_client import AccountResourceUsage, CloudLinuxAccountUsage
from cloudlinux_faults import CloudLinuxFaults, CloudLinuxFaultSnapshot
from whm_metrics import render_whm_metrics


class RenderWhmMetricsTests(unittest.TestCase):
    def test_renders_fault_gauges_and_snapshot_status_without_period_label(self):
        account = Account("alice", "alice.example", False, None, None, None, None, None, "root", "basic")
        faults = CloudLinuxFaultSnapshot(
            faults={"alice": CloudLinuxFaults("alice", {"cpu": 3, "any": 4})},
            last_success_timestamp=100,
            last_attempt_timestamp=101,
            last_attempt_success=False,
        )
        output = render_whm_metrics([account], fault_snapshot=faults)
        self.assertIn('cpanel_cloudlinux_lve_faults{user="alice",fault_type="cpu"} 3', output)
        self.assertIn('cpanel_cloudlinux_lve_faults{user="alice",fault_type="any"} 4', output)
        self.assertIn('cpanel_cloudlinux_fault_last_success_timestamp_seconds 100', output)
        self.assertIn('cpanel_cloudlinux_fault_last_attempt_success 0', output)
        self.assertNotIn('period=', output)

    def test_renders_account_and_server_metrics(self):
        accounts = [
            Account(
                user="alice",
                domain="alice.example",
                suspended=False,
                diskused=512 * 1024 * 1024,
                disklimit=10 * 1024 * 1024 * 1024,
                inodesused=12,
                inodeslimit=100,
                backup=True,
                owner="root",
                plan="basic",
            ),
            Account(
                user="bob",
                domain="bob.example",
                suspended=True,
                diskused=None,
                disklimit=None,
                inodesused=None,
                inodeslimit=None,
                backup=False,
                owner="reseller",
                plan="limited",
            ),
        ]

        output = render_whm_metrics(accounts)

        self.assertIn(
            'cpanel_account_info{user="alice",domain="alice.example",owner="root",plan="basic"} 1',
            output,
        )
        self.assertIn('cpanel_account_suspended{user="alice"} 0', output)
        self.assertIn('cpanel_account_suspended{user="bob"} 1', output)
        self.assertIn(
            'cpanel_account_disk_usage_bytes{user="alice"} 536870912',
            output,
        )
        self.assertIn(
            'cpanel_account_disk_limit_bytes{user="alice"} 10737418240',
            output,
        )
        self.assertIn('cpanel_account_inodes_used{user="alice"} 12', output)
        self.assertIn('cpanel_account_backup_enabled{user="alice"} 1', output)
        self.assertIn('cpanel_account_backup_enabled{user="bob"} 0', output)
        self.assertNotIn('cpanel_account_disk_usage_bytes{user="bob"}', output)
        self.assertNotIn('cpanel_account_inodes_used{user="bob"}', output)
        self.assertIn('cpanel_accounts_total 2', output)
        self.assertIn('cpanel_accounts_active 1', output)
        self.assertIn('cpanel_accounts_suspended 1', output)

    def test_renders_cloudlinux_account_resource_metrics(self):
        account = Account(
            user="alice",
            domain="alice.example",
            suspended=False,
            diskused=None,
            disklimit=None,
            inodesused=None,
            inodeslimit=None,
            backup=None,
            owner="root",
            plan="basic",
        )
        usage = AccountResourceUsage(
            user="alice",
            cpu_usage_percent=12.5,
            memory_used_bytes=1048576.0,
            io_bytes_per_second=2048.0,
            iops_per_second=3.0,
            entry_processes=4.0,
            processes=2.0,
        )

        output = render_whm_metrics([account], {"alice": usage})

        self.assertIn('cpanel_account_cpu_usage_percent{user="alice"} 12.5', output)
        self.assertIn('cpanel_account_memory_used_bytes{user="alice"} 1048576', output)
        self.assertIn('cpanel_account_io_bytes_per_second{user="alice"} 2048', output)
        self.assertIn('cpanel_account_iops_per_second{user="alice"} 3', output)
        self.assertIn('cpanel_account_entry_processes{user="alice"} 4', output)
        self.assertIn('cpanel_account_processes{user="alice"} 2', output)

    def test_escapes_prometheus_label_values(self):
        account = Account(
            user='a\\b"c\nd',
            domain="example.test",
            suspended=False,
            diskused=None,
            disklimit=None,
            inodesused=None,
            inodeslimit=None,
            backup=None,
            owner="root",
            plan="basic",
        )

        output = render_whm_metrics([account])

        self.assertIn(
            'cpanel_account_info{user="a\\\\b\\"c\\nd",domain="example.test",owner="root",plan="basic"} 1',
            output,
        )

    def test_renders_cloudlinux_limits_ratios_metadata_and_mysql(self):
        account = Account(
            user="alice",
            domain="alice.example",
            suspended=False,
            diskused=None,
            disklimit=None,
            inodesused=None,
            inodeslimit=None,
            backup=None,
            owner="root",
            plan="basic",
        )
        usage = CloudLinuxAccountUsage(
            user="alice",
            lve_id=20005,
            domain="alice.example",
            reseller="root",
            cpu_usage_percent=25.0,
            memory_used_bytes=1048576.0,
            io_bytes_per_second=2048.0,
            iops_per_second=10.0,
            entry_processes=4.0,
            processes=2.0,
            cpu_limit_percent=100.0,
            memory_limit_bytes=2097152.0,
            io_limit_bytes_per_second=4096.0,
            iops_limit=100.0,
            entry_process_limit=20.0,
            process_limit=100.0,
            mysql_cpu_usage_percent=2.5,
            mysql_io_bytes_per_second=512.0,
            mysql_cpu_limit_percent=10.0,
            mysql_io_limit_bytes_per_second=1024.0,
        )

        output = render_whm_metrics(
            [account],
            {"alice": usage},
            {"alice": usage},
        )

        self.assertIn('cpanel_cloudlinux_account_info{user="alice",lve_id="20005",domain="alice.example",reseller="root"} 1', output)
        self.assertIn('cpanel_cloudlinux_cpu_limit_percent{user="alice"} 100', output)
        self.assertIn('cpanel_cloudlinux_cpu_usage_ratio_percent{user="alice"} 25', output)
        self.assertIn('cpanel_cloudlinux_memory_usage_ratio_percent{user="alice"} 50', output)
        self.assertIn('cpanel_cloudlinux_mysql_cpu_usage_percent{user="alice"} 2.5', output)
        self.assertIn('cpanel_cloudlinux_mysql_io_limit_bytes_per_second{user="alice"} 1024', output)


if __name__ == "__main__":
    unittest.main()

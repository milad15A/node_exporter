import unittest

from whm_api_client import Account
from whm_metrics import render_whm_metrics


class RenderWhmMetricsTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()

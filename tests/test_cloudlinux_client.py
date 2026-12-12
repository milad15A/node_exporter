import unittest

from cloudlinux_client import AccountResourceUsage, CloudLinuxClient


class CloudLinuxClientTests(unittest.TestCase):
    def test_normalizes_cloudlinux_top_user_usage(self):
        response = {
            "result": "success",
            "users": [
                {
                    "username": "alice",
                    "usage": {
                        "cpu": {"all": 12.5},
                        "io": {"all": 2048},
                        "iops": 3,
                        "mem": 1048576,
                        "ep": 4,
                        "pno": 2,
                    },
                }
            ],
        }

        usage = CloudLinuxClient(mock_response=response).list_account_usage()

        self.assertEqual(
            usage["alice"],
            AccountResourceUsage(
                user="alice",
                cpu_usage_percent=12.5,
                memory_used_bytes=1048576.0,
                io_bytes_per_second=2048.0,
                iops_per_second=3.0,
                entry_processes=4.0,
                processes=2.0,
            ),
        )

    def test_ignores_users_without_a_username(self):
        response = {"result": "success", "users": [{"usage": {}}]}

        self.assertEqual(
            CloudLinuxClient(mock_response=response).list_account_usage(), {}
        )

    def test_collects_limits_metadata_and_optional_mysql_usage(self):
        response = {
            "result": "success",
            "users": [
                {
                    "id": 20005,
                    "username": "alice",
                    "domain": "alice.example.com",
                    "reseller": "root",
                    "usage": {
                        "cpu": {"all": 12.5, "mysql": 2.5},
                        "io": {"all": 2048, "mysql": 512},
                        "iops": 3,
                        "mem": 1048576,
                        "ep": 4,
                        "pno": 2,
                    },
                    "limit": {
                        "cpu": {"all": 100, "mysql": 10},
                        "io": {"all": 4096, "mysql": 1024},
                        "iops": 100,
                        "mem": 2097152,
                        "ep": 20,
                        "pno": 100,
                    },
                }
            ],
        }

        _, detailed = CloudLinuxClient(mock_response=response).collect_account_usage()

        self.assertEqual(detailed["alice"].lve_id, 20005)
        self.assertEqual(detailed["alice"].domain, "alice.example.com")
        self.assertEqual(detailed["alice"].reseller, "root")
        self.assertEqual(detailed["alice"].cpu_limit_percent, 100.0)
        self.assertEqual(detailed["alice"].memory_limit_bytes, 2097152.0)
        self.assertEqual(detailed["alice"].mysql_cpu_usage_percent, 2.5)
        self.assertEqual(detailed["alice"].mysql_io_bytes_per_second, 512.0)
        self.assertEqual(detailed["alice"].mysql_cpu_limit_percent, 10.0)
        self.assertEqual(detailed["alice"].mysql_io_limit_bytes_per_second, 1024.0)

    def test_list_account_usage_keeps_legacy_six_metric_contract(self):
        response = {
            "result": "success",
            "users": [
                {
                    "username": "alice",
                    "usage": {
                        "cpu": {"all": 12.5},
                        "io": {"all": 2048},
                        "iops": 3,
                        "mem": 1048576,
                        "ep": 4,
                        "pno": 2,
                    },
                    "limit": {"cpu": {"all": 100}},
                }
            ],
        }

        usage = CloudLinuxClient(mock_response=response).list_account_usage()

        self.assertEqual(usage["alice"], AccountResourceUsage(
            user="alice",
            cpu_usage_percent=12.5,
            memory_used_bytes=1048576.0,
            io_bytes_per_second=2048.0,
            iops_per_second=3.0,
            entry_processes=4.0,
            processes=2.0,
        ))


if __name__ == "__main__":
    unittest.main()

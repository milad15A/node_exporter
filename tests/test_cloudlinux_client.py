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


if __name__ == "__main__":
    unittest.main()

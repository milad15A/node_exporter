import unittest

from uapi_resource_client import UAPIResourceClient


class UAPIResourceClientTests(unittest.TestCase):
    def test_normalizes_supported_resource_ids(self):
        client = UAPIResourceClient(mock_responses={"alice": {"result": {"status": 1, "data": [
            {"id": "lvecpu", "usage": "12.5"},
            {"id": "lvememphy", "usage": "268435456"},
            {"id": "lveio", "usage": "2048"},
            {"id": "lveiops", "usage": "4"},
            {"id": "lveep", "usage": "2"},
            {"id": "lvenproc", "usage": "8"},
        ]}}})
        usage = client.get_account_usage("alice")
        self.assertEqual(usage.user, "alice")
        self.assertEqual(usage.cpu_usage_percent, 12.5)
        self.assertEqual(usage.memory_used_bytes, 268435456.0)
        self.assertEqual(usage.io_bytes_per_second, 2048.0)
        self.assertEqual(usage.iops_per_second, 4.0)
        self.assertEqual(usage.entry_processes, 2.0)
        self.assertEqual(usage.processes, 8.0)

    def test_skips_account_when_uapi_reports_feature_failure(self):
        client = UAPIResourceClient(mock_responses={
            "alice": {"result": {"status": 0, "errors": ["feature unavailable"]}},
            "bob": {"result": {"status": 1, "data": []}},
        })
        usage = client.list_account_usage(["alice", "bob"])
        self.assertNotIn("alice", usage)
        self.assertIn("bob", usage)


if __name__ == "__main__":
    unittest.main()

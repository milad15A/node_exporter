import unittest

from cloudlinux_faults import CloudLinuxFaultClient, CloudLinuxFaultSnapshotCache


class CloudLinuxFaultTests(unittest.TestCase):
    def test_statistics_parses_all_eight_fault_fields(self):
        response = {
            "result": "success",
            "users": [{
                "id": 20005, "username": "alice", "domain": "alice.example.com",
                "faults": {
                    "cpu": {"lve": 3}, "vmem": {"lve": 1}, "ep": {"lve": 4},
                    "pmem": {"lve": 2}, "nproc": {"lve": 0}, "io": {"lve": 5},
                    "iops": {"lve": 1}, "any": {"lve": 16},
                },
            }],
        }
        result = CloudLinuxFaultClient(statistics_response=response).collect()
        self.assertEqual(result["alice"].values, {
            "cpu": 3, "vmem": 1, "ep": 4, "pmem": 2,
            "nproc": 0, "io": 5, "iops": 1, "any": 16,
        })

    def test_lveinfo_fallback_parses_documented_flat_fields(self):
        response = {"result": "success", "data": [{
            "ID": 20005, "username": "alice", "CPUf": 3, "VMemF": 1, "EPf": 4, "PMemF": 2,
            "NprocF": 0, "IOf": 5, "IOPSf": 1, "anyF": 16,
        }]}
        result = CloudLinuxFaultClient(
            statistics_response={"result": "failure"}, lveinfo_response=response
        ).collect()
        self.assertEqual(result["alice"].values["any"], 16)

    def test_failed_refresh_retains_last_successful_snapshot(self):
        good = {"result": "success", "users": [{"username": "alice", "faults": {"cpu": {"lve": 3}}}]}
        client = CloudLinuxFaultClient(statistics_response=good)
        cache = CloudLinuxFaultSnapshotCache(client, clock=lambda: 100.0)
        first = cache.refresh_once()
        self.assertEqual(first.faults["alice"].values["cpu"], 3)

        client.statistics_response = {"result": "failure"}
        client.lveinfo_response = {"result": "failure"}
        failed = cache.refresh_once()
        self.assertEqual(failed.faults["alice"].values["cpu"], 3)
        self.assertEqual(failed.last_success_timestamp, 100.0)
        self.assertFalse(failed.last_attempt_success)


if __name__ == "__main__":
    unittest.main()

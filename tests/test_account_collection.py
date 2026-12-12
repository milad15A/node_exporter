import unittest

from cloudlinux_client import (
    AccountResourceUsage,
    CloudLinuxAccountUsage,
    CloudLinuxError,
)
from whm_api_client import Account
from account_collection import AccountCollector, SnapshotCache


def make_account(username):
    return Account(
        user=username,
        domain=username + ".example",
        suspended=False,
        diskused=None,
        disklimit=None,
        inodesused=None,
        inodeslimit=None,
        backup=None,
        owner="root",
        plan="basic",
    )


def make_usage(username, cpu):
    return AccountResourceUsage(
        user=username,
        cpu_usage_percent=cpu,
        memory_used_bytes=None,
        io_bytes_per_second=None,
        iops_per_second=None,
        entry_processes=None,
        processes=None,
    )


class FakeWHMClient:
    def __init__(self, account_sets):
        self.account_sets = list(account_sets)
        self.calls = 0

    def list_accounts(self):
        accounts = self.account_sets[min(self.calls, len(self.account_sets) - 1)]
        self.calls += 1
        return accounts


class FakeUAPIClient:
    def __init__(self, usage_by_user):
        self.usage_by_user = usage_by_user
        self.calls = []

    def list_account_usage(self, usernames):
        usernames = list(usernames)
        self.calls.append(usernames)
        return {
            username: self.usage_by_user[username]
            for username in usernames
            if username in self.usage_by_user
        }


class FakeCloudLinuxClient:
    def __init__(self, usage=None, error=None):
        self.usage = usage or {}
        self.error = error
        self.calls = 0

    def list_account_usage(self):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.usage


class FakeDetailedCloudLinuxClient:
    def __init__(self, legacy, detailed):
        self.legacy = legacy
        self.detailed = detailed
        self.calls = 0

    def collect_account_usage(self):
        self.calls += 1
        return self.legacy, self.detailed


class AccountCollectorTests(unittest.TestCase):
    def test_discovers_all_accounts_and_calls_uapi_for_each_username(self):
        whm = FakeWHMClient([[make_account("alice"), make_account("bob")]])
        uapi = FakeUAPIClient({"alice": make_usage("alice", 1), "bob": make_usage("bob", 2)})
        cloudlinux = FakeCloudLinuxClient(error=CloudLinuxError("not installed"))
        collector = AccountCollector(whm, uapi, cloudlinux)

        snapshot = collector.collect()

        self.assertEqual(uapi.calls, [["alice", "bob"]])
        self.assertEqual(sorted(snapshot.resource_usage), ["alice", "bob"])

    def test_cloudlinux_values_are_preserved_but_uapi_still_covers_every_account(self):
        whm = FakeWHMClient([[make_account("alice"), make_account("bob")]])
        uapi = FakeUAPIClient({"alice": make_usage("alice", 1), "bob": make_usage("bob", 2)})
        cloudlinux = FakeCloudLinuxClient({"alice": make_usage("alice", 9)})
        collector = AccountCollector(whm, uapi, cloudlinux)

        snapshot = collector.collect()

        self.assertEqual(uapi.calls, [["alice", "bob"]])
        self.assertEqual(snapshot.resource_usage["alice"].cpu_usage_percent, 9)
        self.assertEqual(snapshot.resource_usage["bob"].cpu_usage_percent, 2)

    def test_new_account_is_included_after_refresh(self):
        whm = FakeWHMClient([
            [make_account("alice")],
            [make_account("alice"), make_account("bob")],
        ])
        uapi = FakeUAPIClient({"alice": make_usage("alice", 1), "bob": make_usage("bob", 2)})
        cloudlinux = FakeCloudLinuxClient(error=CloudLinuxError("not installed"))
        collector = AccountCollector(whm, uapi, cloudlinux)

        first = collector.collect()
        second = collector.collect()

        self.assertEqual([account.user for account in first.accounts], ["alice"])
        self.assertEqual([account.user for account in second.accounts], ["alice", "bob"])
        self.assertEqual(uapi.calls, [["alice"], ["alice", "bob"]])

    def test_preserves_detailed_cloudlinux_snapshot_separately(self):
        whm = FakeWHMClient([[make_account("alice")]])
        uapi = FakeUAPIClient({"alice": make_usage("alice", 1)})
        detailed = CloudLinuxAccountUsage(
            user="alice",
            lve_id=20005,
            domain="alice.example",
            reseller="root",
            cpu_usage_percent=9.0,
            memory_used_bytes=None,
            io_bytes_per_second=None,
            iops_per_second=None,
            entry_processes=None,
            processes=None,
            cpu_limit_percent=100.0,
            memory_limit_bytes=None,
            io_limit_bytes_per_second=None,
            iops_limit=None,
            entry_process_limit=None,
            process_limit=None,
            mysql_cpu_usage_percent=None,
            mysql_io_bytes_per_second=None,
            mysql_cpu_limit_percent=None,
            mysql_io_limit_bytes_per_second=None,
        )
        cloudlinux = FakeDetailedCloudLinuxClient(
            {"alice": make_usage("alice", 9)},
            {"alice": detailed},
        )

        snapshot = AccountCollector(whm, uapi, cloudlinux).collect()

        self.assertEqual(cloudlinux.calls, 1)
        self.assertEqual(snapshot.resource_usage["alice"].cpu_usage_percent, 9)
        self.assertEqual(snapshot.cloudlinux_usage["alice"].lve_id, 20005)


class SnapshotCacheTests(unittest.TestCase):
    def test_cache_hit_does_not_repeat_collection_until_expiry(self):
        now = [100.0]
        whm = FakeWHMClient([[make_account("alice")], [make_account("bob")]])
        uapi = FakeUAPIClient({"alice": make_usage("alice", 1), "bob": make_usage("bob", 2)})
        collector = AccountCollector(
            whm,
            uapi,
            FakeCloudLinuxClient(error=CloudLinuxError("not installed")),
        )
        cache = SnapshotCache(collector, refresh_interval=60, clock=lambda: now[0])

        first = cache.get_snapshot()
        now[0] = 159.9
        cached = cache.get_snapshot()
        now[0] = 160.0
        refreshed = cache.get_snapshot()

        self.assertIs(first, cached)
        self.assertIsNot(first, refreshed)
        self.assertEqual(whm.calls, 2)

    def test_failed_refresh_returns_last_successful_snapshot(self):
        now = [100.0]
        whm = FakeWHMClient([[make_account("alice")]])
        uapi = FakeUAPIClient({"alice": make_usage("alice", 1)})
        collector = AccountCollector(
            whm,
            uapi,
            FakeCloudLinuxClient(error=CloudLinuxError("not installed")),
        )
        cache = SnapshotCache(collector, refresh_interval=60, clock=lambda: now[0])

        first = cache.get_snapshot()
        collector.whm_client.account_sets = [[]]
        collector.whm_client.list_accounts = lambda: (_ for _ in ()).throw(RuntimeError("WHM down"))
        now[0] = 160.0

        self.assertIs(cache.get_snapshot(), first)


if __name__ == "__main__":
    unittest.main()

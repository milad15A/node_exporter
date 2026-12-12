"""Automatic account discovery and cached account metric collection."""

import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from cloudlinux_client import (
    AccountResourceUsage,
    CloudLinuxAccountUsage,
    CloudLinuxError,
)
from uapi_resource_client import UAPIResourceError
from whm_api_client import Account


@dataclass(frozen=True)
class AccountSnapshot:
    """One consistent set of discovered accounts and resource values."""

    accounts: Tuple[Account, ...]
    resource_usage: Dict[str, AccountResourceUsage]
    cloudlinux_usage: Dict[str, CloudLinuxAccountUsage] = field(default_factory=dict)


class AccountCollector:
    """Discover accounts through WHM and collect per-account resource data."""

    def __init__(self, whm_client, uapi_client, cloudlinux_client) -> None:
        self.whm_client = whm_client
        self.uapi_client = uapi_client
        self.cloudlinux_client = cloudlinux_client

    def collect(self) -> AccountSnapshot:
        accounts: List[Account] = list(self.whm_client.list_accounts())
        usernames = [account.user for account in accounts if account.user]

        try:
            uapi_usage = self.uapi_client.list_account_usage(usernames)
        except UAPIResourceError:
            uapi_usage = {}

        try:
            collect_cloudlinux_usage = getattr(
                self.cloudlinux_client, "collect_account_usage", None
            )
            if collect_cloudlinux_usage is not None:
                cloudlinux_legacy, cloudlinux_details = collect_cloudlinux_usage()
            else:
                cloudlinux_legacy = self.cloudlinux_client.list_account_usage()
                cloudlinux_details = {}
        except CloudLinuxError:
            cloudlinux_legacy = {}
            cloudlinux_details = {}

        # CloudLinux remains the preferred source when it provides a value;
        # UAPI fills accounts that CloudLinux cannot report.
        resource_usage = dict(uapi_usage)
        resource_usage.update(cloudlinux_legacy)
        return AccountSnapshot(tuple(accounts), resource_usage, cloudlinux_details)


class SnapshotCache:
    """Thread-safe, expiring cache that retains the last good snapshot."""

    def __init__(
        self,
        collector: AccountCollector,
        refresh_interval: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if refresh_interval <= 0:
            raise ValueError("refresh_interval must be greater than zero")
        self.collector = collector
        self.refresh_interval = refresh_interval
        self.clock = clock
        self._lock = threading.Lock()
        self._snapshot: Optional[AccountSnapshot] = None
        self._refreshed_at: Optional[float] = None

    def get_snapshot(self) -> AccountSnapshot:
        now = self.clock()
        if self._is_fresh(now):
            return self._snapshot

        with self._lock:
            now = self.clock()
            if self._is_fresh(now):
                return self._snapshot
            try:
                snapshot = self.collector.collect()
            except Exception:
                if self._snapshot is not None:
                    return self._snapshot
                raise
            self._snapshot = snapshot
            self._refreshed_at = now
            return snapshot

    def _is_fresh(self, now: float) -> bool:
        return (
            self._snapshot is not None
            and self._refreshed_at is not None
            and now - self._refreshed_at < self.refresh_interval
        )

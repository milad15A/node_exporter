"""Independent historical CloudLinux LVE fault collection."""

import json
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence


FAULT_TYPES = ("cpu", "vmem", "ep", "pmem", "nproc", "io", "iops", "any")
FAULT_FIELDS = {
    "cpu": "CPUf", "vmem": "VMemF", "ep": "EPf", "pmem": "PMemF",
    "nproc": "NprocF", "io": "IOf", "iops": "IOPSf", "any": "anyF",
}
DEFAULT_STATISTICS_PATH = "/usr/sbin/cloudlinux-statistics"
DEFAULT_LVEINFO_PATH = "/usr/sbin/lveinfo"
_PERIOD_RE = re.compile(r"^(?:\d+[mhd]|today|yesterday)$")


class CloudLinuxFaultError(RuntimeError):
    pass


def _number(value: Any) -> Optional[float]:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _rows(payload: Any) -> Iterable[Mapping[str, Any]]:
    if isinstance(payload, list):
        return (row for row in payload if isinstance(row, Mapping))
    if not isinstance(payload, Mapping):
        return ()
    for key in ("users", "data", "user", "rows"):
        value = payload.get(key)
        if isinstance(value, list):
            return (row for row in value if isinstance(row, Mapping))
    return ()


def _fault_value(row: Mapping[str, Any], fault_type: str) -> Optional[float]:
    field = FAULT_FIELDS[fault_type]
    direct = row.get(field)
    if direct is not None:
        return _number(direct)
    faults = row.get("faults")
    if not isinstance(faults, Mapping):
        return None
    section = faults.get(fault_type)
    if isinstance(section, Mapping):
        for key in ("lve", "value", field):
            value = _number(section.get(key))
            if value is not None:
                return value
    return _number(faults.get(field))


@dataclass(frozen=True)
class CloudLinuxFaults:
    user: str
    values: Dict[str, float]
    lve_id: Optional[int] = None
    domain: str = ""
    reseller: str = ""


@dataclass(frozen=True)
class CloudLinuxFaultSnapshot:
    faults: Dict[str, CloudLinuxFaults] = field(default_factory=dict)
    period: str = "5m"
    window_start: Optional[float] = None
    window_end: Optional[float] = None
    last_success_timestamp: float = 0.0
    last_attempt_timestamp: float = 0.0
    last_attempt_success: bool = False


def _normalize_rows(payload: Any) -> Dict[str, CloudLinuxFaults]:
    normalized: Dict[str, CloudLinuxFaults] = {}
    for row in _rows(payload):
        user = str(row.get("username") or row.get("user") or "").strip()
        if not user:
            # lveinfo --display-username should provide a username; never
            # guess an account from a numeric ID.
            continue
        values = {
            fault_type: value
            for fault_type in FAULT_TYPES
            for value in [_fault_value(row, fault_type)]
            if value is not None
        }
        if values:
            normalized[user] = CloudLinuxFaults(
                user=user,
                values=values,
                lve_id=int(float(row["id"])) if str(row.get("id", "")).replace(".", "", 1).isdigit() else None,
                domain=str(row.get("domain") or "").strip(),
                reseller=str(row.get("reseller") or "").strip(),
            )
    return normalized


class CloudLinuxFaultClient:
    """Run historical commands; this client never calls cloudlinux-top."""

    def __init__(self, period: str = "5m", timeout: float = 10.0,
                 statistics_path: str = DEFAULT_STATISTICS_PATH,
                 lveinfo_path: str = DEFAULT_LVEINFO_PATH,
                 statistics_response: Optional[Any] = None,
                 lveinfo_response: Optional[Any] = None) -> None:
        if not _PERIOD_RE.match(period):
            raise ValueError("period must be a CloudLinux period such as 5m, 4h, today, or yesterday")
        self.period, self.timeout = period, timeout
        self.statistics_path, self.lveinfo_path = statistics_path, lveinfo_path
        self.statistics_response, self.lveinfo_response = statistics_response, lveinfo_response

    def _command(self, executable: str, args: Sequence[str], mock: Any) -> Any:
        if mock is not None:
            if isinstance(mock, str):
                return json.loads(mock)
            return mock
        result = subprocess.run([executable, *args], capture_output=True, text=True,
                                timeout=self.timeout, check=False)
        if result.returncode != 0:
            raise CloudLinuxFaultError(result.stderr.strip() or "CloudLinux fault command failed")
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise CloudLinuxFaultError("CloudLinux fault command returned invalid JSON") from exc

    def collect(self) -> Dict[str, CloudLinuxFaults]:
        try:
            payload = self._command(
                self.statistics_path,
                ["--json", "--period=" + self.period, "--limit=0", "--show", "all"],
                self.statistics_response,
            )
            if isinstance(payload, Mapping) and payload.get("result") not in (None, "success", 1, True):
                raise CloudLinuxFaultError("cloudlinux-statistics reported failure")
            faults = _normalize_rows(payload)
            if faults:
                return faults
        except (OSError, subprocess.SubprocessError, CloudLinuxFaultError, ValueError):
            pass

        payload = self._command(
            self.lveinfo_path,
            ["--json", "--period=" + self.period, "--limit=0", "--show-all", "--display-username"],
            self.lveinfo_response,
        )
        if isinstance(payload, Mapping) and payload.get("result") not in (None, "success", 1, True):
            raise CloudLinuxFaultError("lveinfo reported failure")
        faults = _normalize_rows(payload)
        if not faults:
            raise CloudLinuxFaultError("historical response contained no account fault rows")
        return faults


class CloudLinuxFaultSnapshotCache:
    """Background cache; snapshot reads never execute a command."""

    def __init__(self, client: CloudLinuxFaultClient, refresh_seconds: float = 60.0,
                 clock=time.time) -> None:
        self.client, self.refresh_seconds, self.clock = client, refresh_seconds, clock
        self._snapshot = CloudLinuxFaultSnapshot(period=client.period)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def refresh_once(self) -> CloudLinuxFaultSnapshot:
        attempted = self.clock()
        try:
            faults = self.client.collect()
        except Exception:
            with self._lock:
                self._snapshot = CloudLinuxFaultSnapshot(
                    faults=self._snapshot.faults, period=self._snapshot.period,
                    window_start=self._snapshot.window_start, window_end=self._snapshot.window_end,
                    last_success_timestamp=self._snapshot.last_success_timestamp,
                    last_attempt_timestamp=attempted, last_attempt_success=False,
                )
                return self._snapshot
        with self._lock:
            self._snapshot = CloudLinuxFaultSnapshot(
                faults=faults, period=self.client.period,
                window_start=attempted, window_end=attempted,
                last_success_timestamp=attempted, last_attempt_timestamp=attempted,
                last_attempt_success=True,
            )
            return self._snapshot

    def snapshot(self) -> CloudLinuxFaultSnapshot:
        with self._lock:
            return self._snapshot

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="cloudlinux-faults", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            self.refresh_once()
            self._stop.wait(self.refresh_seconds)

    def stop(self) -> None:
        self._stop.set()


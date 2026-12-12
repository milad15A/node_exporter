"""Client and normalizer for CloudLinux per-account LVE usage."""

import json
import os
import subprocess
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Tuple, Union


DEFAULT_CLOUDLINUX_TOP_PATH = "/usr/sbin/cloudlinux-top"


class CloudLinuxError(RuntimeError):
    """Base exception for CloudLinux collection failures."""


class CloudLinuxTimeout(CloudLinuxError):
    """Raised when CloudLinux collection exceeds its timeout."""


class CloudLinuxResponseError(CloudLinuxError):
    """Raised when CloudLinux returns an unsuccessful response."""


class CloudLinuxParseError(CloudLinuxError):
    """Raised when CloudLinux output is invalid or has an unexpected shape."""


@dataclass(frozen=True)
class AccountResourceUsage:
    """Current per-account resource usage reported by CloudLinux."""

    user: str
    cpu_usage_percent: Optional[float]
    memory_used_bytes: Optional[float]
    io_bytes_per_second: Optional[float]
    iops_per_second: Optional[float]
    entry_processes: Optional[float]
    processes: Optional[float]


@dataclass(frozen=True)
class CloudLinuxAccountUsage:
    """Detailed current LVE usage and limits from ``cloudlinux-top``.

    This model is deliberately separate from ``AccountResourceUsage``. The
    latter is the existing compatibility model also used by the UAPI path.
    """

    user: str
    lve_id: Optional[int]
    domain: str
    reseller: str
    cpu_usage_percent: Optional[float]
    memory_used_bytes: Optional[float]
    io_bytes_per_second: Optional[float]
    iops_per_second: Optional[float]
    entry_processes: Optional[float]
    processes: Optional[float]
    cpu_limit_percent: Optional[float]
    memory_limit_bytes: Optional[float]
    io_limit_bytes_per_second: Optional[float]
    iops_limit: Optional[float]
    entry_process_limit: Optional[float]
    process_limit: Optional[float]
    mysql_cpu_usage_percent: Optional[float]
    mysql_io_bytes_per_second: Optional[float]
    mysql_cpu_limit_percent: Optional[float]
    mysql_io_limit_bytes_per_second: Optional[float]


def _optional_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _optional_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _nested_float(record: Mapping[str, Any], key: str, nested_key: Optional[str] = None) -> Optional[float]:
    value = record.get(key)
    if nested_key is not None:
        if not isinstance(value, dict):
            return None
        value = value.get(nested_key)
    return _optional_float(value)


def _section(record: Mapping[str, Any], *names: str) -> Mapping[str, Any]:
    for name in names:
        value = record.get(name)
        if isinstance(value, Mapping):
            return value
    return {}


def _section_value(
    record: Mapping[str, Any],
    key: str,
    nested_key: Optional[str] = None,
) -> Optional[float]:
    value = record.get(key)
    if nested_key is not None:
        if not isinstance(value, Mapping):
            return None
        value = value.get(nested_key)
    return _optional_float(value)


def _legacy_usage(usage: CloudLinuxAccountUsage) -> AccountResourceUsage:
    return AccountResourceUsage(
        user=usage.user,
        cpu_usage_percent=usage.cpu_usage_percent,
        memory_used_bytes=usage.memory_used_bytes,
        io_bytes_per_second=usage.io_bytes_per_second,
        iops_per_second=usage.iops_per_second,
        entry_processes=usage.entry_processes,
        processes=usage.processes,
    )


def normalize_cloudlinux_account_usage(
    raw_user: Mapping[str, Any],
) -> Optional[CloudLinuxAccountUsage]:
    """Normalize one current CloudLinux account record.

    ``cloudlinux-top`` uses ``limit`` in current releases; ``limits`` is
    accepted defensively because historical CloudLinux output uses that name.
    """

    user = str(raw_user.get("username") or "").strip()
    if not user:
        return None

    usage = _section(raw_user, "usage")
    limits = _section(raw_user, "limit", "limits")
    usage_cpu = _section(usage, "cpu")
    usage_io = _section(usage, "io")
    limit_cpu = _section(limits, "cpu")
    limit_io = _section(limits, "io")

    return CloudLinuxAccountUsage(
        user=user,
        lve_id=_optional_int(raw_user.get("id")),
        domain=str(raw_user.get("domain") or "").strip(),
        reseller=str(raw_user.get("reseller") or "").strip(),
        cpu_usage_percent=_section_value(usage_cpu, "all"),
        memory_used_bytes=_section_value(usage, "mem"),
        io_bytes_per_second=_section_value(usage_io, "all"),
        iops_per_second=_section_value(usage, "iops"),
        entry_processes=_section_value(usage, "ep"),
        processes=_section_value(usage, "pno"),
        cpu_limit_percent=_section_value(limit_cpu, "all"),
        memory_limit_bytes=_section_value(limits, "mem"),
        io_limit_bytes_per_second=_section_value(limit_io, "all"),
        iops_limit=_section_value(limits, "iops"),
        entry_process_limit=_section_value(limits, "ep"),
        process_limit=_section_value(limits, "pno"),
        mysql_cpu_usage_percent=_section_value(usage_cpu, "mysql"),
        mysql_io_bytes_per_second=_section_value(usage_io, "mysql"),
        mysql_cpu_limit_percent=_section_value(limit_cpu, "mysql"),
        mysql_io_limit_bytes_per_second=_section_value(limit_io, "mysql"),
    )


def normalize_account_usage(raw_user: Mapping[str, Any]) -> Optional[AccountResourceUsage]:
    """Normalize one CloudLinux ``cloudlinux-top --json`` user record."""
    detailed = normalize_cloudlinux_account_usage(raw_user)
    return None if detailed is None else _legacy_usage(detailed)


class CloudLinuxClient:
    """Fetch current per-account usage from CloudLinux LVE statistics."""

    def __init__(
        self,
        executable: str = DEFAULT_CLOUDLINUX_TOP_PATH,
        timeout: float = 10.0,
        mock_response: Optional[Union[str, Dict[str, Any]]] = None,
        mock_response_path: Optional[str] = None,
    ) -> None:
        if timeout <= 0:
            raise ValueError("timeout must be greater than zero")
        if mock_response is not None and mock_response_path is not None:
            raise ValueError("provide either mock_response or mock_response_path, not both")

        if os.name == "nt" and mock_response is None and mock_response_path is None:
            mock_response_path = default_mock_response_path()

        self.executable = executable
        self.timeout = timeout
        self.mock_response = mock_response
        self.mock_response_path = mock_response_path

    def _load_response(self) -> Dict[str, Any]:
        if self.mock_response is not None:
            response = self.mock_response
            if isinstance(response, str):
                try:
                    parsed = json.loads(response)
                except json.JSONDecodeError as exc:
                    raise CloudLinuxParseError("mock CloudLinux response is not valid JSON") from exc
            else:
                parsed = response
            if not isinstance(parsed, dict):
                raise CloudLinuxParseError("mock CloudLinux response must be a JSON object")
            return parsed

        if self.mock_response_path is not None:
            try:
                with open(self.mock_response_path, "r", encoding="utf-8") as response_file:
                    parsed = json.load(response_file)
            except OSError as exc:
                raise CloudLinuxError("unable to read mock CloudLinux response") from exc
            except json.JSONDecodeError as exc:
                raise CloudLinuxParseError("mock CloudLinux response is not valid JSON") from exc
            if not isinstance(parsed, dict):
                raise CloudLinuxParseError("mock CloudLinux response must be a JSON object")
            return parsed

        command = [self.executable, "--json", "--max", "0"]
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise CloudLinuxTimeout(
                "CloudLinux usage collection timed out after {} seconds".format(self.timeout)
            ) from exc
        except OSError as exc:
            raise CloudLinuxError("unable to execute CloudLinux usage command") from exc

        if result.returncode != 0:
            error = result.stderr.strip() or "unknown CloudLinux command failure"
            raise CloudLinuxResponseError(
                "CloudLinux usage command failed with exit code {}: {}".format(
                    result.returncode, error
                )
            )
        if not result.stdout.strip():
            raise CloudLinuxParseError("CloudLinux usage command returned an empty response")

        try:
            parsed = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise CloudLinuxParseError("CloudLinux usage command returned invalid JSON") from exc
        if not isinstance(parsed, dict):
            raise CloudLinuxParseError("CloudLinux response must be a JSON object")
        return parsed

    def list_account_usage(self) -> Dict[str, AccountResourceUsage]:
        response = self._load_response()
        legacy, _ = self._normalize_response(response)
        return legacy

    def collect_account_usage(
        self,
    ) -> Tuple[Dict[str, AccountResourceUsage], Dict[str, CloudLinuxAccountUsage]]:
        """Collect legacy-compatible and detailed data in one command call."""
        response = self._load_response()
        return self._normalize_response(response)

    @staticmethod
    def _normalize_response(
        response: Mapping[str, Any],
    ) -> Tuple[Dict[str, AccountResourceUsage], Dict[str, CloudLinuxAccountUsage]]:
        if response.get("result") != "success":
            raise CloudLinuxResponseError(
                str(response.get("result") or "CloudLinux returned an unsuccessful response")
            )

        users = response.get("users")
        if not isinstance(users, list):
            raise CloudLinuxParseError("CloudLinux response users must be a list")

        legacy: Dict[str, AccountResourceUsage] = {}
        detailed: Dict[str, CloudLinuxAccountUsage] = {}
        for raw_user in users:
            if not isinstance(raw_user, dict):
                raise CloudLinuxParseError("CloudLinux response contains an invalid user record")
            usage = normalize_cloudlinux_account_usage(raw_user)
            if usage is not None:
                detailed[usage.user] = usage
                legacy[usage.user] = _legacy_usage(usage)
        return legacy, detailed


def default_mock_response_path() -> Optional[str]:
    if os.name != "nt":
        return None
    return os.path.join(os.path.dirname(__file__), "mocks", "cloudlinux_top.json")

"""Client and normalizer for CloudLinux per-account LVE usage."""

import json
import os
import subprocess
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Union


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


def _optional_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _nested_float(record: Mapping[str, Any], key: str, nested_key: Optional[str] = None) -> Optional[float]:
    value = record.get(key)
    if nested_key is not None:
        if not isinstance(value, dict):
            return None
        value = value.get(nested_key)
    return _optional_float(value)


def normalize_account_usage(raw_user: Mapping[str, Any]) -> Optional[AccountResourceUsage]:
    """Normalize one CloudLinux ``cloudlinux-top --json`` user record."""

    user = str(raw_user.get("username") or "").strip()
    if not user:
        return None

    usage = raw_user.get("usage")
    if not isinstance(usage, dict):
        usage = {}

    return AccountResourceUsage(
        user=user,
        cpu_usage_percent=_nested_float(usage, "cpu", "all"),
        memory_used_bytes=_nested_float(usage, "mem"),
        io_bytes_per_second=_nested_float(usage, "io", "all"),
        iops_per_second=_nested_float(usage, "iops"),
        entry_processes=_nested_float(usage, "ep"),
        processes=_nested_float(usage, "pno"),
    )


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
        if response.get("result") != "success":
            raise CloudLinuxResponseError(
                str(response.get("result") or "CloudLinux returned an unsuccessful response")
            )

        users = response.get("users")
        if not isinstance(users, list):
            raise CloudLinuxParseError("CloudLinux response users must be a list")

        normalized: Dict[str, AccountResourceUsage] = {}
        for raw_user in users:
            if not isinstance(raw_user, dict):
                raise CloudLinuxParseError("CloudLinux response contains an invalid user record")
            usage = normalize_account_usage(raw_user)
            if usage is not None:
                normalized[usage.user] = usage
        return normalized


def default_mock_response_path() -> Optional[str]:
    if os.name != "nt":
        return None
    return os.path.join(os.path.dirname(__file__), "mocks", "cloudlinux_top.json")

"""Client and normalizer for cPanel UAPI per-account resource usage."""

import json
import os
import subprocess
from typing import Any, Dict, Iterable, Mapping, Optional

from cloudlinux_client import AccountResourceUsage


DEFAULT_UAPI_PATH = "/usr/local/cpanel/bin/uapi"
RESOURCE_IDS = {
    "lvecpu": "cpu_usage_percent",
    "lvememphy": "memory_used_bytes",
    "lveio": "io_bytes_per_second",
    "lveiops": "iops_per_second",
    "lveep": "entry_processes",
    "lvenproc": "processes",
}


class UAPIResourceError(RuntimeError):
    """Base exception for UAPI resource collection failures."""


class UAPIResourceParseError(UAPIResourceError):
    """Raised when UAPI returns an invalid or unexpected response."""


def _optional_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def normalize_uapi_usage(username: str, raw_metrics: Any) -> AccountResourceUsage:
    """Normalize UAPI ``ResourceUsage.get_usages`` data for one account."""
    user = str(username or "").strip()
    if not user:
        raise UAPIResourceParseError("UAPI usage response has no username")
    if not isinstance(raw_metrics, list):
        raise UAPIResourceParseError("UAPI usage data must be a list")

    values: Dict[str, Optional[float]] = {field: None for field in RESOURCE_IDS.values()}
    for metric in raw_metrics:
        if not isinstance(metric, Mapping):
            continue
        field = RESOURCE_IDS.get(str(metric.get("id") or ""))
        if field is not None:
            values[field] = _optional_float(metric.get("usage"))
    return AccountResourceUsage(user=user, **values)


class UAPIResourceClient:
    """Fetch current resource usage for cPanel accounts through UAPI."""

    def __init__(
        self,
        executable: str = DEFAULT_UAPI_PATH,
        timeout: float = 10.0,
        mock_responses: Optional[Mapping[str, Any]] = None,
        mock_response_path: Optional[str] = None,
    ) -> None:
        if timeout <= 0:
            raise ValueError("timeout must be greater than zero")
        if mock_responses is not None and mock_response_path is not None:
            raise ValueError("provide either mock_responses or mock_response_path, not both")
        if os.name == "nt" and mock_responses is None and mock_response_path is None:
            mock_response_path = default_mock_response_path()
        self.executable = executable
        self.timeout = timeout
        self.mock_responses = mock_responses
        self.mock_response_path = mock_response_path

    def _load_mock_responses(self) -> Mapping[str, Any]:
        if self.mock_responses is not None:
            return self.mock_responses
        try:
            with open(self.mock_response_path, "r", encoding="utf-8") as response_file:
                parsed = json.load(response_file)
        except OSError as exc:
            raise UAPIResourceError("unable to read mock UAPI response") from exc
        except json.JSONDecodeError as exc:
            raise UAPIResourceParseError("mock UAPI response is not valid JSON") from exc
        if not isinstance(parsed, Mapping):
            raise UAPIResourceParseError("mock UAPI response must be an object")
        return parsed

    def _load_response(self, username: str) -> Mapping[str, Any]:
        if self.mock_responses is not None or self.mock_response_path is not None:
            response = self._load_mock_responses().get(username)
            if not isinstance(response, Mapping):
                raise UAPIResourceError("no UAPI fixture exists for account {}".format(username))
            return response

        command = [self.executable, "--user", username, "--output=json", "ResourceUsage", "get_usages"]
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=self.timeout, check=False)
        except subprocess.TimeoutExpired as exc:
            raise UAPIResourceError("UAPI resource collection timed out for {}".format(username)) from exc
        except OSError as exc:
            raise UAPIResourceError("unable to execute UAPI for {}".format(username)) from exc
        if result.returncode != 0:
            error = result.stderr.strip() or "unknown UAPI command failure"
            raise UAPIResourceError("UAPI failed for {}: {}".format(username, error))
        if not result.stdout.strip():
            raise UAPIResourceParseError("UAPI returned an empty response for {}".format(username))
        try:
            response = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise UAPIResourceParseError("UAPI returned invalid JSON for {}".format(username)) from exc
        if not isinstance(response, Mapping):
            raise UAPIResourceParseError("UAPI response must be an object")
        return response

    def get_account_usage(self, username: str) -> AccountResourceUsage:
        response = self._load_response(username)
        result = response.get("result")
        if not isinstance(result, Mapping):
            raise UAPIResourceParseError("UAPI response has no result object")
        if result.get("status") != 1:
            errors = result.get("errors") or ["UAPI returned an unsuccessful response"]
            raise UAPIResourceError(str(errors[0]))
        return normalize_uapi_usage(username, result.get("data"))

    def list_account_usage(self, usernames: Iterable[str]) -> Dict[str, AccountResourceUsage]:
        """Collect usage for each account, skipping accounts UAPI cannot serve."""
        normalized: Dict[str, AccountResourceUsage] = {}
        for username in usernames:
            username = str(username or "").strip()
            if not username:
                continue
            try:
                usage = self.get_account_usage(username)
            except UAPIResourceError:
                continue
            normalized[usage.user] = usage
        return normalized


def default_mock_response_path() -> Optional[str]:
    if os.name != "nt":
        return None
    return os.path.join(os.path.dirname(__file__), "mocks", "uapi_resource_usage.json")

"""Client and response normalization for the local WHM API 1 command.

The production path executes cPanel's local ``whmapi1`` binary.  Windows
development can inject a JSON response or read one from a fixture file, so
the client can be exercised without access to a WHM server.
"""

import json
import os
import subprocess
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Union


DEFAULT_WHMAPI1_PATH = "/usr/local/cpanel/bin/whmapi1"


class WHMAPIError(RuntimeError):
    """Base exception for WHM API collection failures."""


class WHMAPITimeout(WHMAPIError):
    """Raised when the WHM API command does not finish in time."""


class WHMAPIResponseError(WHMAPIError):
    """Raised when WHM returns an unsuccessful API response."""


class WHMAPIParseError(WHMAPIError):
    """Raised when WHM output is not valid or has an unexpected shape."""


@dataclass(frozen=True)
class Account:
    """Normalized account data returned by WHM ``listaccts``."""

    user: str
    domain: str
    suspended: bool
    diskused: Optional[float]
    disklimit: Optional[float]
    inodesused: Optional[int]
    inodeslimit: Optional[int]
    backup: Optional[bool]
    owner: str
    plan: str


def _text(value: Any) -> str:
    """Return a trimmed string while keeping missing values empty."""

    if value is None:
        return ""
    return str(value).strip()


def _optional_bool(value: Any) -> Optional[bool]:
    """Normalize common WHM boolean representations."""

    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0

    normalized = str(value).strip().lower()
    if normalized in {"1", "true", "yes", "on", "enabled", "enable"}:
        return True
    if normalized in {"0", "false", "no", "off", "disabled", "disable"}:
        return False
    return None


def _optional_int(value: Any) -> Optional[int]:
    """Normalize an integer field, returning None for absent/unlimited data."""

    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return int(value)

    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return None


def _optional_bytes(value: Any) -> Optional[float]:
    """Normalize WHM size values to bytes.

    ``listaccts`` commonly returns values such as ``12.5M`` or
    ``unlimited``. Bare numeric values are treated as bytes because the
    normalized model is intended for byte-based Prometheus metrics.
    """

    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)

    raw = str(value).strip().lower()
    if raw in {"unlimited", "none", "n/a", "na", "-"}:
        return None

    suffixes = {
        "kib": 1024.0,
        "kb": 1024.0,
        "k": 1024.0,
        "mib": 1024.0 ** 2,
        "mb": 1024.0 ** 2,
        "m": 1024.0 ** 2,
        "gib": 1024.0 ** 3,
        "gb": 1024.0 ** 3,
        "g": 1024.0 ** 3,
        "tib": 1024.0 ** 4,
        "tb": 1024.0 ** 4,
        "t": 1024.0 ** 4,
        "pib": 1024.0 ** 5,
        "pb": 1024.0 ** 5,
        "p": 1024.0 ** 5,
        "b": 1.0,
    }

    for suffix in sorted(suffixes, key=len, reverse=True):
        if raw.endswith(suffix):
            number = raw[:-len(suffix)].strip()
            try:
                return float(number) * suffixes[suffix]
            except ValueError:
                return None

    try:
        return float(raw)
    except ValueError:
        return None


def normalize_account(raw_account: Dict[str, Any]) -> Account:
    """Convert one raw ``listaccts`` record into the normalized model."""

    user = _text(raw_account.get("user"))
    if not user:
        raise WHMAPIParseError("WHM listaccts returned an account without a user")

    return Account(
        user=user,
        domain=_text(raw_account.get("domain")),
        suspended=bool(_optional_bool(raw_account.get("suspended"))),
        diskused=_optional_bytes(raw_account.get("diskused")),
        disklimit=_optional_bytes(raw_account.get("disklimit")),
        inodesused=_optional_int(raw_account.get("inodesused")),
        inodeslimit=_optional_int(raw_account.get("inodeslimit")),
        backup=_optional_bool(raw_account.get("backup")),
        owner=_text(raw_account.get("owner")),
        plan=_text(raw_account.get("plan")),
    )


class WHMAPIClient:
    """Fetch and normalize accounts from WHM API 1.

    ``mock_response`` or ``mock_response_path`` can be supplied for local
    development and tests. When either is set, no subprocess is executed.
    """

    def __init__(
        self,
        executable: str = DEFAULT_WHMAPI1_PATH,
        timeout: float = 30.0,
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
                    raise WHMAPIParseError("mock WHM response is not valid JSON") from exc
            else:
                parsed = response
            if not isinstance(parsed, dict):
                raise WHMAPIParseError("mock WHM response must be a JSON object")
            return parsed

        if self.mock_response_path is not None:
            try:
                with open(self.mock_response_path, "r", encoding="utf-8") as response_file:
                    parsed = json.load(response_file)
            except OSError as exc:
                raise WHMAPIError("unable to read mock WHM response") from exc
            except json.JSONDecodeError as exc:
                raise WHMAPIParseError("mock WHM response is not valid JSON") from exc
            if not isinstance(parsed, dict):
                raise WHMAPIParseError("mock WHM response must be a JSON object")
            return parsed

        command = [self.executable, "--output=json", "listaccts"]
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise WHMAPITimeout(
                "WHM listaccts timed out after {} seconds".format(self.timeout)
            ) from exc
        except OSError as exc:
            raise WHMAPIError("unable to execute WHM API command") from exc

        if result.returncode != 0:
            error = result.stderr.strip() or "unknown WHM API command failure"
            raise WHMAPIResponseError(
                "WHM listaccts failed with exit code {}: {}".format(result.returncode, error)
            )
        if not result.stdout.strip():
            raise WHMAPIParseError("WHM listaccts returned an empty response")

        try:
            parsed = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise WHMAPIParseError("WHM listaccts returned invalid JSON") from exc
        if not isinstance(parsed, dict):
            raise WHMAPIParseError("WHM listaccts response must be a JSON object")
        return parsed

    @staticmethod
    def _account_records(response: Dict[str, Any]) -> List[Dict[str, Any]]:
        metadata = response.get("metadata")
        if isinstance(metadata, dict) and metadata.get("result") in {0, "0", False}:
            reason = metadata.get("reason") or "WHM returned an unsuccessful response"
            raise WHMAPIResponseError(str(reason))

        data = response.get("data")
        if not isinstance(data, dict):
            raise WHMAPIParseError("WHM listaccts response has no data object")

        accounts = data.get("acct", [])
        if accounts is None:
            return []
        if not isinstance(accounts, list):
            raise WHMAPIParseError("WHM listaccts data.acct must be a list")
        if not all(isinstance(account, dict) for account in accounts):
            raise WHMAPIParseError("WHM listaccts contains an invalid account record")
        return accounts

    def list_accounts(self) -> List[Account]:
        """Return all accounts from WHM ``listaccts`` in normalized form."""

        response = self._load_response()
        return [normalize_account(account) for account in self._account_records(response)]


def default_mock_response_path() -> Optional[str]:
    """Return the bundled mock path when running from Windows development."""

    if os.name != "nt":
        return None
    return os.path.join(os.path.dirname(__file__), "mocks", "listaccts.json")

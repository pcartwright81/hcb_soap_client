"""Connect to HCB soap api."""

from __future__ import annotations

import logging
import math
from typing import TYPE_CHECKING, Final, Self

import aiohttp

from ._soap import (
    _build_soap_envelope,
    _parse_response_async,
    _parse_school_id,
    _require_non_empty,
    _require_non_empty_secret,
)
from ._transport import (
    APP_VERSION,
    DEFAULT_HEADERS,
    DEFAULT_TIMEOUT,
    DEFAULT_URL,
    _check_response,
    _PublicOnlyResolver,
    _read_bounded,
    _validate_url,
)
from .account_response import AccountResponse
from .exceptions import (
    ConnectionErrorKind,
    HcbApiError,
    HcbConnectionError,
    HcbHttpError,
    HcbParseError,
    HcbResponseTooLargeError,
    HcbStatusError,
)
from .stop_response import StopResponse

if TYPE_CHECKING:
    from types import TracebackType

_LOGGER = logging.getLogger(__name__)

__all__ = [
    "APP_VERSION",
    "DEFAULT_HEADERS",
    "DEFAULT_TIMEOUT",
    "DEFAULT_URL",
    "ConnectionErrorKind",
    "HcbApiError",
    "HcbConnectionError",
    "HcbHttpError",
    "HcbParseError",
    "HcbResponseTooLargeError",
    "HcbSoapClient",
    "HcbStatusError",
]


def _validate_timeout(timeout: aiohttp.ClientTimeout) -> aiohttp.ClientTimeout:
    """Validate that timeout is a ClientTimeout with positive finite values."""
    if not isinstance(timeout, aiohttp.ClientTimeout):
        msg = "timeout must be an aiohttp.ClientTimeout instance."
        raise TypeError(msg)
    for field_val in (
        timeout.total,
        timeout.connect,
        timeout.sock_connect,
        timeout.sock_read,
    ):
        if field_val is not None and (not math.isfinite(field_val) or field_val <= 0):
            msg = "timeout values must be positive finite numbers or None."
            raise ValueError(msg)
    return timeout


class HcbSoapClient:
    """Define soap client."""

    AM_ID: Final[str] = "55632A13-35C5-4169-B872-F5ABDC25DF6A"
    MID_ID: Final[str] = "27AADCA0-6D7E-4247-A80F-7847C448EEED"
    PM_ID: Final[str] = "6E7A050E-0295-4200-8EDC-3611BB5DE1C1"

    def __init__(
        self,
        url: str | None = None,
        session: aiohttp.ClientSession | None = None,
        *,
        allow_custom_endpoint: bool = False,
        allow_private_endpoints: bool = False,
        timeout: aiohttp.ClientTimeout = DEFAULT_TIMEOUT,
    ) -> None:
        """Create an instance of the client."""
        self._timeout = _validate_timeout(timeout)
        self._url = _validate_url(
            DEFAULT_URL if url is None else url,
            allow_custom_endpoint=allow_custom_endpoint,
            allow_private_endpoints=allow_private_endpoints,
        )
        self._allow_private_endpoints = allow_private_endpoints
        self._session = session
        self._owns_session = session is None
        self._closed = False
        if (
            session is not None
            and allow_custom_endpoint
            and not allow_private_endpoints
        ):
            _LOGGER.warning(
                "Caller-provided session bypasses DNS-level private IP enforcement "
                "for custom endpoints; ensure the session connector validates "
                "resolved addresses."
            )

    def _create_owned_session(self) -> aiohttp.ClientSession:
        """Create an owned aiohttp session with SSRF-hardened DNS resolution."""
        connector = aiohttp.TCPConnector(
            resolver=None if self._allow_private_endpoints else _PublicOnlyResolver(),
        )
        return aiohttp.ClientSession(
            connector=connector,
            timeout=self._timeout,
            cookie_jar=aiohttp.DummyCookieJar(),
        )

    async def __aenter__(self) -> Self:
        """Enter async context manager."""
        if self._owns_session:
            if self._closed:
                msg = "Client session is closed."
                raise RuntimeError(msg)
            if self._session is not None and not self._session.closed:
                msg = "Client session is already open."
                raise RuntimeError(msg)
            self._session = self._create_owned_session()
        elif self._session is not None and self._session.closed:
            msg = "Client session is closed."
            raise RuntimeError(msg)
        return self

    async def close(self) -> None:
        """Close an owned HTTP session."""
        if self._owns_session:
            self._closed = True
            if self._session is not None:
                session = self._session
                self._session = None
                await session.close()

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Exit async context manager and close owned session."""
        await self.close()

    async def _post(
        self,
        session: aiohttp.ClientSession,
        method: str,
        payload: bytes,
        headers: dict[str, str],
    ) -> bytes:
        """Execute a POST request and return bounded response bytes."""
        _LOGGER.debug("Sending SOAP request: method=%s", method)
        try:
            async with session.post(
                self._url,
                data=payload,
                headers=headers,
                allow_redirects=False,
                auto_decompress=False,
                timeout=self._timeout,
            ) as response:
                _check_response(response, method)
                return await _read_bounded(response)
        except TimeoutError:
            _LOGGER.warning("SOAP request timed out: method=%s", method)
            msg = "API request failed due to a network or timeout error."
            raise HcbConnectionError(msg, error_kind="timeout") from None
        except aiohttp.ClientSSLError as err:
            _LOGGER.warning(
                "SOAP request failed TLS verification: method=%s error_type=%s",
                method,
                type(err).__name__,
            )
            msg = "API request failed due to a TLS error."
            raise HcbConnectionError(msg, error_kind="tls") from None
        except aiohttp.ClientError as err:
            if self._closed or session.closed:
                msg = "Client session is closed."
                raise RuntimeError(msg) from None
            _LOGGER.warning(
                "SOAP request failed due to transport error: method=%s error_type=%s",
                method,
                type(err).__name__,
            )
            msg = "API request failed due to a network or timeout error."
            raise HcbConnectionError(msg, error_kind="network") from None
        except RuntimeError:
            if self._closed or session.closed:
                msg = "Client session is closed."
                raise RuntimeError(msg) from None
            raise

    async def _request(self, method: str, params: list[tuple[str, str]]) -> bytes:
        """Make a SOAP request and return the response bytes."""
        if self._closed:
            msg = "Client session is closed."
            raise RuntimeError(msg)

        payload = _build_soap_envelope(method, params)
        headers = {
            **DEFAULT_HEADERS,
            "soapaction": f"http://tempuri.org/ISynoviaApi/{method}",
        }

        session = self._session
        if session is not None:
            if session.closed:
                msg = "Client session is closed."
                raise RuntimeError(msg)
            return await self._post(session, method, payload, headers)

        _LOGGER.debug(
            "Creating ephemeral HTTP session for SOAP request: method=%s; "
            "use 'async with HcbSoapClient()' to reuse connections.",
            method,
        )
        async with self._create_owned_session() as ephemeral_session:
            return await self._post(ephemeral_session, method, payload, headers)

    async def get_school_id(self, school_code: str) -> str:
        """Return the school ID from the api."""
        school_code = _require_non_empty(school_code, "school_code")
        response_bytes = await self._request("s1100", [("P1", school_code)])
        return await _parse_response_async(
            response_bytes, _parse_school_id, method="s1100"
        )

    async def get_parent_info(
        self, school_id: str, username: str, password: str
    ) -> AccountResponse:
        """Return the user info from the api."""
        school_id = _require_non_empty(school_id, "school_id")
        username = _require_non_empty(username, "username")
        password = _require_non_empty_secret(password, "password")
        params = [
            ("P1", school_id),
            ("P2", username),
            ("P3", password),
            ("P4", "LookupItem_Source_Android"),
            ("P5", "Android"),
            ("P6", APP_VERSION),
            ("P7", ""),
        ]
        response_bytes = await self._request("s1157", params)
        return await _parse_response_async(
            response_bytes,
            AccountResponse.from_api_root,
            method="s1157",
        )

    async def get_stop_info(
        self, school_id: str, parent_id: str, student_id: str, time_of_day_id: str
    ) -> StopResponse:
        """Return the bus stop info from the api."""
        school_id = _require_non_empty(school_id, "school_id")
        parent_id = _require_non_empty(parent_id, "parent_id")
        student_id = _require_non_empty(student_id, "student_id")
        time_of_day_id = _require_non_empty(time_of_day_id, "time_of_day_id")
        params = [
            ("P1", school_id),
            ("P2", parent_id),
            ("P3", student_id),
            ("P4", time_of_day_id),
            ("P5", "true"),
            ("P6", "false"),
            ("P7", "10"),
            ("P8", "14"),
            ("P9", "english"),
        ]
        response_bytes = await self._request("s1158", params)
        return await _parse_response_async(
            response_bytes,
            StopResponse.from_api_root,
            method="s1158",
        )

"""Connect to HCB soap api."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import unicodedata
import zlib
from types import MappingProxyType
from typing import TYPE_CHECKING, Self
from urllib.parse import urlsplit

import aiohttp
from lxml import etree
from lxml.builder import ElementMaker
from pydantic import ValidationError

from ._parsing import (
    MAX_RESPONSE_BYTES,
    NSMAP,
    SOAP_NS,
    TEMPURI_NS,
    ApiStatusError,
    SoapFaultError,
    parse_soap_envelope,
    xpath_attr,
)
from .account_response import AccountResponse
from .stop_response import StopResponse

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from types import TracebackType

    from lxml.etree import _Element

_LOGGER = logging.getLogger(__name__)

# App version used in headers and parameters
APP_VERSION = "3.6.0"
DEFAULT_URL = "https://api.synovia.com/SynoviaApi.svc"
DEFAULT_TIMEOUT = aiohttp.ClientTimeout(total=30, connect=10, sock_read=15)
_READ_CHUNK_SIZE = 64 * 1024  # 64 KiB
_THREAD_PARSE_THRESHOLD = 64 * 1024  # 64 KiB
_MAX_COMPRESSED_BYTES = MAX_RESPONSE_BYTES
_MAX_PARAM_LEN = 4096
_MAX_STATUS_CODE_LEN = 32
_HTTP_OK_MIN = 200
_HTTP_OK_MAX = 300
_FORBIDDEN_UNICODE_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co"})

# Element makers for different namespaces
SOAP = ElementMaker(namespace=SOAP_NS, nsmap={"soap": SOAP_NS})
TEMPURI = ElementMaker(namespace=TEMPURI_NS, nsmap={None: TEMPURI_NS})

# Pre-compiled anchored XPath expressions
_CUSTOMER_ID_XPATH = etree.XPath(
    "./api:ValidateCustomerAccountNumber/api:Customer/@ID", namespaces=NSMAP
)

DEFAULT_HEADERS: Mapping[str, str] = MappingProxyType(
    {
        "app-version": APP_VERSION,
        "app-name": "hctb",
        "client-version": APP_VERSION,
        "user-agent": f"hctb/{APP_VERSION} App-Press/{APP_VERSION}",
        "cache-control": "no-cache",
        "content-type": "text/xml; charset=utf-8",
        "accept-encoding": "gzip",
    }
)


class HcbApiError(Exception):
    """Base exception raised when the HCB API returns an error."""

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        api_status_code: str | None = None,
    ) -> None:
        """Initialize the exception."""
        super().__init__(message)
        self.status_code = status_code
        self.api_status_code = api_status_code


class HcbConnectionError(HcbApiError):
    """Exception raised on network, TLS, or timeout errors."""


class HcbHttpError(HcbApiError):
    """Exception raised when the server returns a non-2xx HTTP status."""


class HcbResponseTooLargeError(HcbApiError):
    """Exception raised when a response exceeds MAX_RESPONSE_BYTES."""


class HcbStatusError(HcbApiError):
    """Exception raised when the API returns a SOAP Fault or non-zero Status code."""


class HcbParseError(HcbApiError):
    """Exception raised when the API response cannot be parsed or validated."""


def _has_forbidden_url_chars(url: str) -> bool:
    """Return True if the URL has control, format, whitespace, or delimiter chars."""
    return any(
        ch in "?#\\"
        or ch.isspace()
        or unicodedata.category(ch) in _FORBIDDEN_UNICODE_CATEGORIES
        for ch in url
    )


def _is_non_global_host(hostname: str) -> bool:
    """Return True for localhost or non-global IP literals."""
    if hostname == "localhost" or hostname.endswith(".localhost"):
        return True
    try:
        addr = ipaddress.ip_address(hostname)
    except ValueError:
        return False
    return not addr.is_global


def _validate_url(
    url: str,
    *,
    allow_custom_endpoint: bool,
    allow_private_endpoints: bool = False,
) -> str:
    """Validate an endpoint without including its contents in error messages."""
    if not isinstance(url, str) or not url or _has_forbidden_url_chars(url):
        msg = (
            "API endpoints require HTTPS and must not contain credentials, "
            "queries, fragments, control characters, or whitespace."
        )
        raise ValueError(msg)
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        msg = "Invalid API endpoint."
        raise ValueError(msg) from None

    path_segments = parsed.path.split("/")
    if (
        parsed.scheme != "https"
        or not hostname
        or parsed.netloc.endswith(":")
        or port == 0
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or "." in path_segments
        or ".." in path_segments
    ):
        msg = (
            "API endpoints require HTTPS and must not contain credentials, "
            "queries, fragments, empty ports, or dot-segments."
        )
        raise ValueError(msg)
    if not allow_custom_endpoint and (
        hostname != "api.synovia.com"
        or port not in (None, 443)
        or parsed.path != "/SynoviaApi.svc"
    ):
        msg = "Custom API endpoints require allow_custom_endpoint=True."
        raise ValueError(msg)
    if (
        allow_custom_endpoint
        and not allow_private_endpoints
        and _is_non_global_host(hostname)
    ):
        msg = "Private, loopback, and link-local API endpoints are not allowed."
        raise ValueError(msg)
    return url


def _sanitize_status_code(raw: str) -> str:
    """Return a bounded printable ASCII status code or a safe placeholder."""
    if len(raw) <= _MAX_STATUS_CODE_LEN and raw.isascii() and raw.isprintable():
        return raw
    return "<invalid>"


def _parse_response[T](
    response_bytes: bytes,
    parser: Callable[[_Element], T],
    *,
    method: str,
) -> T:
    """Parse XML safely, verify SOAP/API status, and hide raw payloads on error."""
    try:
        api_root = parse_soap_envelope(response_bytes, expected_method=method)
    except SoapFaultError:
        _LOGGER.warning("SOAP API returned a Fault element: method=%s", method)
        msg = "SOAP API returned a fault."
        raise HcbStatusError(msg) from None
    except ApiStatusError as err:
        safe_code = _sanitize_status_code(err.code)
        _LOGGER.warning(
            "SOAP API returned non-success status code: method=%s code=%s",
            method,
            safe_code,
        )
        msg = "API returned a non-success status."
        raise HcbStatusError(msg, api_status_code=safe_code) from None
    except etree.XMLSyntaxError, ValueError, OverflowError:
        _LOGGER.warning("Failed to parse SOAP XML response: method=%s", method)
        msg = "Unable to parse API response."
        raise HcbParseError(msg) from None

    try:
        return parser(api_root)
    except ValidationError as err:
        fields = [
            f"{'.'.join(str(p) for p in e['loc'])}:{e['type']}"
            for e in err.errors(include_url=False, include_input=False)
        ]
        _LOGGER.warning(
            "Failed to validate SOAP response payload: method=%s errors=%s",
            method,
            ",".join(fields[:10]),
        )
        msg = "Unable to parse API response."
        raise HcbParseError(msg) from None
    except etree.XMLSyntaxError, ValueError, OverflowError:
        _LOGGER.warning("Failed to validate SOAP response payload: method=%s", method)
        msg = "Unable to parse API response."
        raise HcbParseError(msg) from None


async def _parse_response_async[T](
    response_bytes: bytes,
    parser: Callable[[_Element], T],
    *,
    method: str,
) -> T:
    """Parse response bytes, offloading large payloads to a worker thread."""
    if len(response_bytes) >= _THREAD_PARSE_THRESHOLD:
        return await asyncio.to_thread(
            _parse_response, response_bytes, parser, method=method
        )
    return _parse_response(response_bytes, parser, method=method)


def _parse_school_id(api_root: _Element) -> str:
    """Extract the district ID from a validated SynoviaApi XML element."""
    school_id = xpath_attr(api_root, _CUSTOMER_ID_XPATH).strip()
    if not school_id:
        msg = "Missing Customer ID in API response."
        raise ValueError(msg)
    return school_id


def _require_non_empty(value: str, field_name: str) -> str:
    """Validate that a required string parameter is present and non-blank."""
    if not isinstance(value, str) or not value.strip():
        msg = f"{field_name} must be a non-empty string."
        raise ValueError(msg)
    return value


def _require_non_empty_secret(value: str, field_name: str) -> str:
    """Validate that a required secret string is non-empty without stripping."""
    if not isinstance(value, str) or not value:
        msg = f"{field_name} must be a non-empty string."
        raise ValueError(msg)
    return value


def _build_soap_envelope(method: str, params: list[tuple[str, str]]) -> bytes:
    """Build a complete SOAP envelope with the given method and parameters."""
    param_elements: list[_Element] = []
    for name, value in params:
        if not isinstance(value, str) or len(value) > _MAX_PARAM_LEN:
            msg = "SOAP request parameters must be valid XML-compatible strings."
            raise ValueError(msg)
        elem = TEMPURI(name)
        try:
            elem.text = value
        except ValueError:
            msg = "SOAP request parameters must be valid XML-compatible strings."
            raise ValueError(msg) from None
        param_elements.append(elem)

    method_element = TEMPURI(method, *param_elements)
    envelope = SOAP.Envelope(SOAP.Body(method_element))
    return bytes(etree.tostring(envelope, xml_declaration=True, encoding="utf-8"))


def _get_content_encoding(headers: Mapping[str, str]) -> str:
    """Return the normalized Content-Encoding header value, if present."""
    for key, value in headers.items():
        if key.lower() == "content-encoding":
            return value.strip().lower()
    return ""


def _check_response(response: aiohttp.ClientResponse, method: str) -> None:
    """Check the response for HTTP status errors and raise if necessary."""
    if not (_HTTP_OK_MIN <= response.status < _HTTP_OK_MAX):
        # Do not read or include response bodies or redirect destinations.
        _LOGGER.warning(
            "SOAP request failed: method=%s status=%d", method, response.status
        )
        msg = f"API request failed with status {response.status}."
        raise HcbHttpError(msg, status_code=response.status)


def _decompress_chunk(
    decompressor: zlib._Decompress,
    raw: bytes,
    total_out: int,
) -> bytes:
    """Decompress a single gzip chunk within the remaining MAX_RESPONSE_BYTES budget."""
    out_remaining = MAX_RESPONSE_BYTES + 1 - total_out
    try:
        part = decompressor.decompress(raw, out_remaining)
    except zlib.error:
        msg = "Unable to decode compressed API response."
        raise HcbParseError(msg) from None
    if total_out + len(part) > MAX_RESPONSE_BYTES or decompressor.unconsumed_tail:
        msg = "API response exceeded maximum allowed size."
        raise HcbResponseTooLargeError(msg)
    return part


def _flush_decompressor(decompressor: zlib._Decompress, total_out: int) -> bytes:
    """Flush remaining gzip bytes and verify clean EOF within MAX_RESPONSE_BYTES."""
    try:
        tail = decompressor.flush(MAX_RESPONSE_BYTES + 1 - total_out)
    except zlib.error:
        msg = "Unable to decode compressed API response."
        raise HcbParseError(msg) from None
    if total_out + len(tail) > MAX_RESPONSE_BYTES:
        msg = "API response exceeded maximum allowed size."
        raise HcbResponseTooLargeError(msg)
    if not decompressor.eof:
        msg = "Unable to decode compressed API response."
        raise HcbParseError(msg)
    return tail


async def _read_bounded(response: aiohttp.ClientResponse) -> bytes:
    """Read and optionally gzip-decompress response body up to MAX_RESPONSE_BYTES."""
    encoding = _get_content_encoding(response.headers)
    if encoding not in ("", "identity", "gzip"):
        msg = "Unsupported Content-Encoding in API response."
        raise HcbParseError(msg)

    if (
        response.content_length is not None
        and response.content_length > _MAX_COMPRESSED_BYTES
    ):
        msg = "API response exceeded maximum allowed size."
        raise HcbResponseTooLargeError(msg)

    decompressor = (
        zlib.decompressobj(16 + zlib.MAX_WBITS) if encoding == "gzip" else None
    )
    out_chunks: list[bytes] = []
    wire_bytes = 0
    total_out = 0

    while True:
        wire_remaining = _MAX_COMPRESSED_BYTES + 1 - wire_bytes
        raw = await response.content.read(min(_READ_CHUNK_SIZE, wire_remaining))
        if not raw:
            break
        wire_bytes += len(raw)
        if wire_bytes > _MAX_COMPRESSED_BYTES:
            msg = "API response exceeded maximum allowed size."
            raise HcbResponseTooLargeError(msg)

        if decompressor is None:
            part = raw
        else:
            part = _decompress_chunk(decompressor, raw, total_out)

        out_chunks.append(part)
        total_out += len(part)

    if decompressor is not None:
        out_chunks.append(_flush_decompressor(decompressor, total_out))

    return b"".join(out_chunks)


class HcbSoapClient:
    """Define soap client."""

    AM_ID = "55632A13-35C5-4169-B872-F5ABDC25DF6A"
    MID_ID = "27AADCA0-6D7E-4247-A80F-7847C448EEED"
    PM_ID = "6E7A050E-0295-4200-8EDC-3611BB5DE1C1"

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
        if not isinstance(timeout, aiohttp.ClientTimeout):
            msg = "timeout must be an aiohttp.ClientTimeout instance."
            raise TypeError(msg)
        self._url = _validate_url(
            DEFAULT_URL if url is None else url,
            allow_custom_endpoint=allow_custom_endpoint,
            allow_private_endpoints=allow_private_endpoints,
        )
        self._session = session
        self._owns_session = session is None
        self._closed = False
        self._timeout = timeout

    async def __aenter__(self) -> Self:
        """Enter async context manager."""
        if self._owns_session:
            if self._closed:
                msg = "Client session is closed."
                raise RuntimeError(msg)
            if self._session is not None and not self._session.closed:
                msg = "Client session is already open."
                raise RuntimeError(msg)
            self._session = aiohttp.ClientSession(
                timeout=self._timeout,
                cookie_jar=aiohttp.DummyCookieJar(),
            )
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
        except (aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.warning(
                "SOAP request failed due to transport error: method=%s error_type=%s",
                method,
                type(err).__name__,
            )
            msg = "API request failed due to a network or timeout error."
            raise HcbConnectionError(msg) from None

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

        if self._session is not None:
            if self._session.closed:
                msg = "Client session is closed."
                raise RuntimeError(msg)
            return await self._post(self._session, method, payload, headers)

        # Fallback: create session for single request (less efficient)
        async with aiohttp.ClientSession(
            timeout=self._timeout,
            cookie_jar=aiohttp.DummyCookieJar(),
        ) as session:
            return await self._post(session, method, payload, headers)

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

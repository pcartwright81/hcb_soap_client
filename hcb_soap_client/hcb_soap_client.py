"""Connect to HCB soap api."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Self
from urllib.parse import urlsplit

import aiohttp
from lxml import etree
from lxml.builder import ElementMaker

from ._parsing import parse_xml_bytes, xpath_attr, xpath_elements
from .account_response import AccountResponse
from .stop_response import StopResponse

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import TracebackType

_LOGGER = logging.getLogger(__name__)

# App version used in headers and parameters
APP_VERSION = "3.6.0"
DEFAULT_URL = "https://api.synovia.com/SynoviaApi.svc"
DEFAULT_TIMEOUT = aiohttp.ClientTimeout(total=30, connect=10, sock_read=15)
MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB
_HTTP_OK_MIN = 200
_HTTP_OK_MAX = 300

# Namespace definitions
SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
TEMPURI_NS = "http://tempuri.org/"

# Element makers for different namespaces
SOAP = ElementMaker(namespace=SOAP_NS, nsmap={"soap": SOAP_NS})
TEMPURI = ElementMaker(namespace=TEMPURI_NS, nsmap={None: TEMPURI_NS})

# Pre-compiled XPath expressions
_CUSTOMER_ID_XPATH = etree.XPath("//*[local-name()='Customer']/@ID")
_FAULT_XPATH = etree.XPath("//*[local-name()='Fault']")
_STATUS_CODE_XPATH = etree.XPath("//*[local-name()='Status']/@Code")

DEFAULT_HEADERS = {
    "app-version": APP_VERSION,
    "app-name": "hctb",
    "client-version": APP_VERSION,
    "user-agent": f"hctb/{APP_VERSION} App-Press/{APP_VERSION}",
    "cache-control": "no-cache",
    "content-type": "text/xml",
    "connection": "Keep-Alive",
    "accept-encoding": "gzip",
}

_FORBIDDEN_URL_CHARS = frozenset("?#\r\n\t ")


class HcbApiError(Exception):
    """Exception raised when the HCB API returns an error."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        """Initialize the exception."""
        super().__init__(message)
        self.status_code = status_code


def _validate_url(url: str, *, allow_custom_endpoint: bool) -> str:
    """Validate an endpoint without including its contents in error messages."""
    if not url or any(ch in _FORBIDDEN_URL_CHARS for ch in url):
        msg = (
            "API endpoints require HTTPS and must not contain credentials, "
            "queries, fragments, or whitespace."
        )
        raise ValueError(msg)
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        msg = "Invalid API endpoint."
        raise ValueError(msg) from None
    if (
        parsed.scheme != "https"
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        msg = (
            "API endpoints require HTTPS and must not contain credentials, "
            "queries, or fragments."
        )
        raise ValueError(msg)
    if not allow_custom_endpoint and (
        hostname != "api.synovia.com"
        or port not in (None, 443)
        or parsed.path != "/SynoviaApi.svc"
    ):
        msg = "Custom API endpoints require allow_custom_endpoint=True."
        raise ValueError(msg)
    return url


def _parse_response[T](
    response_bytes: bytes, parser: Callable[[etree._Element], T]
) -> T:
    """Parse XML safely, verify SOAP/API status, and hide raw payloads on error."""
    try:
        root = parse_xml_bytes(response_bytes)
    except etree.XMLSyntaxError, ValueError, OverflowError:
        msg = "Unable to parse API response."
        raise HcbApiError(msg) from None

    if xpath_elements(root, _FAULT_XPATH):
        _LOGGER.warning("SOAP API returned a Fault element")
        msg = "SOAP API returned a fault."
        raise HcbApiError(msg)

    status_code = xpath_attr(root, _STATUS_CODE_XPATH)
    if status_code and status_code != "0":
        _LOGGER.warning("SOAP API returned non-success status code")
        msg = "API returned a non-success status."
        raise HcbApiError(msg)

    try:
        result = parser(root)
    except etree.XMLSyntaxError, ValueError, OverflowError:
        msg = "Unable to parse API response."
        raise HcbApiError(msg) from None

    if not status_code:
        msg = "Unable to parse API response."
        raise HcbApiError(msg)

    return result


def _parse_school_id(root: etree._Element) -> str:
    """Extract the district ID from a parsed XML root."""
    return xpath_attr(root, _CUSTOMER_ID_XPATH)


def _build_soap_envelope(method: str, params: list[tuple[str, str]]) -> bytes:
    """Build a complete SOAP envelope with the given method and parameters."""
    # Build the method element with parameters
    param_elements = [TEMPURI(name, value) for name, value in params]
    method_element = TEMPURI(method, *param_elements)

    # Wrap in SOAP envelope
    envelope = SOAP.Envelope(SOAP.Body(method_element))

    return etree.tostring(envelope, xml_declaration=True, encoding="utf-8")


async def _read_bounded(response: aiohttp.ClientResponse) -> bytes:
    """Read response bytes up to MAX_RESPONSE_BYTES."""
    data = await response.content.read(MAX_RESPONSE_BYTES + 1)
    if len(data) > MAX_RESPONSE_BYTES:
        msg = "API response exceeded maximum allowed size."
        raise HcbApiError(msg)
    return data


class HcbSoapClient:
    """Define soap client."""

    AM_ID = "55632A13-35C5-4169-B872-F5ABDC25DF6A"
    PM_ID = "6E7A050E-0295-4200-8EDC-3611BB5DE1C1"

    def __init__(
        self,
        url: str | None = None,
        session: aiohttp.ClientSession | None = None,
        *,
        allow_custom_endpoint: bool = False,
        timeout: aiohttp.ClientTimeout = DEFAULT_TIMEOUT,
    ) -> None:
        """Create an instance of the client."""
        self._url = _validate_url(
            DEFAULT_URL if url is None else url,
            allow_custom_endpoint=allow_custom_endpoint,
        )
        self._session = session
        self._owns_session = session is None
        self._timeout = timeout

    async def __aenter__(self) -> Self:
        """Enter async context manager."""
        if self._owns_session:
            if self._session is not None and not self._session.closed:
                msg = "Client session is already open."
                raise RuntimeError(msg)
            self._session = aiohttp.ClientSession(timeout=self._timeout)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Exit async context manager and close owned session."""
        if self._owns_session and self._session is not None:
            await self._session.close()
            self._session = None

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
                timeout=self._timeout,
            ) as response:
                await self._check_response(response, method)
                return await _read_bounded(response)
        except aiohttp.ClientError, TimeoutError:
            _LOGGER.warning(
                "SOAP request failed due to transport error: method=%s", method
            )
            msg = "API request failed due to a network or timeout error."
            raise HcbApiError(msg) from None

    async def _request(self, method: str, params: list[tuple[str, str]]) -> bytes:
        """Make a SOAP request and return the response bytes."""
        payload = _build_soap_envelope(method, params)
        headers = {
            **DEFAULT_HEADERS,
            "soapaction": f"http://tempuri.org/ISynoviaApi/{method}",
        }

        if self._session is not None:
            return await self._post(self._session, method, payload, headers)

        # Fallback: create session for single request (less efficient)
        async with aiohttp.ClientSession(timeout=self._timeout) as session:
            return await self._post(session, method, payload, headers)

    async def _check_response(
        self, response: aiohttp.ClientResponse, method: str
    ) -> None:
        """Check the response for errors and raise if necessary."""
        if not (_HTTP_OK_MIN <= response.status < _HTTP_OK_MAX):
            # Do not read or include response bodies or redirect destinations.
            _LOGGER.warning(
                "SOAP request failed: method=%s status=%d", method, response.status
            )
            msg = f"API request failed with status {response.status}."
            raise HcbApiError(msg, status_code=response.status)

    async def get_school_id(self, school_code: str) -> str:
        """Return the school ID from the api."""
        response_bytes = await self._request("s1100", [("P1", school_code)])
        return _parse_response(response_bytes, _parse_school_id)

    async def get_parent_info(
        self, school_id: str, username: str, password: str
    ) -> AccountResponse:
        """Return the user info from the api."""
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
        return _parse_response(response_bytes, AccountResponse.from_root)

    async def get_stop_info(
        self, school_id: str, parent_id: str, student_id: str, time_of_day_id: str
    ) -> StopResponse:
        """Return the bus stop info from the api."""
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
        return _parse_response(response_bytes, StopResponse.from_root)

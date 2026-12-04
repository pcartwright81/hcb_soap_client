"""Connect to HCB soap api."""

from collections.abc import Callable
from types import TracebackType
from typing import Self
from urllib.parse import urlsplit

import aiohttp
from lxml import etree
from lxml.builder import ElementMaker

from . import xpath_attr
from .account_response import AccountResponse
from .stop_response import StopResponse

# App version used in headers and parameters
APP_VERSION = "3.6.0"
DEFAULT_URL = "https://api.synovia.com/SynoviaApi.svc"

# Namespace definitions
SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
TEMPURI_NS = "http://tempuri.org/"

# Element makers for different namespaces
SOAP = ElementMaker(namespace=SOAP_NS, nsmap={"soap": SOAP_NS})
TEMPURI = ElementMaker(namespace=TEMPURI_NS, nsmap={None: TEMPURI_NS})

DEFAULT_HEADERS = {
    "app-version": APP_VERSION,
    "app-name": "hctb",
    "client-version": APP_VERSION,
    "user-agent": f"hctb/{APP_VERSION} App-Press/{APP_VERSION}",
    "cache-control": "no-cache",
    "content-type": "text/xml",
    "connection": "Keep-Alive",
    "accept-encoding": "gzip",
    "cookie": "SRV=prdweb1",
}


class HcbApiError(Exception):
    """Exception raised when the HCB API returns an error."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        """Initialize the exception."""
        super().__init__(message)
        self.status_code = status_code


def _validate_url(url: str, *, allow_custom_endpoint: bool) -> str:
    """Validate an endpoint without including its contents in error messages."""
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


def _parse_response[T](response_text: str, parser: Callable[[str], T]) -> T:
    """Keep malformed API response contents out of public client errors."""
    try:
        return parser(response_text)
    except (etree.XMLSyntaxError, ValueError, OverflowError):
        msg = "Unable to parse API response."
        raise HcbApiError(msg) from None


def _parse_school_id(response_text: str) -> str:
    """Extract the district ID from a response."""
    root = etree.fromstring(response_text.encode())
    return xpath_attr(root, "//*[local-name()='Customer']/@ID")


def _build_soap_envelope(method: str, params: list[tuple[str, str]]) -> bytes:
    """Build a complete SOAP envelope with the given method and parameters."""
    # Build the method element with parameters
    param_elements = [TEMPURI(name, value) for name, value in params]
    method_element = TEMPURI(method, *param_elements)

    # Wrap in SOAP envelope
    envelope = SOAP.Envelope(SOAP.Body(method_element))

    return etree.tostring(envelope, xml_declaration=True, encoding="utf-8")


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
    ) -> None:
        """Create an instance of the client."""
        self._url = _validate_url(
            url or DEFAULT_URL, allow_custom_endpoint=allow_custom_endpoint
        )
        self._session = session
        self._owns_session = session is None

    async def __aenter__(self) -> Self:
        """Enter async context manager."""
        if self._owns_session:
            self._session = aiohttp.ClientSession()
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

    async def _request(self, method: str, params: list[tuple[str, str]]) -> str:
        """Make a SOAP request and return the response text."""
        payload = _build_soap_envelope(method, params)
        headers = {
            **DEFAULT_HEADERS,
            "soapaction": f"http://tempuri.org/ISynoviaApi/{method}",
        }

        # Use existing session or create a temporary one
        if self._session is not None:
            async with self._session.post(
                self._url, data=payload, headers=headers, allow_redirects=False
            ) as response:
                await self._check_response(response)
                return await response.text()

        # Fallback: create session for single request (less efficient)
        async with (
            aiohttp.ClientSession() as session,
            session.post(
                self._url, data=payload, headers=headers, allow_redirects=False
            ) as response,
        ):
            await self._check_response(response)
            return await response.text()

    async def _check_response(self, response: aiohttp.ClientResponse) -> None:
        """Check the response for errors and raise if necessary."""
        if response.status >= 300:  # noqa: PLR2004
            # Do not read or include response bodies or redirect destinations.
            msg = f"API request failed with status {response.status}."
            raise HcbApiError(msg, status_code=response.status)

    async def get_school_id(self, school_code: str) -> str:
        """Return the school ID from the api."""
        response_text = await self._request("s1100", [("P1", school_code)])
        return _parse_response(response_text, _parse_school_id)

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
        response_text = await self._request("s1157", params)
        return _parse_response(response_text, AccountResponse.from_text)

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
        response_text = await self._request("s1158", params)
        return _parse_response(response_text, StopResponse.from_text)

"""Test the hcb soap client."""

from __future__ import annotations

import gzip
import logging
import socket
import traceback
import zlib
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
from aiohttp import web
from lxml import etree

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable

from hcb_soap_client import (
    HcbApiError,
    HcbConnectionError,
    HcbHttpError,
    HcbParseError,
    HcbResponseTooLargeError,
    HcbSoapClient,
    HcbStatusError,
)
from hcb_soap_client._parsing import MAX_RESPONSE_BYTES
from hcb_soap_client.hcb_soap_client import (
    DEFAULT_HEADERS,
    _build_soap_envelope,
    _flush_decompressor,
)
from tests.test_data.const import (
    ACCOUNT_ID,
    PASSWORD,
    SCHOOL_CODE,
    SCHOOL_ID,
    STUDENT_ONE_ID,
    USER_NAME,
)

from . import read_file


@pytest.fixture
def mock_session() -> MagicMock:
    """Create a mock aiohttp session with common setup."""
    session = MagicMock()
    session.closed = False
    response = session.post.return_value.__aenter__.return_value
    response.status = 200
    response.content_length = None
    response.headers = {}
    response.content.read = AsyncMock(side_effect=[b""])
    session.close = AsyncMock(return_value=None)
    return session


@pytest.fixture
def mock_session_with_response(mock_session: MagicMock) -> MagicMock:
    """Create a mock session factory that sets response bytes."""

    def _set_response(filename: str) -> MagicMock:
        payload = read_file(filename).encode()
        response = mock_session.post.return_value.__aenter__.return_value
        response.content.read = AsyncMock(side_effect=[payload, b""])
        return mock_session

    mock_session.set_response = _set_response
    return mock_session


@patch("hcb_soap_client.hcb_soap_client.aiohttp.ClientSession")
async def test_get_school_id(
    mock_client: MagicMock, mock_session_with_response: MagicMock
) -> None:
    """Tests the get school id."""
    session = mock_session_with_response.set_response("s1100.xml")
    mock_client.return_value.__aenter__.return_value = session
    client = HcbSoapClient()
    response = await client.get_school_id(SCHOOL_CODE)
    assert response == SCHOOL_ID
    assert isinstance(
        mock_client.call_args.kwargs["cookie_jar"], aiohttp.DummyCookieJar
    )


@patch("hcb_soap_client.hcb_soap_client.aiohttp.ClientSession")
async def test_get_parent_info(
    mock_client: MagicMock, mock_session_with_response: MagicMock
) -> None:
    """Tests the account response."""
    session = mock_session_with_response.set_response("s1157.xml")
    mock_client.return_value.__aenter__.return_value = session
    client = HcbSoapClient()
    response = await client.get_parent_info(SCHOOL_ID, USER_NAME, PASSWORD)
    assert response.account_id == ACCOUNT_ID
    expected_students = 2
    assert len(response.students) == expected_students


@patch("hcb_soap_client.hcb_soap_client.aiohttp.ClientSession")
async def test_get_stop_info(
    mock_client: MagicMock, mock_session_with_response: MagicMock
) -> None:
    """Tests the stop info response."""
    session = mock_session_with_response.set_response("s1158_AM.xml")
    mock_client.return_value.__aenter__.return_value = session
    client = HcbSoapClient()
    response = await client.get_stop_info(
        SCHOOL_ID, ACCOUNT_ID, STUDENT_ONE_ID, HcbSoapClient.AM_ID
    )
    assert response.vehicle_location is not None
    assert response.vehicle_location.address != ""
    expected_stops = 2
    assert len(response.student_stops) == expected_stops
    assert HcbSoapClient.MID_ID == "27AADCA0-6D7E-4247-A80F-7847C448EEED"


def test_init() -> None:
    """Test client constructor options and validation."""
    client = HcbSoapClient()
    assert client._url == "https://api.synovia.com/SynoviaApi.svc"
    assert client._owns_session is True

    client = HcbSoapClient("https://test.invalid/api", allow_custom_endpoint=True)
    assert client._url == "https://test.invalid/api"

    client = HcbSoapClient("https://93.184.216.34/api", allow_custom_endpoint=True)
    assert client._url == "https://93.184.216.34/api"

    client = HcbSoapClient(
        "https://127.0.0.1:8443/api",
        allow_custom_endpoint=True,
        allow_private_endpoints=True,
    )
    assert client._url == "https://127.0.0.1:8443/api"

    client = HcbSoapClient(None)
    assert client._url == "https://api.synovia.com/SynoviaApi.svc"

    # Test with provided session
    mock_session = MagicMock()
    client = HcbSoapClient(session=mock_session)
    assert client._session is mock_session
    assert client._owns_session is False

    # Invalid timeout rejected upfront
    with pytest.raises(TypeError, match="ClientTimeout"):
        HcbSoapClient(timeout=30)  # type: ignore[arg-type]


def test_default_headers_immutable_and_utf8() -> None:
    """DEFAULT_HEADERS is immutable and declares UTF-8 content-type."""
    assert DEFAULT_HEADERS["content-type"] == "text/xml; charset=utf-8"
    with pytest.raises(TypeError):
        DEFAULT_HEADERS["x-test"] = "1"  # type: ignore[index]


@patch("hcb_soap_client.hcb_soap_client.aiohttp.ClientSession")
async def test_context_manager(mock_client: MagicMock) -> None:
    """Test the async context manager creates, closes, and forbids reuse."""
    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.close = AsyncMock(return_value=None)
    mock_client.return_value = mock_session

    async with HcbSoapClient() as client:
        assert client._session is mock_session
        mock_client.assert_called_once()
        assert isinstance(
            mock_client.call_args.kwargs["cookie_jar"], aiohttp.DummyCookieJar
        )

    mock_session.close.assert_called_once()
    assert client._session is None

    # Use-after-close must fail fast rather than spawning ephemeral sessions
    with pytest.raises(RuntimeError, match="closed"):
        await client.get_school_id(SCHOOL_CODE)
    with pytest.raises(RuntimeError, match="closed"):
        await client.__aenter__()
    mock_client.assert_called_once()


@patch("hcb_soap_client.hcb_soap_client.aiohttp.ClientSession")
async def test_context_manager_rejects_reentry(mock_client: MagicMock) -> None:
    """Re-entering an open client context manager raises instead of leaking."""
    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.close = AsyncMock(return_value=None)
    mock_client.return_value = mock_session

    async with HcbSoapClient() as client:
        with pytest.raises(RuntimeError, match="already open"):
            await client.__aenter__()


async def test_context_manager_with_provided_session() -> None:
    """Test context manager does not close a provided session."""
    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.close = AsyncMock(return_value=None)

    async with HcbSoapClient(session=mock_session) as client:
        assert client._session is mock_session

    mock_session.close.assert_not_called()


async def test_closed_session_raises_runtime_error() -> None:
    """Using or entering a client with a closed session fails fast."""
    closed_session = MagicMock()
    closed_session.closed = True
    client = HcbSoapClient(session=closed_session)

    with pytest.raises(RuntimeError, match="closed"):
        await client.get_school_id(SCHOOL_CODE)
    with pytest.raises(RuntimeError, match="closed"):
        async with client:
            pass  # pragma: no cover


@patch("hcb_soap_client.hcb_soap_client.aiohttp.ClientSession")
async def test_get_school_id_with_session(
    mock_client: MagicMock, mock_session_with_response: MagicMock
) -> None:
    """Test API call using context manager with reused session."""
    session = mock_session_with_response.set_response("s1100.xml")
    mock_client.return_value = session

    async with HcbSoapClient() as client:
        response = await client.get_school_id(SCHOOL_CODE)
        assert response == SCHOOL_ID


@patch("hcb_soap_client.hcb_soap_client.aiohttp.ClientSession")
async def test_api_error_handling(mock_client: MagicMock) -> None:
    """Test that HTTP errors raise HcbHttpError (subclass of HcbApiError)."""
    mock_session = MagicMock()
    mock_response = MagicMock()
    mock_response.status = 500
    mock_response.content.read = AsyncMock(return_value=b"Internal Server Error")
    mock_session.post.return_value.__aenter__.return_value = mock_response
    mock_client.return_value.__aenter__.return_value = mock_session

    client = HcbSoapClient()
    with pytest.raises(HcbHttpError) as exc_info:
        await client.get_school_id(SCHOOL_CODE)

    assert exc_info.value.status_code == 500
    assert "500" in str(exc_info.value)


def test_hcb_api_error() -> None:
    """Test HcbApiError exception and subclasses."""
    error = HcbApiError("Test error", status_code=404, api_status_code="2")
    assert str(error) == "Test error"
    assert error.status_code == 404
    assert error.api_status_code == "2"

    error_no_status = HcbApiError("Another error")
    assert error_no_status.status_code is None
    assert error_no_status.api_status_code is None

    assert issubclass(HcbConnectionError, HcbApiError)
    assert issubclass(HcbHttpError, HcbApiError)
    assert issubclass(HcbResponseTooLargeError, HcbApiError)
    assert issubclass(HcbStatusError, HcbApiError)
    assert issubclass(HcbParseError, HcbApiError)


@pytest.mark.parametrize(
    ("url", "allow_custom_endpoint"),
    [
        ("", False),
        ("", True),
        (123, True),
        ("http://api.synovia.com/SynoviaApi.svc", False),
        ("http://test.invalid/api", True),
        ("https://test.invalid/api", False),
        ("https://api.synovia.com:444/SynoviaApi.svc", False),
        ("https://api.synovia.com:/SynoviaApi.svc", False),
        ("https://api.synovia.com:0/SynoviaApi.svc", True),
        ("https://api.synovia.com/other", False),
        ("https://test.invalid/../admin", True),
        ("https://test.invalid/./api", True),
        ("https://PRIVATE_VALUE@api.synovia.com/SynoviaApi.svc", True),
        ("https://api.synovia.com/SynoviaApi.svc?PRIVATE_VALUE", True),
        ("https://api.synovia.com/SynoviaApi.svc?", True),
        ("https://api.synovia.com/SynoviaApi.svc#PRIVATE_VALUE", True),
        ("https://api.synovia.com/SynoviaApi.svc#", True),
        ("https://api.synovia.com/SynoviaApi.svc\r\n", True),
        ("https://api.synovia.com/SynoviaApi.svc ", True),
        ("\x00https://api.synovia.com/SynoviaApi.svc", False),
        ("https://api.synovia.com/SynoviaApi.svc\x00", True),
        ("https://api.synovia.com/SynoviaApi.svc\x0b", True),
        ("https://api.synovia.com/SynoviaApi.svc\x7f", True),
        ("https://api.synovia.com/SynoviaApi.svc\x80", True),
        ("https://api.synovia.com/SynoviaApi.svc\x9b", True),
        ("https://api.synovia.com/SynoviaApi.svc\u200b", True),
        ("https://api.synovia.com/SynoviaApi.svc\u202e", True),
        ("https://api.synovia.com/SynoviaApi.svc\xa0", True),
        ("https://api.synovia.com\\PRIVATE_VALUE/SynoviaApi.svc", True),
        ("https://api.synovia.com:PRIVATE_VALUE/SynoviaApi.svc", True),
        ("https://[PRIVATE_VALUE", True),
        ("https:///PRIVATE_VALUE", True),
        ("https://localhost/api", True),
        ("https://sub.localhost/api", True),
        ("https://127.0.0.1/api", True),
        ("https://[::1]/api", True),
        ("https://169.254.169.254/latest/meta-data", True),
        ("https://10.0.0.1/api", True),
    ],
)
def test_unsafe_endpoint_rejected_without_echoing_input(
    url: object, *, allow_custom_endpoint: bool
) -> None:
    """Reject unsafe destinations without putting URL contents in exceptions."""
    with pytest.raises(ValueError, match="API endpoint") as exc_info:
        HcbSoapClient(
            url,  # type: ignore[arg-type]
            allow_custom_endpoint=allow_custom_endpoint,
        )
    assert "PRIVATE_VALUE" not in str(exc_info.value)


def test_explicit_default_https_port() -> None:
    """Accept the equivalent vendor endpoint with an explicit HTTPS port."""
    client = HcbSoapClient("https://api.synovia.com:443/SynoviaApi.svc")
    assert client._url == "https://api.synovia.com:443/SynoviaApi.svc"


@pytest.mark.parametrize(
    "bad_param",
    [
        "PRIVATE\x00VALUE",
        "x" * 5000,
        12345,
        {"xmlns": "evil"},
        etree.Element("Injected"),
        lambda: "called",
    ],
)
def test_invalid_xml_request_parameter_rejected_cleanly(bad_param: object) -> None:
    """XML-incompatible, oversized, or non-string parameters raise safe ValueError."""
    with pytest.raises(ValueError, match="XML-compatible") as exc_info:
        _build_soap_envelope("s1100", [("P1", bad_param)])  # type: ignore[list-item]
    assert "PRIVATE" not in str(exc_info.value)


async def test_public_methods_reject_empty_parameters(mock_session: MagicMock) -> None:
    """Public client methods fail fast on empty or blank required arguments."""
    client = HcbSoapClient(session=mock_session)
    with pytest.raises(ValueError, match="school_code"):
        await client.get_school_id("   ")
    with pytest.raises(ValueError, match="school_id"):
        await client.get_parent_info("", USER_NAME, PASSWORD)
    with pytest.raises(ValueError, match="username"):
        await client.get_parent_info(SCHOOL_ID, "  ", PASSWORD)
    with pytest.raises(ValueError, match="password"):
        await client.get_parent_info(SCHOOL_ID, USER_NAME, "")
    with pytest.raises(ValueError, match="student_id"):
        await client.get_stop_info(SCHOOL_ID, ACCOUNT_ID, "", HcbSoapClient.AM_ID)
    mock_session.post.assert_not_called()


@patch("hcb_soap_client.hcb_soap_client.aiohttp.ClientSession")
@pytest.mark.parametrize("provided_session", [False, True])
@pytest.mark.parametrize("status", [100, 300, 301, 302, 303, 304, 307, 308, 401, 500])
async def test_redirects_and_errors_do_not_expose_private_response(
    mock_client: MagicMock, status: int, *, provided_session: bool
) -> None:
    """Disable redirects and auto_decompress and never read error bodies."""
    session = MagicMock()
    session.closed = False
    response = session.post.return_value.__aenter__.return_value
    response.status = status
    response.content.read = AsyncMock(return_value=b"PRIVATE_RESPONSE")
    mock_client.return_value.__aenter__.return_value = session
    client = HcbSoapClient(session=session if provided_session else None)

    with pytest.raises(HcbHttpError) as exc_info:
        await client.get_parent_info(SCHOOL_ID, USER_NAME, PASSWORD)

    session.post.assert_called_once()
    assert session.post.call_args.kwargs["allow_redirects"] is False
    assert session.post.call_args.kwargs["auto_decompress"] is False
    assert "host" not in session.post.call_args.kwargs["headers"]
    assert "cookie" not in session.post.call_args.kwargs["headers"]
    response.content.read.assert_not_awaited()
    assert exc_info.value.status_code == status
    assert "PRIVATE_RESPONSE" not in str(exc_info.value)


@pytest.mark.parametrize(
    ("method", "payload"),
    [
        ("school", "<PRIVATE_RESPONSE"),
        (
            "school",
            '<SynoviaApi xmlns="Synovia.Api"><Customer ID="123" /></SynoviaApi>',
        ),
        ("school", '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" /></SynoviaApi>'),
        (
            "school",
            (
                '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
                '<ValidateCustomerAccountNumber><Customer ID="   " />'
                "</ValidateCustomerAccountNumber></SynoviaApi>"
            ),
        ),
        (
            "parent",
            (
                '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
                '<ParentLogin><Account ID="" /></ParentLogin></SynoviaApi>'
            ),
        ),
        (
            "parent",
            (
                '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
                '<ParentLogin><Account ID="1" />'
                '<TimeOfDays><TimeOfDay ID="T1" BeginTime="PRIVATE_RESPONSE" />'
                "</TimeOfDays></ParentLogin></SynoviaApi>"
            ),
        ),
        (
            "parent",
            (
                '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
                '<ParentLogin><Account ID="1" />'
                '<TimeOfDays><TimeOfDay ID="T1" BeginTime="12" />'
                "</TimeOfDays></ParentLogin></SynoviaApi>"
            ),
        ),
        (
            "stops",
            (
                '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
                "<GetStudentStopsAndScans><GetStudentStops>"
                '<VehicleLocation LogTime="PRIVATE_RESPONSE" />'
                "</GetStudentStops></GetStudentStopsAndScans></SynoviaApi>"
            ),
        ),
        (
            "stops",
            (
                '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" />'
                "<GetStudentStopsAndScans><GetStudentStops>"
                '<VehicleLocation Speed="PRIVATE_RESPONSE" />'
                "</GetStudentStops></GetStudentStopsAndScans></SynoviaApi>"
            ),
        ),
        (
            "stops",
            # Wrong SOAP method envelope returned for s1158
            read_file("s1157.xml"),
        ),
        (
            "stops",
            (
                '<!DOCTYPE foo [<!ENTITY x "PRIVATE_RESPONSE">]>'
                '<SynoviaApi xmlns="Synovia.Api"><Status Code="0" /></SynoviaApi>'
            ),
        ),
    ],
)
async def test_malformed_api_response_has_safe_error(
    mock_session: MagicMock,
    caplog: pytest.LogCaptureFixture,
    method: str,
    payload: str,
) -> None:
    """Keep rejected XML and validation inputs out of errors, logs, and tracebacks."""
    response = mock_session.post.return_value.__aenter__.return_value
    response.content.read = AsyncMock(side_effect=[payload.encode(), b""])
    client = HcbSoapClient(session=mock_session)
    requests: dict[str, Callable[[], Awaitable[object]]] = {
        "school": lambda: client.get_school_id(SCHOOL_CODE),
        "parent": lambda: client.get_parent_info(SCHOOL_ID, USER_NAME, PASSWORD),
        "stops": lambda: client.get_stop_info(
            SCHOOL_ID, ACCOUNT_ID, STUDENT_ONE_ID, HcbSoapClient.AM_ID
        ),
    }
    with (
        caplog.at_level(logging.WARNING),
        pytest.raises(HcbParseError, match="Unable to parse API response") as exc_info,
    ):
        await requests[method]()
    assert "PRIVATE_RESPONSE" not in "".join(traceback.format_exception(exc_info.value))
    assert "PRIVATE_RESPONSE" not in caplog.text
    assert exc_info.value.status_code is None


async def test_soap_fault_raises_status_error(mock_session: MagicMock) -> None:
    """SOAP Fault elements raise HcbStatusError without leaking fault details."""
    payload = (
        b'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
        b"<s:Body><s:Fault><faultstring>PRIVATE_FAULT</faultstring></s:Fault>"
        b"</s:Body></s:Envelope>"
    )
    response = mock_session.post.return_value.__aenter__.return_value
    response.content.read = AsyncMock(side_effect=[payload, b""])
    client = HcbSoapClient(session=mock_session)

    with pytest.raises(HcbStatusError, match="SOAP API returned a fault") as exc_info:
        await client.get_school_id(SCHOOL_CODE)
    assert "PRIVATE_FAULT" not in str(exc_info.value)


@pytest.mark.parametrize(
    ("raw_code", "expected_code"),
    [
        ("1", "1"),
        ("ERR_AUTH", "ERR_AUTH"),
        ("1\r\nFAKE_LOG", "<invalid>"),
        ("X" * 64, "<invalid>"),
    ],
)
async def test_nonzero_status_raises_sanitized_status_error(
    mock_session: MagicMock, raw_code: str, expected_code: str
) -> None:
    """Non-zero API Status codes raise HcbStatusError with sanitized api_status_code."""
    escaped = raw_code.replace("\r", "&#13;").replace("\n", "&#10;")
    payload = (
        f'<SynoviaApi xmlns="Synovia.Api">'
        f'<Status Code="{escaped}" Message="PRIVATE_INVALID_LOGIN" />'
        f"</SynoviaApi>"
    ).encode()
    response = mock_session.post.return_value.__aenter__.return_value
    response.content.read = AsyncMock(side_effect=[payload, b""])
    client = HcbSoapClient(session=mock_session)

    with pytest.raises(HcbStatusError, match="non-success status") as exc_info:
        await client.get_parent_info(SCHOOL_ID, USER_NAME, PASSWORD)
    assert exc_info.value.api_status_code == expected_code
    assert "PRIVATE_INVALID_LOGIN" not in str(exc_info.value)


async def test_oversized_response_rejected(mock_session: MagicMock) -> None:
    """Responses exceeding MAX_RESPONSE_BYTES raise HcbResponseTooLargeError."""
    response = mock_session.post.return_value.__aenter__.return_value
    chunk_size = 64 * 1024
    num_chunks = (MAX_RESPONSE_BYTES // chunk_size) + 1
    response.content.read = AsyncMock(side_effect=[b"x" * chunk_size] * num_chunks)
    client = HcbSoapClient(session=mock_session)

    with pytest.raises(HcbResponseTooLargeError, match="maximum allowed size"):
        await client.get_school_id(SCHOOL_CODE)


async def test_oversized_content_length_rejected_upfront(
    mock_session: MagicMock,
) -> None:
    """Responses declaring Content-Length > limit fail before reading."""
    response = mock_session.post.return_value.__aenter__.return_value
    response.content_length = MAX_RESPONSE_BYTES + 1
    response.headers = {}
    client = HcbSoapClient(session=mock_session)

    with pytest.raises(HcbResponseTooLargeError, match="maximum allowed size"):
        await client.get_school_id(SCHOOL_CODE)
    response.content.read.assert_not_awaited()


async def test_gzip_bomb_and_corrupt_encoding_handling(mock_session: MagicMock) -> None:
    """Bounded gzip handles valid streams, bombs, corrupt data, and unknown codecs."""
    response = mock_session.post.return_value.__aenter__.return_value
    client = HcbSoapClient(session=mock_session)

    # Valid gzip response
    xml_bytes = read_file("s1100.xml").encode()
    compressed = gzip.compress(xml_bytes)
    response.headers = {"Content-Encoding": "gzip"}
    response.content.read = AsyncMock(side_effect=[compressed, b""])
    assert await client.get_school_id(SCHOOL_CODE) == SCHOOL_ID

    # Gzip decompression bomb (small payload expanding past MAX_RESPONSE_BYTES)
    bomb = gzip.compress(b"\x00" * (MAX_RESPONSE_BYTES + 1024))
    assert len(bomb) < 10_000
    response.headers = {"Content-Encoding": "gzip"}
    response.content.read = AsyncMock(side_effect=[bomb, b""])
    with pytest.raises(HcbResponseTooLargeError, match="maximum allowed size"):
        await client.get_school_id(SCHOOL_CODE)

    # Corrupt gzip bytes
    response.headers = {"Content-Encoding": "gzip"}
    response.content.read = AsyncMock(side_effect=[b"not-valid-gzip", b""])
    with pytest.raises(HcbParseError, match="compressed"):
        await client.get_school_id(SCHOOL_CODE)

    # Truncated gzip stream (eof=False on flush)
    response.headers = {"Content-Encoding": "gzip"}
    response.content.read = AsyncMock(side_effect=[compressed[:-8], b""])
    with pytest.raises(HcbParseError, match="compressed"):
        await client.get_school_id(SCHOOL_CODE)

    # Unsupported Content-Encoding
    response.headers = {"Content-Encoding": "br"}
    response.content.read = AsyncMock(side_effect=[b"data", b""])
    with pytest.raises(HcbParseError, match="Unsupported Content-Encoding"):
        await client.get_school_id(SCHOOL_CODE)


def test_flush_decompressor_error_and_overflow_guards() -> None:
    """Verify _flush_decompressor handles zlib.error and flush size overflow."""
    bad_flush = MagicMock()
    bad_flush.flush.side_effect = zlib.error("corrupt tail")
    with pytest.raises(HcbParseError, match="compressed"):
        _flush_decompressor(bad_flush, 0)

    overflow_flush = MagicMock()
    overflow_flush.flush.return_value = b"xx"
    overflow_flush.eof = True
    with pytest.raises(HcbResponseTooLargeError, match="maximum allowed size"):
        _flush_decompressor(overflow_flush, MAX_RESPONSE_BYTES)


async def test_large_payload_parsed_in_worker_thread(mock_session: MagicMock) -> None:
    """Payloads >= 64 KiB are parsed via asyncio.to_thread."""
    padding = " " * (70 * 1024)
    large_xml = read_file("s1100.xml").replace(
        "</s:Envelope>", f"{padding}</s:Envelope>"
    )
    response = mock_session.post.return_value.__aenter__.return_value
    response.content.read = AsyncMock(side_effect=[large_xml.encode(), b""])
    client = HcbSoapClient(session=mock_session)

    assert await client.get_school_id(SCHOOL_CODE) == SCHOOL_ID


async def test_transport_error_wrapped(mock_session: MagicMock) -> None:
    """Network and timeout exceptions are normalized into HcbConnectionError."""
    mock_session.post.return_value.__aenter__.side_effect = TimeoutError("timed out")
    client = HcbSoapClient(session=mock_session)

    with pytest.raises(HcbConnectionError, match="network or timeout error"):
        await client.get_school_id(SCHOOL_CODE)


@asynccontextmanager
async def _serve(
    handler: Callable[[web.Request], Awaitable[web.StreamResponse]],
) -> AsyncIterator[str]:
    """Run an ephemeral loopback-only server for a transport regression test."""
    app = web.Application()
    app.router.add_post("/", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    server_socket = socket.socket()
    server_socket.bind(("127.0.0.1", 0))
    server_socket.setblocking(False)  # noqa: FBT003
    port = server_socket.getsockname()[1]
    try:
        await web.SockSite(runner, server_socket).start()
        yield f"http://127.0.0.1:{port}/"
    finally:
        await runner.cleanup()
        server_socket.close()


async def test_chunked_streaming_response_reassembled() -> None:
    """Multi-chunk HTTP streaming responses are read completely until EOF."""
    xml_bytes = read_file("s1158_AM.xml").encode()

    async def chunked_handler(request: web.Request) -> web.StreamResponse:
        await request.read()
        resp = web.StreamResponse(status=200)
        await resp.prepare(request)
        step = 32
        for i in range(0, len(xml_bytes), step):
            await resp.write(xml_bytes[i : i + step])
        await resp.write_eof()
        return resp

    async with _serve(chunked_handler) as url, HcbSoapClient() as client:
        client._url = url
        stop_response = await client.get_stop_info(
            SCHOOL_ID, ACCOUNT_ID, STUDENT_ONE_ID, HcbSoapClient.AM_ID
        )

    assert stop_response.vehicle_location is not None
    assert len(stop_response.student_stops) == 2


async def test_gzip_streaming_response_reassembled() -> None:
    """Gzip HTTP responses are decompressed incrementally with auto_decompress=False."""
    compressed = gzip.compress(read_file("s1158_AM.xml").encode())

    async def gzip_handler(request: web.Request) -> web.StreamResponse:
        await request.read()
        resp = web.StreamResponse(status=200, headers={"Content-Encoding": "gzip"})
        await resp.prepare(request)
        step = 32
        for i in range(0, len(compressed), step):
            await resp.write(compressed[i : i + step])
        await resp.write_eof()
        return resp

    async with _serve(gzip_handler) as url, HcbSoapClient() as client:
        client._url = url
        stop_response = await client.get_stop_info(
            SCHOOL_ID, ACCOUNT_ID, STUDENT_ONE_ID, HcbSoapClient.AM_ID
        )

    assert stop_response.vehicle_location is not None
    assert len(stop_response.student_stops) == 2


@pytest.mark.parametrize("status", [307, 308])
async def test_login_body_is_not_forwarded_to_other_origin(status: int) -> None:
    """A redirect must not send login credentials to the destination server."""
    forwarded_bodies: list[bytes] = []
    source_bodies: list[bytes] = []

    async def destination(request: web.Request) -> web.Response:
        forwarded_bodies.append(await request.read())
        return web.Response(text=read_file("s1157.xml"))

    async with _serve(destination) as destination_url:

        async def redirect(request: web.Request) -> web.Response:
            source_bodies.append(await request.read())
            return web.Response(status=status, headers={"Location": destination_url})

        async with _serve(redirect) as source_url, HcbSoapClient() as client:
            client._url = source_url
            with pytest.raises(HcbHttpError) as exc_info:
                await client.get_parent_info(SCHOOL_ID, USER_NAME, PASSWORD)

    assert exc_info.value.status_code == status
    assert len(source_bodies) == 1
    assert PASSWORD.encode() in source_bodies[0]
    assert forwarded_bodies == []

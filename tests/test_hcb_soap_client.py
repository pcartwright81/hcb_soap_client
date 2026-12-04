"""Test the hcb soap client."""

import socket
import traceback
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohttp import web

from hcb_soap_client.hcb_soap_client import HcbApiError, HcbSoapClient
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
    session.post.return_value.__aenter__.return_value.status = 200
    session.close = AsyncMock(return_value=None)
    return session


@pytest.fixture
def mock_session_with_response(mock_session: MagicMock) -> MagicMock:
    """Create a mock session factory that sets response text."""

    def _set_response(filename: str) -> MagicMock:
        mock_session.post.return_value.__aenter__.return_value.text.return_value = (
            read_file(filename)
        )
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


def test_init() -> None:
    """Test the init."""
    client = HcbSoapClient()
    assert client._url == "https://api.synovia.com/SynoviaApi.svc"
    assert client._owns_session is True

    client = HcbSoapClient("https://test.invalid/api", allow_custom_endpoint=True)
    assert client._url == "https://test.invalid/api"

    client = HcbSoapClient(None)
    assert client._url == "https://api.synovia.com/SynoviaApi.svc"

    # Test with provided session
    mock_session = MagicMock()
    client = HcbSoapClient(session=mock_session)
    assert client._session is mock_session
    assert client._owns_session is False


@patch("hcb_soap_client.hcb_soap_client.aiohttp.ClientSession")
async def test_context_manager(mock_client: MagicMock) -> None:
    """Test the async context manager creates and closes session."""
    mock_session = MagicMock()
    mock_session.close = AsyncMock(return_value=None)
    mock_client.return_value = mock_session

    async with HcbSoapClient() as client:
        assert client._session is mock_session
        mock_client.assert_called_once()

    mock_session.close.assert_called_once()
    assert client._session is None


async def test_context_manager_with_provided_session() -> None:
    """Test context manager does not close a provided session."""
    mock_session = MagicMock()
    mock_session.close = AsyncMock(return_value=None)

    async with HcbSoapClient(session=mock_session) as client:
        # Session should not be replaced
        assert client._session is mock_session

    # Should not close provided session
    mock_session.close.assert_not_called()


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
    """Test that API errors are raised properly."""
    mock_session = MagicMock()
    mock_response = MagicMock()
    mock_response.status = 500
    mock_response.text = AsyncMock(return_value="Internal Server Error")
    mock_session.post.return_value.__aenter__.return_value = mock_response
    mock_client.return_value.__aenter__.return_value = mock_session

    client = HcbSoapClient()
    with pytest.raises(HcbApiError) as exc_info:
        await client.get_school_id(SCHOOL_CODE)

    assert exc_info.value.status_code == 500
    assert "500" in str(exc_info.value)


def test_hcb_api_error() -> None:
    """Test HcbApiError exception."""
    error = HcbApiError("Test error", status_code=404)
    assert str(error) == "Test error"
    assert error.status_code == 404

    error_no_status = HcbApiError("Another error")
    assert error_no_status.status_code is None


@pytest.mark.parametrize(
    ("url", "allow_custom_endpoint"),
    [
        ("http://api.synovia.com/SynoviaApi.svc", False),
        ("http://test.invalid/api", True),
        ("https://test.invalid/api", False),
        ("https://api.synovia.com:444/SynoviaApi.svc", False),
        ("https://api.synovia.com/other", False),
        ("https://PRIVATE_VALUE@api.synovia.com/SynoviaApi.svc", True),
        ("https://api.synovia.com/SynoviaApi.svc?PRIVATE_VALUE", True),
        ("https://api.synovia.com/SynoviaApi.svc#PRIVATE_VALUE", True),
        ("https://api.synovia.com:PRIVATE_VALUE/SynoviaApi.svc", True),
        ("https://[PRIVATE_VALUE", True),
        ("https:///PRIVATE_VALUE", True),
    ],
)
def test_unsafe_endpoint_rejected_without_echoing_input(
    url: str, *, allow_custom_endpoint: bool
) -> None:
    """Reject unsafe destinations without putting URL contents in exceptions."""
    with pytest.raises(ValueError, match="API endpoint") as exc_info:
        HcbSoapClient(url, allow_custom_endpoint=allow_custom_endpoint)
    assert "PRIVATE_VALUE" not in str(exc_info.value)


def test_explicit_default_https_port() -> None:
    """Accept the equivalent vendor endpoint with an explicit HTTPS port."""
    client = HcbSoapClient("https://api.synovia.com:443/SynoviaApi.svc")
    assert client._url == "https://api.synovia.com:443/SynoviaApi.svc"


@patch("hcb_soap_client.hcb_soap_client.aiohttp.ClientSession")
@pytest.mark.parametrize("provided_session", [False, True])
@pytest.mark.parametrize("status", [300, 301, 302, 303, 304, 307, 308, 401, 500])
async def test_redirects_and_errors_do_not_expose_private_response(
    mock_client: MagicMock, status: int, *, provided_session: bool
) -> None:
    """Disable redirects on both session paths and never read error bodies."""
    session = MagicMock()
    response = session.post.return_value.__aenter__.return_value
    response.status = status
    response.text = AsyncMock(return_value="PRIVATE_RESPONSE")
    mock_client.return_value.__aenter__.return_value = session
    client = HcbSoapClient(session=session if provided_session else None)

    with pytest.raises(HcbApiError) as exc_info:
        await client.get_parent_info(SCHOOL_ID, USER_NAME, PASSWORD)

    session.post.assert_called_once()
    assert session.post.call_args.kwargs["allow_redirects"] is False
    assert "host" not in session.post.call_args.kwargs["headers"]
    response.text.assert_not_awaited()
    assert exc_info.value.status_code == status
    assert "PRIVATE_RESPONSE" not in str(exc_info.value)


@pytest.mark.parametrize(
    ("method", "payload"),
    [
        ("school", "<PRIVATE_RESPONSE"),
        (
            "parent",
            '<Root><TimeOfDay BeginTime="PRIVATE_RESPONSE" /></Root>',
        ),
        (
            "stops",
            '<Root><VehicleLocation LogTime="PRIVATE_RESPONSE" /></Root>',
        ),
        (
            "stops",
            '<Root><VehicleLocation Speed="PRIVATE_RESPONSE" /></Root>',
        ),
    ],
)
async def test_malformed_api_response_has_safe_error(
    mock_session: MagicMock, method: str, payload: str
) -> None:
    """Keep rejected XML and validation inputs out of API errors and tracebacks."""
    response = mock_session.post.return_value.__aenter__.return_value
    response.text = AsyncMock(return_value=payload)
    client = HcbSoapClient(session=mock_session)
    requests = {
        "school": lambda: client.get_school_id(SCHOOL_CODE),
        "parent": lambda: client.get_parent_info(SCHOOL_ID, USER_NAME, PASSWORD),
        "stops": lambda: client.get_stop_info(
            SCHOOL_ID, ACCOUNT_ID, STUDENT_ONE_ID, HcbSoapClient.AM_ID
        ),
    }
    with pytest.raises(HcbApiError, match="Unable to parse API response") as exc_info:
        await requests[method]()
    assert "PRIVATE_RESPONSE" not in "".join(traceback.format_exception(exc_info.value))
    assert exc_info.value.status_code is None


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
            # Override the private field only in this loopback transport test.
            # The public constructor separately rejects all HTTP endpoints.
            client._url = source_url
            with pytest.raises(HcbApiError) as exc_info:
                await client.get_parent_info(SCHOOL_ID, USER_NAME, PASSWORD)

    assert exc_info.value.status_code == status
    assert len(source_bodies) == 1
    assert PASSWORD.encode() in source_bodies[0]
    assert forwarded_bodies == []

# hcb_soap_client

A Python async SOAP client for the "Here Comes the Bus" API, used to track school bus locations and schedules.

## Installation

```bash
pip install hcb_soap_client
```

Or install from source:

```bash
git clone https://github.com/pcartwright81/hcb_soap_client.git
cd hcb_soap_client
pip install -e .
```

## Usage

### Basic Usage (Context Manager - Recommended)

Using the async context manager is the most efficient approach as it reuses the HTTP session across multiple requests:

```python
import asyncio
from hcb_soap_client import HcbSoapClient


async def main():
    async with HcbSoapClient() as client:
        # Get school ID from school code
        school_id = await client.get_school_id("YOUR_SCHOOL_CODE")

        # Login and get parent/account info
        account = await client.get_parent_info(school_id, "username", "password")
        print(f"Linked students: {len(account.students)}")

        # Get bus stop info for a student
        for student in account.students:
            # Use AM_ID for morning routes, PM_ID for afternoon
            stops = await client.get_stop_info(
                school_id,
                account.account_id,
                student.student_id,
                HcbSoapClient.AM_ID,  # or HcbSoapClient.PM_ID
            )

            if stops.vehicle_location and stops.vehicle_location.display_on_map:
                # Use the location in your application without logging it.
                print("A visible bus location was returned.")


asyncio.run(main())
```

### Simple Usage (Without Context Manager)

For one-off requests, you can use the client without a context manager. Note that this creates a new HTTP session for each request:

```python
async def simple_example():
    client = HcbSoapClient()
    school_id = await client.get_school_id("YOUR_SCHOOL_CODE")
```

### Using a Custom Session

You can provide your own `aiohttp.ClientSession` for advanced use cases:

```python
import aiohttp


async def custom_session_example():
    async with aiohttp.ClientSession() as session:
        client = HcbSoapClient(session=session)
        school_id = await client.get_school_id("YOUR_SCHOOL_CODE")
```

## API Reference

### `HcbSoapClient`

#### Constructor

```python
HcbSoapClient(
    url: str | None = None,
    session: aiohttp.ClientSession | None = None,
    *,
    allow_custom_endpoint: bool = False,
    allow_private_endpoints: bool = False,
    timeout: aiohttp.ClientTimeout = DEFAULT_TIMEOUT,
)
```

- `url`: Defaults to `https://api.synovia.com/SynoviaApi.svc`.
- `session`: Optional aiohttp session to reuse
- `allow_custom_endpoint`: Set to `True` only for an explicitly trusted alternate
  endpoint. Existing callers using an alternate endpoint must add this argument.
  All endpoints require HTTPS and reject embedded credentials, queries,
  fragments, empty ports, port `0`, dot-segments, control/format characters,
  backslashes, and whitespace. The SDK supplies no HTTP `Host` override; aiohttp
  derives it from the selected endpoint.
- `allow_private_endpoints`: Set to `True` (alongside `allow_custom_endpoint=True`)
  only when intentionally targeting loopback, link-local, or private-network hosts.
- `timeout`: Optional `aiohttp.ClientTimeout` applied to requests (defaults to
  30s total, 10s connect, 15s socket read).

### Privacy and transport behavior

Requests never follow HTTP redirects. Redirects and non-2xx HTTP responses raise
`HcbHttpError` with the status code but no response body or destination URL.
Responses exceeding `MAX_RESPONSE_BYTES` (both compressed and decompressed) raise
`HcbResponseTooLargeError`. Network and timeout failures raise `HcbConnectionError`,
SOAP faults and non-zero API status codes raise `HcbStatusError` (with a sanitized
`api_status_code` when present), and malformed API responses raise `HcbParseError`
without including rejected input. All five inherit from `HcbApiError`. Owned sessions
use `aiohttp.DummyCookieJar()` to avoid persisting cookies across requests and fail
fast with `RuntimeError` if reused after `close()`. Low-level model constructors and
`from_text()`/`from_bytes()` methods retain `ValueError`/`ValidationError` exceptions
while still enforcing size, DTD, SOAP envelope, fault, and status checks; use the
client's API methods when handling remote responses.

Credentials are sent to the selected endpoint in the login XML body. Use the
default endpoint unless you intentionally trust an alternate service with those
credentials. A caller-provided session must preserve TLS verification; avoid
request tracing or error reporting that captures payloads or local variables.

Response models are immutable (`frozen=True`) and contain names, identifiers, stop
addresses, and precise locations. Do not log model representations, dumps, raw XML,
or validation errors. The models retain a hidden vehicle's position for callers to
interpret; check `display_on_map` before displaying or forwarding it. A visible
marker alone does not establish GPS freshness or confirm that a child is on the bus.

Deploy applications with reviewed, patched dependencies and a hash-locked
requirements file. The SDK's minimum versions are not a deployment lock.

#### Class Attributes

- `AM_ID`: Time of day ID for morning routes
- `MID_ID`: Time of day ID for midday routes
- `PM_ID`: Time of day ID for afternoon routes

#### Methods

##### `close() -> None`

Close an owned HTTP session (no-op when using an externally provided session).

##### `get_school_id(school_code: str) -> str`

Look up the school ID from a school code.

##### `get_parent_info(school_id: str, username: str, password: str) -> AccountResponse`

Authenticate and retrieve account information including students and time of day options.

##### `get_stop_info(school_id: str, parent_id: str, student_id: str, time_of_day_id: str) -> StopResponse`

Get bus stop information and current vehicle location for a student.

### Exceptions

- `HcbApiError`: Base exception (`status_code: int | None`, `api_status_code: str | None`)
- `HcbConnectionError(HcbApiError)`: Network, TLS, or timeout failures (`error_kind: Literal["timeout", "tls", "network"]`)
- `HcbHttpError(HcbApiError)`: Non-2xx HTTP responses or redirects
- `HcbResponseTooLargeError(HcbApiError)`: Compressed or decompressed response exceeded `MAX_RESPONSE_BYTES`
- `HcbStatusError(HcbApiError)`: SOAP faults or non-zero API `<Status Code>`
- `HcbParseError(HcbApiError)`: Malformed XML, unsupported/corrupt encoding, missing `<Status>`, or validation errors

### Response Models

All response models are deeply immutable Pydantic `BaseModel` instances (`frozen=True`, `extra="forbid"`).

#### `AccountResponse`

- `account_id: str`
- `students: tuple[Student, ...]`
- `times: tuple[TimeOfDay, ...]`
- `get_time_of_day(name: str) -> TimeOfDay | None`

#### `Student`

- `student_id: str`
- `first_name: str`
- `last_name: str`

#### `TimeOfDay`

- `id: str`
- `name: str`
- `begin_time: time | None`
- `end_time: time | None`

#### `StopResponse`

- `vehicle_location: VehicleLocation | None`
- `student_stops: tuple[StudentStop, ...]`

#### `StudentStop`

- `name: str`
- `latitude: float | None`
- `longitude: float | None`
- `start_time: time | None`
- `stop_type: str`
- `substitute_vehicle_name: str`
- `vehicle_name: str`
- `stop_id: str`
- `arrival_time: time | None`
- `time_of_day_id: str`
- `vehicle_id: str`
- `esn: str`
- `tier_start_time: time | None`
- `bus_visibility_start_offset: int`

#### `VehicleLocation`

- `name: str` - Vehicle/bus name
- `latitude: float | None`
- `longitude: float | None`
- `log_time: datetime | None`
- `ignition: bool`
- `latent: bool`
- `time_zone_offset: int`
- `heading: str`
- `speed: int`
- `address: str`
- `message_code: int`
- `display_on_map: bool`

## Development

### Install development dependencies

```bash
pip install -e ".[dev,test]"
```

### Run tests

```bash
pytest
```

### Run linter and type checker

```bash
ruff check .
mypy
```

## License

MIT License - see [LICENSE](LICENSE) for details.

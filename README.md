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
)
```

- `url`: Defaults to `https://api.synovia.com/SynoviaApi.svc`.
- `session`: Optional aiohttp session to reuse
- `allow_custom_endpoint`: Set to `True` only for an explicitly trusted alternate
  endpoint. Existing callers using an alternate endpoint must add this argument.
  All endpoints require HTTPS and reject embedded credentials, queries, and
  fragments. The SDK supplies no HTTP `Host` override; aiohttp derives it from
  the selected endpoint.

### Privacy and transport behavior

Requests never follow HTTP redirects. Redirects and HTTP errors raise `HcbApiError`
with the status code but no response body or destination URL. Malformed API
responses also raise `HcbApiError` without including rejected input. Low-level
model constructors and `from_text()` methods retain their normal validation
exceptions; use the client's API methods when handling remote responses.

Credentials are sent to the selected endpoint in the login XML body. Use the
default endpoint unless you intentionally trust an alternate service with those
credentials. A caller-provided session must preserve TLS verification; avoid
request tracing or error reporting that captures payloads or local variables.

Response models contain names, identifiers, stop addresses, and precise locations.
Do not log model representations, dumps, raw XML, or validation errors. The models
retain a hidden vehicle's position for callers to interpret; check
`display_on_map` before displaying or forwarding it. A visible marker alone does
not establish GPS freshness or confirm that a child is on the bus.

Deploy applications with reviewed, patched dependencies and a hash-locked
requirements file. The SDK's minimum versions are not a deployment lock.

#### Class Attributes

- `AM_ID`: Time of day ID for morning routes
- `PM_ID`: Time of day ID for afternoon routes

#### Methods

##### `get_school_id(school_code: str) -> str`

Look up the school ID from a school code.

##### `get_parent_info(school_id: str, username: str, password: str) -> AccountResponse`

Authenticate and retrieve account information including students and time of day options.

##### `get_stop_info(school_id: str, parent_id: str, student_id: str, time_of_day_id: str) -> StopResponse`

Get bus stop information and current vehicle location for a student.

### Response Models

All response models are Pydantic `BaseModel` instances.

#### `AccountResponse`

- `account_id: str`
- `students: list[Student]`
- `times: list[TimeOfDay]`

#### `Student`

- `student_id: str`
- `first_name: str`
- `last_name: str`

#### `StopResponse`

- `vehicle_location: VehicleLocation | None`
- `student_stops: list[StudentStop]`

#### `VehicleLocation`

- `name: str` - Vehicle/bus name
- `latitude: float`
- `longitude: float`
- `log_time: datetime`
- `speed: int`
- `heading: str`
- `address: str`
- `ignition: bool`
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

### Run linter

```bash
ruff check .
```

## License

MIT License - see [LICENSE](LICENSE) for details.

"""Internal XML parsing and Pydantic validator utilities."""

from __future__ import annotations

import math
import re
import threading
from datetime import datetime, time
from functools import lru_cache
from typing import Annotated, Self

from lxml import etree
from pydantic import BaseModel, BeforeValidator, ConfigDict

MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB
_MAX_DATETIME_LEN = 64
_TRUTHY_YN = frozenset({"Y", "YES", "TRUE", "1"})
_FALSY_YN = frozenset({"N", "NO", "FALSE", "0", ""})
_XML_DECL_RE = re.compile(r"^\s*<\?xml\b[^?]*\?>", re.IGNORECASE)
METHOD_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,63}$")
_INT_RE = re.compile(r"^[+-]?[0-9]{1,18}$")
_MAX_ABS_INT = 10**18 - 1
_US_DATETIME_RE = re.compile(
    r"^(?P<month>[0-9]{1,2})/(?P<day>[0-9]{1,2})/(?P<year>[0-9]{4}) +"
    r"(?P<hour>[0-9]{1,2}):(?P<minute>[0-9]{2}):(?P<second>[0-9]{2})"
    r"(?: +(?P<ampm>AM|PM))?$",
    re.IGNORECASE | re.ASCII,
)

SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
TEMPURI_NS = "http://tempuri.org/"
SYNOVIA_NS = "Synovia.Api"

NSMAP: tuple[tuple[str, str], ...] = (
    ("s", SOAP_NS),
    ("t", TEMPURI_NS),
    ("api", SYNOVIA_NS),
)

_SOAP_ENVELOPE_TAG = f"{{{SOAP_NS}}}Envelope"
_SYNOVIA_API_TAG = f"{{{SYNOVIA_NS}}}SynoviaApi"

_FAULT_XPATH = etree.XPath("/s:Envelope/s:Body/s:Fault", namespaces=NSMAP)
_ANY_SYNOVIA_ROOT_XPATH = etree.XPath(
    "/s:Envelope/s:Body/t:*/t:*/api:SynoviaApi", namespaces=NSMAP
)
_STATUS_ELEM_XPATH = etree.XPath("./api:Status", namespaces=NSMAP)
_THREAD_LOCAL = threading.local()

_TWELVE_HOUR_MAX = 12


class SoapFaultError(ValueError):
    """Raised when a SOAP envelope contains a Fault element."""


class ApiStatusError(ValueError):
    """Raised when a SynoviaApi response reports a non-zero Status code."""

    def __init__(self, code: str) -> None:
        """Initialize with the raw API status code."""
        super().__init__("API XML contains a non-success status.")
        self.code = code


@lru_cache(maxsize=16)
def _get_method_root_xpath(method: str) -> etree.XPath:
    """Return a cached compiled XPath for a validated SOAP method name."""
    if not METHOD_NAME_RE.fullmatch(method):
        msg = "Invalid SOAP method name."
        raise ValueError(msg)
    return etree.XPath(
        f"/s:Envelope/s:Body/t:{method}Response/t:{method}Result/api:SynoviaApi",
        namespaces=NSMAP,
    )


def _get_xml_parser() -> etree.XMLParser:
    """Return a hardened thread-local lxml XMLParser instance."""
    parser: etree.XMLParser | None = getattr(_THREAD_LOCAL, "xml_parser", None)
    if parser is None:
        parser = etree.XMLParser(
            resolve_entities=False,
            no_network=True,
            dtd_validation=False,
            load_dtd=False,
            huge_tree=False,
            collect_ids=False,
            remove_comments=True,
            remove_pis=True,
        )
        _THREAD_LOCAL.xml_parser = parser
    return parser


def parse_xml_bytes(data: bytes) -> etree._Element:
    """Parse XML bytes with DTDs, entity resolution, and external access disabled."""
    try:
        root = etree.fromstring(data, parser=_get_xml_parser())
    except etree.XMLSyntaxError:
        _THREAD_LOCAL.xml_parser = None
        msg = "Invalid XML payload."
        raise ValueError(msg) from None
    if root.getroottree().docinfo.doctype:
        msg = "DOCTYPE declarations are not allowed in SOAP messages."
        raise ValueError(msg)
    return root


def parse_soap_envelope(
    data: bytes,
    *,
    expected_method: str | None = None,
) -> etree._Element:
    """Parse XML, validate SOAP fault and Synovia Status, and return SynoviaApi."""
    if len(data) > MAX_RESPONSE_BYTES:
        msg = "XML payload exceeded maximum allowed size."
        raise ValueError(msg)
    root = parse_xml_bytes(data)

    if xpath_elements(root, _FAULT_XPATH):
        msg = "SOAP XML contains a Fault element."
        raise SoapFaultError(msg)

    if root.tag == _SOAP_ENVELOPE_TAG:
        xpath = (
            _get_method_root_xpath(expected_method)
            if expected_method is not None
            else _ANY_SYNOVIA_ROOT_XPATH
        )
        matched_roots = xpath_elements(root, xpath)
        if len(matched_roots) > 1:
            msg = "Ambiguous SynoviaApi root elements in SOAP response."
            raise ValueError(msg)
        api_root: etree._Element | None = matched_roots[0] if matched_roots else None
    elif expected_method is None and root.tag == _SYNOVIA_API_TAG:
        api_root = root
    else:
        api_root = None

    if api_root is None:
        msg = "Missing SynoviaApi root element in SOAP response."
        raise ValueError(msg)

    status_elems = xpath_elements(api_root, _STATUS_ELEM_XPATH)
    if len(status_elems) != 1:
        msg = "SOAP API response missing Status code."
        raise ValueError(msg)
    status_code = status_elems[0].get("Code", "").strip()
    if not status_code:
        msg = "SOAP API response missing Status code."
        raise ValueError(msg)
    if status_code != "0":
        raise ApiStatusError(status_code)

    return api_root


def xpath_elements(
    root: etree._Element, compiled_xpath: etree.XPath
) -> list[etree._Element]:
    """Get elements from a compiled XPath expression."""
    result = compiled_xpath(root)
    if isinstance(result, list):
        return [item for item in result if isinstance(item, etree._Element)]  # noqa: SLF001
    return []


def parse_time_str(value: object) -> time:
    """Parse naive time string (HH:MM, HH:MM:SS, or HH:MM:SS.ffffff) to time."""
    if isinstance(value, time) and not isinstance(value, datetime):
        if value.tzinfo is not None:
            msg = "Invalid time format."
            raise ValueError(msg)
        return value
    if not isinstance(value, str):
        msg = "Invalid time format."
        raise ValueError(msg)  # noqa: TRY004
    cleaned = value.strip()
    if not cleaned or ":" not in cleaned:
        msg = "Invalid time format."
        raise ValueError(msg)
    try:
        parsed = time.fromisoformat(cleaned)
    except ValueError:
        msg = "Invalid time format."
        raise ValueError(msg) from None
    if parsed.tzinfo is not None:
        msg = "Invalid time format."
        raise ValueError(msg)
    return parsed


def parse_optional_time_str(value: object) -> time | None:
    """Parse optional naive time string, returning None for None or blank strings."""
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return parse_time_str(value)


def parse_yn_bool(value: object) -> bool:
    """Parse Y/N, Yes/No, True/False, 1/0 string (or bool) strictly to bool."""
    if isinstance(value, bool):
        return value
    if not isinstance(value, str):
        msg = "Invalid boolean value."
        raise ValueError(msg)  # noqa: TRY004
    normalized = value.strip().upper()
    if normalized in _TRUTHY_YN:
        return True
    if normalized in _FALSY_YN:
        return False
    msg = "Invalid boolean value."
    raise ValueError(msg)


def parse_float_str(value: object) -> float:
    """Parse finite float from string or number without echoing invalid input."""
    if isinstance(value, bool):
        msg = "Invalid float value."
        raise ValueError(msg)  # noqa: TRY004
    raw: str | int | float
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned or "_" in cleaned:
            msg = "Invalid float value."
            raise ValueError(msg)
        raw = cleaned
    elif isinstance(value, (int, float)):
        raw = value
    else:
        msg = "Invalid float value."
        raise ValueError(msg)  # noqa: TRY004

    try:
        result = float(raw)
    except ValueError:
        msg = "Invalid float value."
        raise ValueError(msg) from None
    except OverflowError:
        msg = "Non-finite float value."
        raise ValueError(msg) from None
    if not math.isfinite(result):
        msg = "Non-finite float value."
        raise ValueError(msg)
    return result


def parse_optional_float_str(value: object) -> float | None:
    """Parse optional finite float, returning None for None or blank strings."""
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return parse_float_str(value)


def parse_int_str(value: object) -> int:
    """Parse bounded ASCII int from string, defaulting to 0 for blank strings."""
    if isinstance(value, bool):
        msg = "Invalid integer value."
        raise ValueError(msg)  # noqa: TRY004
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            return 0
        if not _INT_RE.fullmatch(cleaned):
            msg = "Invalid integer value."
            raise ValueError(msg)
        return int(cleaned)
    if isinstance(value, int):
        if abs(value) > _MAX_ABS_INT:
            msg = "Invalid integer value."
            raise ValueError(msg)
        return value
    msg = "Invalid integer value."
    raise ValueError(msg)


def _parse_us_datetime(cleaned: str) -> datetime | None:
    """Parse US M/D/YYYY H:MM:SS [AM|PM] timestamps independent of process locale."""
    match = _US_DATETIME_RE.fullmatch(cleaned)
    if match is None:
        return None
    hour = int(match["hour"])
    ampm = match["ampm"]
    if ampm is not None:
        if not 1 <= hour <= _TWELVE_HOUR_MAX:
            msg = "Invalid datetime format."
            raise ValueError(msg)
        hour = 0 if hour == _TWELVE_HOUR_MAX else hour
        if ampm.upper() == "PM":
            hour += _TWELVE_HOUR_MAX
    try:
        return datetime(  # noqa: DTZ001
            int(match["year"]),
            int(match["month"]),
            int(match["day"]),
            hour,
            int(match["minute"]),
            int(match["second"]),
        )
    except ValueError:
        msg = "Invalid datetime format."
        raise ValueError(msg) from None


def parse_datetime_str(value: object) -> datetime:
    """Parse naive datetime string strictly without locale-dependent fallbacks."""
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            msg = "Timezone-aware datetimes are not supported."
            raise ValueError(msg)
        return value
    if not isinstance(value, str):
        msg = "Invalid datetime format."
        raise ValueError(msg)  # noqa: TRY004
    cleaned = value.strip()
    if not cleaned or len(cleaned) > _MAX_DATETIME_LEN:
        msg = "Invalid datetime format."
        raise ValueError(msg)
    us_parsed = _parse_us_datetime(cleaned)
    if us_parsed is not None:
        return us_parsed
    if ":" not in cleaned or not any(sep in cleaned for sep in ("T", "t", " ")):
        msg = "Invalid datetime format."
        raise ValueError(msg)
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        msg = "Invalid datetime format."
        raise ValueError(msg) from None
    if parsed.tzinfo is not None:
        msg = "Timezone-aware datetimes are not supported."
        raise ValueError(msg)
    return parsed


def parse_optional_datetime_str(value: object) -> datetime | None:
    """Parse optional datetime string, returning None for None or blank strings."""
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return parse_datetime_str(value)


class ImmutableModel(BaseModel):
    """Frozen base model rejecting unknown fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class XmlModel(ImmutableModel):
    """Shared XML deserialization base for SOAP response models."""

    @classmethod
    def from_api_root(cls, api_root: etree._Element) -> Self:
        """Create a new instance from a validated SynoviaApi XML element."""
        raise NotImplementedError

    @classmethod
    def from_bytes(cls, response_bytes: bytes) -> Self:
        """Create a new instance from XML bytes with size and SOAP error checks."""
        if not isinstance(response_bytes, bytes):
            msg = "XML payload must be bytes."
            raise TypeError(msg)
        api_root = parse_soap_envelope(response_bytes)
        return cls.from_api_root(api_root)

    @classmethod
    def from_text(cls, response_text: str) -> Self:
        """Create a new instance from XML text."""
        if not isinstance(response_text, str):
            msg = "XML payload must be a string."
            raise TypeError(msg)
        if len(response_text) > MAX_RESPONSE_BYTES:
            msg = "XML payload exceeded maximum allowed size."
            raise ValueError(msg)
        stripped = response_text.removeprefix("\ufeff")
        normalized = _XML_DECL_RE.sub("", stripped, count=1)
        encoded = normalized.encode("utf-8")
        if len(encoded) > MAX_RESPONSE_BYTES:
            msg = "XML payload exceeded maximum allowed size."
            raise ValueError(msg)
        return cls.from_bytes(encoded)


OptionalTimeStr = Annotated[time | None, BeforeValidator(parse_optional_time_str)]
YNBool = Annotated[bool, BeforeValidator(parse_yn_bool)]
OptionalFloatStr = Annotated[float | None, BeforeValidator(parse_optional_float_str)]
IntStr = Annotated[int, BeforeValidator(parse_int_str)]
OptionalDateTimeStr = Annotated[
    datetime | None, BeforeValidator(parse_optional_datetime_str)
]

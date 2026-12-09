"""Internal XML parsing and Pydantic validator utilities."""

from __future__ import annotations

import math
from datetime import datetime, time
from typing import Annotated, Self

from lxml import etree
from pydantic import BaseModel, BeforeValidator

MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB
_MAX_DATETIME_LEN = 64
_DATETIME_FORMATS = (
    "%m/%d/%Y %I:%M:%S %p",
    "%m/%d/%Y %H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
)
_TRUTHY_YN = frozenset({"Y", "YES", "TRUE", "1"})
_FALSY_YN = frozenset({"N", "NO", "FALSE", "0", ""})

_FAULT_XPATH = etree.XPath("//*[local-name()='Fault']")
_STATUS_CODE_XPATH = etree.XPath("//*[local-name()='Status']/@Code")


def parse_xml_bytes(data: bytes) -> etree._Element:
    """Parse XML bytes with DTDs, entity resolution, and external access disabled."""
    xml_parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        dtd_validation=False,
        load_dtd=False,
        huge_tree=False,
    )
    root = etree.fromstring(data, parser=xml_parser)
    if root.getroottree().docinfo.doctype:
        msg = "DOCTYPE declarations are not allowed in SOAP messages."
        raise ValueError(msg)
    return root


def xpath_attr(root: etree._Element, compiled_xpath: etree.XPath) -> str:
    """Get first attribute result from a compiled XPath expression, or empty string."""
    result = compiled_xpath(root)
    if isinstance(result, list) and result:
        return str(result[0])
    return ""


def xpath_element(
    root: etree._Element, compiled_xpath: etree.XPath
) -> etree._Element | None:
    """Get first element from a compiled XPath expression, or None."""
    result = compiled_xpath(root)
    if isinstance(result, list) and result and isinstance(result[0], etree._Element):  # noqa: SLF001
        return result[0]
    return None


def xpath_elements(
    root: etree._Element, compiled_xpath: etree.XPath
) -> list[etree._Element]:
    """Get elements from a compiled XPath expression."""
    result = compiled_xpath(root)
    if isinstance(result, list):
        return [item for item in result if isinstance(item, etree._Element)]  # noqa: SLF001
    return []


def parse_time_str(value: object) -> time:
    """Parse time string (HH:MM, HH:MM:SS, or HH:MM:SS.ffffff) to time object."""
    if isinstance(value, time) and not isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        msg = "Invalid time format."
        raise ValueError(msg)  # noqa: TRY004
    cleaned = value.strip()
    if not cleaned:
        return time(0, 0, 0)
    if ":" not in cleaned:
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
    """Parse finite float from string, defaulting to 0.0 for empty/blank string."""
    if isinstance(value, bool):
        msg = "Invalid float value."
        raise ValueError(msg)  # noqa: TRY004
    if isinstance(value, str):
        cleaned = value.strip()
        result = 0.0 if not cleaned else float(cleaned)
    elif isinstance(value, (int, float)):
        result = float(value)
    else:
        msg = "Invalid float value."
        raise ValueError(msg)  # noqa: TRY004
    if not math.isfinite(result):
        msg = "Non-finite float value."
        raise ValueError(msg)
    return result


def parse_int_str(value: object) -> int:
    """Parse int from string, defaulting to 0 for empty/blank string."""
    if isinstance(value, bool):
        msg = "Invalid integer value."
        raise ValueError(msg)  # noqa: TRY004
    if isinstance(value, str):
        cleaned = value.strip()
        return 0 if not cleaned else int(cleaned)
    if isinstance(value, int):
        return value
    msg = "Invalid integer value."
    raise ValueError(msg)


def parse_datetime_str(value: object) -> datetime:
    """Parse datetime string strictly without heuristic fallbacks."""
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        msg = "Invalid datetime format."
        raise ValueError(msg)  # noqa: TRY004
    cleaned = value.strip()
    if not cleaned or len(cleaned) > _MAX_DATETIME_LEN:
        msg = "Invalid datetime format."
        raise ValueError(msg)
    for fmt in _DATETIME_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt)  # noqa: DTZ007
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(cleaned)
    except ValueError:
        msg = "Invalid datetime format."
        raise ValueError(msg) from None


def parse_optional_datetime_str(value: object) -> datetime | None:
    """Parse optional datetime string, returning None for None or blank strings."""
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return parse_datetime_str(value)


class _XmlModel(BaseModel):
    """Shared XML deserialization base for SOAP response models."""

    @classmethod
    def _from_root(cls, root: etree._Element) -> Self:
        """Create a new instance from a parsed XML root element."""
        raise NotImplementedError

    @classmethod
    def from_bytes(cls, response_bytes: bytes) -> Self:
        """Create a new instance from XML bytes with size and SOAP error checks."""
        if len(response_bytes) > MAX_RESPONSE_BYTES:
            msg = "XML payload exceeded maximum allowed size."
            raise ValueError(msg)
        root = parse_xml_bytes(response_bytes)
        if xpath_elements(root, _FAULT_XPATH):
            msg = "SOAP XML contains a Fault element."
            raise ValueError(msg)
        status_code = xpath_attr(root, _STATUS_CODE_XPATH).strip()
        if status_code and status_code != "0":
            msg = "API XML contains a non-success status."
            raise ValueError(msg)
        return cls._from_root(root)

    @classmethod
    def from_text(cls, response_text: str) -> Self:
        """Create a new instance from XML text."""
        return cls.from_bytes(response_text.encode())


TimeStr = Annotated[time, BeforeValidator(parse_time_str)]
YNBool = Annotated[bool, BeforeValidator(parse_yn_bool)]
FloatStr = Annotated[float, BeforeValidator(parse_float_str)]
IntStr = Annotated[int, BeforeValidator(parse_int_str)]
DateTimeStr = Annotated[datetime, BeforeValidator(parse_datetime_str)]
OptionalDateTimeStr = Annotated[
    datetime | None, BeforeValidator(parse_optional_datetime_str)
]

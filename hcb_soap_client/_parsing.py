"""Internal XML parsing and Pydantic validator utilities."""

import math
from datetime import datetime, time
from typing import Annotated

from dateutil import parser
from lxml import etree
from pydantic import BeforeValidator

_MIN_TIME_PARTS = 2
_PARTS_WITH_SECONDS = 3


def parse_xml_bytes(data: bytes) -> etree._Element:
    """Parse XML bytes with entity resolution and external access disabled."""
    xml_parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        dtd_validation=False,
        load_dtd=False,
        huge_tree=False,
    )
    return etree.fromstring(data, parser=xml_parser)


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
    if isinstance(result, list) and result and etree.iselement(result[0]):
        return result[0]
    return None


def xpath_elements(
    root: etree._Element, compiled_xpath: etree.XPath
) -> list[etree._Element]:
    """Get elements from a compiled XPath expression."""
    result = compiled_xpath(root)
    if isinstance(result, list):
        return [item for item in result if etree.iselement(item)]
    return []


def parse_time_str(value: str | time) -> time:
    """Parse time string (HH:MM or HH:MM:SS) to time object."""
    if isinstance(value, time):
        return value
    parts = value.strip().split(":")
    if len(parts) not in (_MIN_TIME_PARTS, _PARTS_WITH_SECONDS):
        msg = "Invalid time format."
        raise ValueError(msg)
    return time(
        hour=int(parts[0]),
        minute=int(parts[1]),
        second=int(parts[2]) if len(parts) == _PARTS_WITH_SECONDS else 0,
    )


def parse_yn_bool(value: str | bool) -> bool:  # noqa: FBT001
    """Parse Y/N or Yes/No string (or bool) to bool."""
    if isinstance(value, bool):
        return value
    return str(value).strip().upper().startswith("Y")


def parse_float_str(value: str | float) -> float:
    """Parse finite float from string, defaulting to 0.0 for empty string."""
    result = 0.0 if value == "" else float(value)
    if not math.isfinite(result):
        msg = "Non-finite float value."
        raise ValueError(msg)
    return result


def parse_int_str(value: str | int) -> int:
    """Parse int from string, defaulting to 0 for empty string."""
    return 0 if value == "" else int(value)


def parse_datetime_str(value: str | datetime) -> datetime:
    """Parse datetime string or pass through existing datetime."""
    if isinstance(value, datetime):
        return value
    return parser.parse(value)


TimeStr = Annotated[time, BeforeValidator(parse_time_str)]
YNBool = Annotated[bool, BeforeValidator(parse_yn_bool)]
FloatStr = Annotated[float, BeforeValidator(parse_float_str)]
IntStr = Annotated[int, BeforeValidator(parse_int_str)]
DateTimeStr = Annotated[datetime, BeforeValidator(parse_datetime_str)]

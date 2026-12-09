"""Internal SOAP envelope building and response parsing utilities."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from lxml import etree
from lxml.builder import ElementMaker
from pydantic import ValidationError

from ._parsing import (
    METHOD_NAME_RE,
    NSMAP,
    SOAP_NS,
    TEMPURI_NS,
    ApiStatusError,
    SoapFaultError,
    parse_soap_envelope,
    xpath_elements,
)
from .exceptions import HcbParseError, HcbStatusError

if TYPE_CHECKING:
    from collections.abc import Callable

    from lxml.etree import _Element

_LOGGER = logging.getLogger(__name__)

_THREAD_PARSE_THRESHOLD = 64 * 1024  # 64 KiB
_MAX_PARAM_LEN = 4096
_MAX_STATUS_CODE_LEN = 32

# Element makers for different namespaces
SOAP = ElementMaker(namespace=SOAP_NS, nsmap={"soap": SOAP_NS})
TEMPURI = ElementMaker(namespace=TEMPURI_NS, nsmap={None: TEMPURI_NS})

# Pre-compiled anchored XPath expressions
_CUSTOMER_XPATH = etree.XPath(
    "./api:ValidateCustomerAccountNumber/api:Customer", namespaces=NSMAP
)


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
    except etree.XPathError, ValueError, OverflowError:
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
    except etree.XPathError, ValueError, OverflowError:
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
    customers = xpath_elements(api_root, _CUSTOMER_XPATH)
    if len(customers) != 1:
        msg = "Missing or ambiguous Customer element in API response."
        raise ValueError(msg)
    school_id = customers[0].get("ID", "").strip()
    if not school_id:
        msg = "Missing Customer ID in API response."
        raise ValueError(msg)
    return school_id


def _require_non_empty(value: str, field_name: str) -> str:
    """Validate and trim a required non-blank string parameter."""
    if not isinstance(value, str) or not (cleaned := value.strip()):
        msg = f"{field_name} must be a non-empty string."
        raise ValueError(msg)
    return cleaned


def _require_non_empty_secret(value: str, field_name: str) -> str:
    """Validate that a required secret string is non-empty without stripping."""
    if not isinstance(value, str) or not value:
        msg = f"{field_name} must be a non-empty string."
        raise ValueError(msg)
    return value


def _build_soap_envelope(method: str, params: list[tuple[str, str]]) -> bytes:
    """Build a complete SOAP envelope with the given method and parameters."""
    if not isinstance(method, str) or not METHOD_NAME_RE.fullmatch(method):
        msg = "Invalid SOAP method name."
        raise ValueError(msg)
    param_elements: list[_Element] = []
    for name, value in params:
        if not isinstance(name, str) or not METHOD_NAME_RE.fullmatch(name):
            msg = "Invalid SOAP parameter name."
            raise ValueError(msg)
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

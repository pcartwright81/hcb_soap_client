"""Internal HTTP transport, endpoint validation, and bounded decompression."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
import unicodedata
import zlib
from types import MappingProxyType
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlsplit

import aiohttp
from aiohttp.abc import AbstractResolver, ResolveResult
from aiohttp.resolver import DefaultResolver

from ._parsing import MAX_RESPONSE_BYTES
from .exceptions import HcbHttpError, HcbParseError, HcbResponseTooLargeError

if TYPE_CHECKING:
    from collections.abc import Mapping

_LOGGER = logging.getLogger(__name__)

# App version used in headers and parameters
APP_VERSION = "3.6.0"
DEFAULT_URL = "https://api.synovia.com/SynoviaApi.svc"
DEFAULT_TIMEOUT = aiohttp.ClientTimeout(total=30, connect=10, sock_read=15)
_READ_CHUNK_SIZE = 64 * 1024  # 64 KiB
_THREAD_DECOMPRESS_THRESHOLD = 32 * 1024  # 32 KiB
_MAX_COMPRESSED_BYTES = MAX_RESPONSE_BYTES
_HTTP_OK_MIN = 200
_HTTP_OK_MAX = 300
_FORBIDDEN_UNICODE_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co"})

DEFAULT_HEADERS: Mapping[str, str] = MappingProxyType(
    {
        "app-version": APP_VERSION,
        "app-name": "hctb",
        "client-version": APP_VERSION,
        "user-agent": f"hctb/{APP_VERSION} App-Press/{APP_VERSION}",
        "cache-control": "no-cache",
        "content-type": "text/xml; charset=utf-8",
        "accept-encoding": "gzip",
    }
)


def _has_forbidden_url_chars(url: str) -> bool:
    """Return True if the URL has control, format, whitespace, or delimiter chars."""
    return any(
        ch in "?#\\"
        or ch.isspace()
        or unicodedata.category(ch) in _FORBIDDEN_UNICODE_CATEGORIES
        for ch in url
    )


_NAT64_WELL_KNOWN = ipaddress.IPv6Network("64:ff9b::/96")
_SIIT_TRANSLATED = ipaddress.IPv6Network("::ffff:0:0:0/96")
_IPV4_COMPAT_DEPRECATED = ipaddress.IPv6Network("::/96")
_MAX_GZIP_MEMBERS = 16


def _is_global_ip(raw_ip: str) -> bool:
    """Return True only if raw_ip is a globally routable IP address."""
    addr = ipaddress.ip_address(raw_ip.split("%", 1)[0])
    if isinstance(addr, ipaddress.IPv6Address):
        if addr in _IPV4_COMPAT_DEPRECATED:
            return False
        if addr.ipv4_mapped is not None:
            return addr.ipv4_mapped.is_global
        if addr in _NAT64_WELL_KNOWN or addr in _SIIT_TRANSLATED:
            embedded_v4 = ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)
            return embedded_v4.is_global
    return addr.is_global


def _is_non_global_host(hostname: str) -> bool:
    """Return True for localhost (including FQDN dot) or non-global IP literals."""
    normalized = hostname.rstrip(".")
    if not normalized or normalized == "localhost" or normalized.endswith(".localhost"):
        return True
    try:
        return not _is_global_ip(normalized)
    except ValueError:
        return False


class _PublicOnlyResolver(AbstractResolver):
    """Resolver wrapper that rejects non-global resolved IP addresses."""

    def __init__(self) -> None:
        """Initialize the wrapped aiohttp DefaultResolver."""
        self._inner = DefaultResolver()

    async def resolve(
        self,
        host: str,
        port: int = 0,
        family: socket.AddressFamily = socket.AF_INET,
    ) -> list[ResolveResult]:
        """Resolve host and reject any private, loopback, or non-global address."""
        results = await self._inner.resolve(host, port, family)
        for entry in results:
            if not _is_global_ip(entry["host"]):
                msg = "Resolved API endpoint address is not publicly routable."
                raise OSError(msg)
        return results

    async def close(self) -> None:
        """Close the underlying resolver."""
        await self._inner.close()


def _validate_url(
    url: str,
    *,
    allow_custom_endpoint: bool,
    allow_private_endpoints: bool = False,
) -> str:
    """Validate an endpoint without including its contents in error messages."""
    if allow_private_endpoints and not allow_custom_endpoint:
        msg = "allow_private_endpoints=True requires allow_custom_endpoint=True."
        raise ValueError(msg)
    if not isinstance(url, str) or not url or _has_forbidden_url_chars(url):
        msg = (
            "API endpoints require HTTPS and must not contain credentials, "
            "queries, fragments, control characters, or whitespace."
        )
        raise ValueError(msg)
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        msg = "Invalid API endpoint."
        raise ValueError(msg) from None

    raw_segments = parsed.path.split("/")
    decoded_segments = unquote(parsed.path).split("/")
    if (
        parsed.scheme != "https"
        or not hostname
        or parsed.netloc.endswith(":")
        or port == 0
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or "." in raw_segments
        or ".." in raw_segments
        or "." in decoded_segments
        or ".." in decoded_segments
    ):
        msg = (
            "API endpoints require HTTPS and must not contain credentials, "
            "queries, fragments, empty ports, or dot-segments."
        )
        raise ValueError(msg)
    if not allow_custom_endpoint and (
        hostname != "api.synovia.com"
        or port not in (None, 443)
        or parsed.path != "/SynoviaApi.svc"
    ):
        msg = "Custom API endpoints require allow_custom_endpoint=True."
        raise ValueError(msg)
    if (
        allow_custom_endpoint
        and not allow_private_endpoints
        and _is_non_global_host(hostname)
    ):
        msg = "Private, loopback, and link-local API endpoints are not allowed."
        raise ValueError(msg)
    return url


def _get_content_encoding(headers: Mapping[str, str]) -> str:
    """Return a single normalized Content-Encoding token, rejecting stacked codecs."""
    getall = getattr(headers, "getall", None)
    if callable(getall):
        raw_values = list(getall("Content-Encoding", []))
    else:
        raw_values = [
            value for key, value in headers.items() if key.lower() == "content-encoding"
        ]
    tokens = [
        token.strip().lower()
        for value in raw_values
        for token in value.split(",")
        if token.strip()
    ]
    if not tokens:
        return ""
    if len(tokens) > 1:
        msg = "Unsupported Content-Encoding in API response."
        raise HcbParseError(msg)
    return "gzip" if tokens[0] == "x-gzip" else tokens[0]


def _check_response(response: aiohttp.ClientResponse, method: str) -> None:
    """Check the response for HTTP status errors and raise if necessary."""
    if not (_HTTP_OK_MIN <= response.status < _HTTP_OK_MAX):
        # Do not read or include response bodies or redirect destinations.
        _LOGGER.warning(
            "SOAP request failed: method=%s status=%d", method, response.status
        )
        msg = f"API request failed with status {response.status}."
        raise HcbHttpError(msg, status_code=response.status)


def _decompress_into(
    decompressor: zlib._Decompress,
    raw: bytes,
    out_buf: bytearray,
    member_count: int,
) -> tuple[zlib._Decompress, int]:
    """Decompress chunk (including bounded multi-member gzip) within limits."""
    pending = raw
    while pending:
        out_remaining = MAX_RESPONSE_BYTES + 1 - len(out_buf)
        try:
            part = decompressor.decompress(pending, out_remaining)
        except zlib.error:
            msg = "Unable to decode compressed API response."
            raise HcbParseError(msg) from None
        out_buf.extend(part)
        if len(out_buf) > MAX_RESPONSE_BYTES or decompressor.unconsumed_tail:
            msg = "API response exceeded maximum allowed size."
            raise HcbResponseTooLargeError(msg)
        if decompressor.eof:
            pending = decompressor.unused_data
            if pending:
                member_count += 1
                if member_count > _MAX_GZIP_MEMBERS:
                    msg = "Unable to decode compressed API response."
                    raise HcbParseError(msg)
                decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
        else:
            break
    return decompressor, member_count


def _flush_decompressor(decompressor: zlib._Decompress, total_out: int) -> bytes:
    """Flush remaining gzip bytes without oversized allocation and verify EOF."""
    if decompressor.unconsumed_tail:
        msg = "API response exceeded maximum allowed size."
        raise HcbResponseTooLargeError(msg)
    try:
        tail = decompressor.flush()
    except zlib.error:
        msg = "Unable to decode compressed API response."
        raise HcbParseError(msg) from None
    if total_out + len(tail) > MAX_RESPONSE_BYTES:
        msg = "API response exceeded maximum allowed size."
        raise HcbResponseTooLargeError(msg)
    if not decompressor.eof or decompressor.unused_data:
        msg = "Unable to decode compressed API response."
        raise HcbParseError(msg)
    return tail


async def _read_bounded(response: aiohttp.ClientResponse) -> bytes:
    """Read and optionally gzip-decompress response body up to MAX_RESPONSE_BYTES."""
    encoding = _get_content_encoding(response.headers)
    if encoding not in ("", "identity", "gzip"):
        msg = "Unsupported Content-Encoding in API response."
        raise HcbParseError(msg)

    if (
        response.content_length is not None
        and response.content_length > _MAX_COMPRESSED_BYTES
    ):
        msg = "API response exceeded maximum allowed size."
        raise HcbResponseTooLargeError(msg)

    decompressor = (
        zlib.decompressobj(16 + zlib.MAX_WBITS) if encoding == "gzip" else None
    )
    out_buf = bytearray()
    wire_bytes = 0
    member_count = 1

    while True:
        wire_remaining = _MAX_COMPRESSED_BYTES + 1 - wire_bytes
        raw = await response.content.read(min(_READ_CHUNK_SIZE, wire_remaining))
        if not raw:
            break
        wire_bytes += len(raw)
        if wire_bytes > _MAX_COMPRESSED_BYTES:
            msg = "API response exceeded maximum allowed size."
            raise HcbResponseTooLargeError(msg)

        if decompressor is None:
            out_buf.extend(raw)
        elif (
            len(raw) >= _THREAD_DECOMPRESS_THRESHOLD
            or len(out_buf) >= _THREAD_DECOMPRESS_THRESHOLD
        ):
            decompressor, member_count = await asyncio.to_thread(
                _decompress_into, decompressor, raw, out_buf, member_count
            )
        else:
            decompressor, member_count = _decompress_into(
                decompressor, raw, out_buf, member_count
            )

    if decompressor is not None:
        out_buf.extend(_flush_decompressor(decompressor, len(out_buf)))

    return bytes(out_buf)

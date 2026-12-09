"""Public exception hierarchy for the HCB SOAP client."""

from __future__ import annotations

from typing import Literal

type ConnectionErrorKind = Literal["timeout", "tls", "network"]


class HcbApiError(Exception):
    """Base exception raised when the HCB API returns an error."""

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        api_status_code: str | None = None,
    ) -> None:
        """Initialize the exception."""
        super().__init__(message)
        self.status_code = status_code
        self.api_status_code = api_status_code


class HcbConnectionError(HcbApiError):
    """Exception raised on network, TLS, or timeout errors."""

    def __init__(
        self,
        message: str,
        *,
        error_kind: ConnectionErrorKind = "network",
    ) -> None:
        """Initialize the connection exception with a sanitized failure kind."""
        super().__init__(message)
        self.error_kind = error_kind


class HcbHttpError(HcbApiError):
    """Exception raised when the server returns a non-2xx HTTP status."""


class HcbResponseTooLargeError(HcbApiError):
    """Exception raised when a response exceeds MAX_RESPONSE_BYTES."""


class HcbStatusError(HcbApiError):
    """Exception raised when the API returns a SOAP Fault or non-zero Status code."""


class HcbParseError(HcbApiError):
    """Exception raised when the API response cannot be parsed or validated."""

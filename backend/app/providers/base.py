"""Provider-independent payment interface and structured provider errors."""

from abc import ABC, abstractmethod
from typing import Any


class ProviderError(Exception):
    """Base structured error for payment provider operations."""

    def __init__(
        self,
        message: str,
        code: str = "PROVIDER_ERROR",
        status_code: int = 502,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.retryable = retryable


class ProviderAuthError(ProviderError):
    """Raised when provider OAuth authentication fails."""

    def __init__(self, message: str = "Provider authentication failed") -> None:
        super().__init__(message, code="PROVIDER_AUTH_ERROR", status_code=401, retryable=False)


class ProviderRateLimitError(ProviderError):
    """Raised when provider returns HTTP 429 rate limiting."""

    def __init__(self, message: str = "Provider rate limit exceeded", retry_after: int = 5) -> None:
        super().__init__(message, code="PROVIDER_RATE_LIMIT", status_code=429, retryable=True)
        self.retry_after = retry_after


class ProviderDisabledError(ProviderError):
    """Raised when a disabled provider (e.g. LivePayPalProvider) is requested."""

    def __init__(self, message: str = "Live-money operations are disabled for this platform") -> None:
        super().__init__(message, code="PROVIDER_DISABLED", status_code=403, retryable=False)


class PaymentProvider(ABC):
    """Common interface implemented by MockPayPalProvider and SandboxPayPalProvider."""

    provider_name: str = "base"

    @abstractmethod
    async def list_transactions(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        """List transactions with pagination and optional filters."""

    @abstractmethod
    async def list_invoices(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        """List invoices with pagination and optional filters."""

    @abstractmethod
    async def create_invoice(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Create and optionally send an invoice."""

    @abstractmethod
    async def get_invoice(self, invoice_id: str) -> dict[str, Any]:
        """Retrieve invoice details by provider or internal ID."""

    @abstractmethod
    async def list_disputes(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        """List disputes with pagination and optional filters."""

    @abstractmethod
    async def get_dispute(self, dispute_id: str) -> dict[str, Any]:
        """Retrieve dispute details by ID."""

    @abstractmethod
    async def refund_payment(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Issue a refund against a captured payment."""


class LivePayPalProvider(PaymentProvider):
    """Extension point only; live-money operations are permanently disabled."""

    provider_name = "PAYPAL_LIVE"

    def _disabled(self) -> None:
        raise ProviderDisabledError(
            "LivePayPalProvider is disabled: real-money operations are not permitted."
        )

    async def list_transactions(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        self._disabled()

    async def list_invoices(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        self._disabled()

    async def create_invoice(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._disabled()

    async def get_invoice(self, invoice_id: str) -> dict[str, Any]:
        self._disabled()

    async def list_disputes(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        self._disabled()

    async def get_dispute(self, dispute_id: str) -> dict[str, Any]:
        self._disabled()

    async def refund_payment(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._disabled()


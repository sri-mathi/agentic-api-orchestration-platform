"""PayPal Sandbox REST connector with OAuth 2.0 token caching, retries, and pagination."""

import time
from typing import Any

import httpx
import structlog
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.config import get_settings
from app.providers.base import (
    PaymentProvider,
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
)

logger = structlog.get_logger(__name__)


class SandboxPayPalProvider(PaymentProvider):
    """Connects to PayPal Sandbox REST APIs using OAuth 2.0 client credentials."""

    provider_name = "PAYPAL_SANDBOX"

    def __init__(self) -> None:
        self.settings = get_settings()
        self.base_url = self.settings.PAYPAL_BASE_URL.rstrip("/")
        if "sandbox" not in self.base_url:
            raise ProviderError(
                "SandboxPayPalProvider refuses non-sandbox base URL",
                code="UNSAFE_BASE_URL",
                status_code=403,
            )
        self._access_token: str | None = None
        self._token_expires_at: float = 0.0

    async def _get_access_token(self) -> str:
        """Fetch and cache OAuth 2.0 bearer token until 60s before expiry."""
        now = time.time()
        if self._access_token and now < (self._token_expires_at - 60):
            return self._access_token

        if not self.settings.PAYPAL_CLIENT_ID or not self.settings.PAYPAL_CLIENT_SECRET:
            raise ProviderAuthError("PayPal Sandbox credentials are not configured")

        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                f"{self.base_url}/v1/oauth2/token",
                auth=(self.settings.PAYPAL_CLIENT_ID, self.settings.PAYPAL_CLIENT_SECRET),
                data={"grant_type": "client_credentials"},
                headers={"Accept": "application/json"},
            )

        if response.status_code != 200:
            logger.warning("paypal_oauth_failed", status_code=response.status_code)
            raise ProviderAuthError(
                f"PayPal OAuth failed with HTTP {response.status_code}"
            )

        payload = response.json()
        self._access_token = payload["access_token"]
        self._token_expires_at = now + int(payload.get("expires_in", 3600))
        return self._access_token

    @retry(
        retry=retry_if_exception_type(ProviderRateLimitError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        reraise=True,
    )
    async def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Execute an authenticated Sandbox HTTP request with timeout & rate-limit handling."""
        token = await self._get_access_token()
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if extra_headers:
            headers.update(extra_headers)

        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.request(
                method=method,
                url=f"{self.base_url}{path}",
                params=params,
                json=json_body,
                headers=headers,
            )

        if response.status_code == 429:
            retry_after = int(response.headers.get("Retry-After", "2"))
            raise ProviderRateLimitError("PayPal Sandbox rate limit hit", retry_after=retry_after)

        if response.status_code >= 400:
            logger.warning("paypal_sandbox_error", path=path, status_code=response.status_code)
            raise ProviderError(
                f"PayPal Sandbox error HTTP {response.status_code}",
                code="PAYPAL_API_ERROR",
                status_code=response.status_code,
                retryable=response.status_code >= 500,
            )

        return response.json() if response.content else {}

    async def execute_raw(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Execute a validated REST operation against PayPal Sandbox using OAuth 2.0."""
        data = await self._request(
            method=method.upper(),
            path=path,
            params=params,
            json_body=json_body,
            extra_headers=extra_headers,
        )
        return {"raw": data, "provider": self.provider_name}

    async def list_transactions(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        filters = filters or {}
        params = {
            "start_date": filters.get("start_date", "2026-01-01T00:00:00-0700"),
            "end_date": filters.get("end_date", "2026-12-31T23:59:59-0700"),
            "page": filters.get("page", 1),
            "page_size": filters.get("page_size", 20),
        }
        data = await self._request("GET", "/v1/reporting/transactions", params=params)
        return {
            "items": data.get("transaction_details", []),
            "total": data.get("total_items", 0),
            "page": data.get("page", 1),
            "page_size": params["page_size"],
            "provider": self.provider_name,
        }

    async def list_invoices(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        filters = filters or {}
        params = {
            "page": filters.get("page", 1),
            "page_size": filters.get("page_size", 20),
            "total_required": "true",
        }
        data = await self._request("GET", "/v2/invoicing/invoices", params=params)
        return {
            "items": data.get("items", []),
            "total": data.get("total_items", 0),
            "page": params["page"],
            "page_size": params["page_size"],
            "provider": self.provider_name,
        }

    async def create_invoice(self, payload: dict[str, Any]) -> dict[str, Any]:
        headers = {}
        if payload.get("idempotency_key"):
            headers["PayPal-Request-Id"] = str(payload["idempotency_key"])
        invoice_body = {
            "detail": {
                "currency_code": str(payload.get("currency", "USD")).upper(),
                "note": payload.get("note", "Created via Datazoic Platform"),
            },
            "primary_recipients": [
                {"billing_info": {"email_address": payload.get("email", "sb-buyer@example.com")}}
            ],
            "items": [
                {
                    "name": payload.get("item_name", "Service Charge"),
                    "quantity": "1",
                    "unit_amount": {
                        "currency_code": str(payload.get("currency", "USD")).upper(),
                        "value": str(payload["amount"]),
                    },
                }
            ],
        }
        data = await self._request(
            "POST", "/v2/invoicing/invoices", json_body=invoice_body, extra_headers=headers
        )
        return {"raw": data, "provider": self.provider_name}

    async def get_invoice(self, invoice_id: str) -> dict[str, Any]:
        data = await self._request("GET", f"/v2/invoicing/invoices/{invoice_id}")
        return {"raw": data, "provider": self.provider_name}

    async def list_disputes(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        filters = filters or {}
        params = {"page_size": filters.get("page_size", 20)}
        if filters.get("next_page_token"):
            params["next_page_token"] = filters["next_page_token"]
        data = await self._request("GET", "/v1/customer/disputes", params=params)
        return {
            "items": data.get("items", []),
            "links": data.get("links", []),
            "provider": self.provider_name,
        }

    async def get_dispute(self, dispute_id: str) -> dict[str, Any]:
        data = await self._request("GET", f"/v1/customer/disputes/{dispute_id}")
        return {"raw": data, "provider": self.provider_name}

    async def refund_payment(self, payload: dict[str, Any]) -> dict[str, Any]:
        capture_id = payload["payment_id"]
        headers = {}
        if payload.get("idempotency_key"):
            headers["PayPal-Request-Id"] = str(payload["idempotency_key"])
        body = {
            "amount": {
                "value": str(payload["amount"]),
                "currency_code": str(payload.get("currency", "USD")).upper(),
            },
            "note_to_payer": payload.get("reason", "Refund issued"),
        }
        data = await self._request(
            "POST", f"/v2/payments/captures/{capture_id}/refund", json_body=body, extra_headers=headers
        )
        return {"raw": data, "provider": self.provider_name}


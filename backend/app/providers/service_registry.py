"""Reusable multi-service REST provider interface and registry."""

from abc import ABC, abstractmethod
from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import get_settings
from app.providers.base import ProviderAuthError, ProviderError, ProviderRateLimitError
from app.providers.sandbox_paypal import SandboxPayPalProvider


class ServiceProvider(ABC):
    """Service-agnostic REST provider interface for OAuth 2.0, Bearer, and API-Key services."""

    service_name: str
    auth_type: str
    allowed_domains: tuple[str, ...]

    @abstractmethod
    def get_base_url(self) -> str:
        """Return the configured base URL for this service."""

    @abstractmethod
    async def get_access_token(self) -> str | None:
        """Return an OAuth/bearer token if applicable."""

    @abstractmethod
    async def build_auth_headers(self) -> dict[str, str]:
        """Build authentication headers from environment/secrets configuration."""

    def validate_domain(self, url: str) -> None:
        """Enforce domain allowlisting so arbitrary host calls are impossible."""
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if not host or not any(host == d or host.endswith(f".{d}") for d in self.allowed_domains):
            raise ProviderError(
                f"Domain '{host}' is not in allowlist for service '{self.service_name}'",
                code="DOMAIN_NOT_ALLOWED",
                status_code=403,
            )

    @abstractmethod
    async def execute_request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout_seconds: int = 20,
    ) -> dict[str, Any]:
        """Execute an authenticated HTTP request against the configured service."""

    def normalize_response(self, raw: dict[str, Any], status_code: int = 200) -> dict[str, Any]:
        """Normalize provider response into a standard envelope."""
        return {
            "service": self.service_name,
            "status_code": status_code,
            "data": raw,
        }


class PayPalServiceProvider(ServiceProvider):
    """PayPal Sandbox implementation of the universal ServiceProvider interface."""

    service_name = "paypal"
    auth_type = "oauth2"
    allowed_domains = ("sandbox.paypal.com",)

    def __init__(self) -> None:
        self._sandbox = SandboxPayPalProvider()

    def get_base_url(self) -> str:
        return self._sandbox.base_url

    async def get_access_token(self) -> str | None:
        return await self._sandbox._get_access_token()

    async def build_auth_headers(self) -> dict[str, str]:
        token = await self.get_access_token()
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def execute_request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout_seconds: int = 20,
    ) -> dict[str, Any]:
        self.validate_domain(f"{self.get_base_url()}{path}")
        res = await self._sandbox.execute_raw(
            method=method,
            path=path,
            params=params,
            json_body=json_body,
            extra_headers=headers,
        )
        return self.normalize_response(res.get("raw", {}), status_code=200)


class ConfigurableRestServiceProvider(ServiceProvider):
    """Config-driven REST provider for additional services (Stripe, Shopify, Slack, etc.)."""

    def __init__(
        self,
        *,
        service_name: str,
        base_url: str,
        auth_type: str = "bearer",
        allowed_domains: tuple[str, ...],
        token_env_value: str | None = None,
        api_key_header: str = "X-API-Key",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.service_name = service_name
        self._base_url = base_url.rstrip("/")
        self.auth_type = auth_type
        self.allowed_domains = allowed_domains
        self._token = token_env_value
        self._api_key_header = api_key_header
        self._transport = transport

    def get_base_url(self) -> str:
        return self._base_url

    async def get_access_token(self) -> str | None:
        return self._token

    async def build_auth_headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.auth_type in ("bearer", "oauth2"):
            if not self._token:
                raise ProviderAuthError(f"Missing token for service '{self.service_name}'")
            headers["Authorization"] = f"Bearer {self._token}"
        elif self.auth_type == "api_key":
            if not self._token:
                raise ProviderAuthError(f"Missing API key for service '{self.service_name}'")
            headers[self._api_key_header] = self._token
        return headers

    async def execute_request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout_seconds: int = 20,
    ) -> dict[str, Any]:
        full_url = f"{self._base_url}{path}"
        self.validate_domain(full_url)
        req_headers = await self.build_auth_headers()
        if headers:
            req_headers.update(headers)

        async with httpx.AsyncClient(timeout=float(timeout_seconds), transport=self._transport) as client:
            response = await client.request(
                method=method.upper(),
                url=full_url,
                params=params,
                json=json_body,
                headers=req_headers,
            )

        if response.status_code == 401:
            raise ProviderAuthError(f"{self.service_name} authentication failed (HTTP 401)")
        if response.status_code == 403:
            raise ProviderError(
                f"{self.service_name} permission denied (HTTP 403)",
                code="PROVIDER_FORBIDDEN",
                status_code=403,
            )
        if response.status_code == 422:
            raise ProviderError(
                f"{self.service_name} validation error (HTTP 422)",
                code="PROVIDER_UNPROCESSABLE",
                status_code=422,
            )
        if response.status_code == 429:
            retry_after = int(response.headers.get("Retry-After", "2"))
            raise ProviderRateLimitError(
                f"{self.service_name} rate limit exceeded", retry_after=retry_after
            )
        if response.status_code >= 500:
            raise ProviderError(
                f"{self.service_name} server error (HTTP {response.status_code})",
                code="PROVIDER_SERVER_ERROR",
                status_code=response.status_code,
                retryable=True,
            )
        if response.status_code >= 400:
            raise ProviderError(
                f"{self.service_name} client error (HTTP {response.status_code})",
                code="PROVIDER_CLIENT_ERROR",
                status_code=response.status_code,
            )

        data = response.json() if response.content else {}
        return self.normalize_response(data, status_code=response.status_code)


class ServiceProviderRegistry:
    """Central registry of configured external REST service providers."""

    def __init__(self) -> None:
        self._providers: dict[str, ServiceProvider] = {}

    def register(self, provider: ServiceProvider) -> None:
        self._providers[provider.service_name] = provider

    def get(self, service_name: str) -> ServiceProvider:
        if service_name not in self._providers:
            raise ProviderError(
                f"No provider configured for service '{service_name}'",
                code="SERVICE_NOT_CONFIGURED",
                status_code=404,
            )
        return self._providers[service_name]

    def list_services(self) -> list[dict[str, Any]]:
        return [
            {
                "service_name": p.service_name,
                "auth_type": p.auth_type,
                "base_url": p.get_base_url(),
                "allowed_domains": list(p.allowed_domains),
            }
            for p in self._providers.values()
        ]


_default_registry: ServiceProviderRegistry | None = None


def get_service_provider_registry() -> ServiceProviderRegistry:
    """Return singleton ServiceProviderRegistry pre-populated with PayPal Sandbox."""
    global _default_registry
    if _default_registry is None:
        _default_registry = ServiceProviderRegistry()
        settings = get_settings()
        if "sandbox" in settings.PAYPAL_BASE_URL:
            _default_registry.register(PayPalServiceProvider())
    return _default_registry


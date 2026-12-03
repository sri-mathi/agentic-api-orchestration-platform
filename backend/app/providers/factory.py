"""Provider factory selecting Mock or Sandbox PayPal provider."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.providers.base import PaymentProvider, ProviderDisabledError
from app.providers.mock_paypal import MockPayPalProvider
from app.providers.sandbox_paypal import SandboxPayPalProvider


def get_payment_provider(db: AsyncSession) -> PaymentProvider:
    """Instantiate the configured PaymentProvider (never live-money)."""
    settings = get_settings()
    if settings.PAYPAL_ENV == "MOCK":
        return MockPayPalProvider(db=db)
    if settings.PAYPAL_ENV == "PAYPAL_SANDBOX":
        return SandboxPayPalProvider()
    raise ProviderDisabledError(f"Unsupported or disabled PAYPAL_ENV: {settings.PAYPAL_ENV}")


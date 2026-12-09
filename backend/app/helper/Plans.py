"""The App Store products (plan 3.3).

One plan, three ways to pay: $8.99 a month, $89.99 a year, or $270 once for lifetime.
Every product covers unlimited portfolios. The plan always comes from the productId
inside Apple's signed transaction, never from what the app sends.

The portfolio-slot machinery (Product.slots, EntitlementService's SLOT_LIMIT and the
downgrade "choose which to keep" flow) stays in place for limited tiers later; with
every product unlimited it never limits anyone.

Prices here are only used for billing records and revenue figures; Apple charges
what App Store Connect says, so keep the two in step.
"""
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from app.models.SubscriptionModel import SubscriptionPlan


@dataclass(frozen=True)
class Product:
    product_id: str
    tier: str                    # "unlimited" (the only tier on sale)
    plan: SubscriptionPlan       # billing period
    price: Decimal
    slots: Optional[int]         # portfolios covered; None = unlimited


TIER_NAMES = {"unlimited": "Twin Trades"}
TIER_SLOTS = {"unlimited": None}

_P = "com.twintrades.app"
PRODUCTS: dict[str, Product] = {p.product_id: p for p in (
    Product(f"{_P}.monthly", "unlimited", SubscriptionPlan.monthly, Decimal("8.99"), None),
    Product(f"{_P}.annual", "unlimited", SubscriptionPlan.annual, Decimal("89.99"), None),
    # A one-time (non-consumable) purchase in App Store Connect, not part of the subscription group.
    Product(f"{_P}.lifetime", "unlimited", SubscriptionPlan.lifetime, Decimal("270.00"), None),
)}


def product(product_id: Optional[str]) -> Optional[Product]:
    return PRODUCTS.get(product_id or "")


def catalogue() -> list[dict]:
    """What the app shows on the plans screen: monthly, yearly, lifetime."""
    period = {SubscriptionPlan.monthly: 0, SubscriptionPlan.annual: 1, SubscriptionPlan.lifetime: 2}
    return [
        {"product_id": p.product_id, "tier": p.tier, "tier_name": TIER_NAMES.get(p.tier, p.tier.title()),
         "plan": p.plan.value, "price": p.price, "slots": p.slots}
        for p in sorted(PRODUCTS.values(), key=lambda p: period[p.plan])
    ]

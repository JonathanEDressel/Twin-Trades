"""The App Store products and how many portfolios each one covers (plan 3.3).

Apple subscriptions are products defined in advance in App Store Connect, so pricing
"per portfolio" is done with tiers in one subscription group: each product carries a
number of portfolio slots. The plan always comes from the productId inside Apple's
signed transaction, never from what the app sends.

The three original product IDs keep working as the Unlimited tier.
Prices here are only used for billing records and revenue figures; Apple charges
what App Store Connect says.
"""
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from app.models.SubscriptionModel import SubscriptionPlan


@dataclass(frozen=True)
class Product:
    product_id: str
    tier: str                    # starter | plus | unlimited
    plan: SubscriptionPlan       # billing period
    price: Decimal
    slots: Optional[int]         # portfolios covered; None = unlimited


TIER_NAMES = {"starter": "Starter", "plus": "Plus", "unlimited": "Unlimited"}
TIER_SLOTS = {"starter": 1, "plus": 3, "unlimited": None}

_P = "com.twintrades.app"
PRODUCTS: dict[str, Product] = {p.product_id: p for p in (
    Product(f"{_P}.starter.monthly", "starter", SubscriptionPlan.monthly, Decimal("5.99"), 1),
    Product(f"{_P}.starter.annual", "starter", SubscriptionPlan.annual, Decimal("59.99"), 1),
    Product(f"{_P}.plus.monthly", "plus", SubscriptionPlan.monthly, Decimal("11.99"), 3),
    Product(f"{_P}.plus.annual", "plus", SubscriptionPlan.annual, Decimal("119.99"), 3),
    # The original products: unlimited portfolios.
    Product(f"{_P}.monthly", "unlimited", SubscriptionPlan.monthly, Decimal("15.00"), None),
    Product(f"{_P}.annual", "unlimited", SubscriptionPlan.annual, Decimal("150.00"), None),
    Product(f"{_P}.lifetime", "unlimited", SubscriptionPlan.lifetime, Decimal("450.00"), None),
)}


def product(product_id: Optional[str]) -> Optional[Product]:
    return PRODUCTS.get(product_id or "")


def catalogue() -> list[dict]:
    """What the app shows on the plans screen, cheapest first."""
    order = {"starter": 0, "plus": 1, "unlimited": 2}
    period = {SubscriptionPlan.monthly: 0, SubscriptionPlan.annual: 1, SubscriptionPlan.lifetime: 2}
    return [
        {"product_id": p.product_id, "tier": p.tier, "tier_name": TIER_NAMES[p.tier], "plan": p.plan.value,
         "price": p.price, "slots": p.slots}
        for p in sorted(PRODUCTS.values(), key=lambda p: (order[p.tier], period[p.plan]))
        if p.plan != SubscriptionPlan.lifetime
    ]

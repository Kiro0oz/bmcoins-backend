"""Exact Decimal silver bullion pricing & confidential commission calculator."""
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable

GRAMS_PER_TROY_OZ = Decimal("31.1034768")
TROY_OZ_PER_KG = Decimal("1000") / GRAMS_PER_TROY_OZ
CENT = Decimal("0.01")
HUNDRED = Decimal("100")
ZERO = Decimal("0.00")


@dataclass(frozen=True)
class InternalPriceBreakdown:
    """Admin/accounting DTO — NEVER serialize directly to public APIs."""

    unit_price: Decimal
    melt_value: Decimal
    commission_applied: Decimal
    active_tier: object | None


@dataclass(frozen=True)
class PublicPriceQuote:
    """Storefront-safe DTO — strictly omits melt value, commissions, and markups."""

    unit_price: Decimal
    active_tier_label: str | None


def round_usd(value: Decimal) -> Decimal:
    """Round monetary USD values to 2 decimal places using ROUND_HALF_UP."""
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def weight_to_troy_oz(weight: Decimal, unit: str) -> Decimal:
    """Convert weight into unrounded exact Troy Ounces."""
    w = Decimal(weight)
    if unit == "oz":
        return w
    if unit == "g":
        return w / GRAMS_PER_TROY_OZ
    if unit == "kg":
        return w * TROY_OZ_PER_KG
    raise ValueError(f"Unsupported weight unit: {unit!r}")


def calculate_spot_unit_rates(spot_usd_oz: Decimal) -> dict[str, Decimal]:
    """Derive public per-oz, per-gram, and per-kilogram spot prices from XAG/USD per oz."""
    spot = Decimal(spot_usd_oz)
    return {
        "price_usd_oz": round_usd(spot),
        "price_usd_gram": round_usd(spot / GRAMS_PER_TROY_OZ),
        "price_usd_kg": round_usd(spot * TROY_OZ_PER_KG),
    }


def calculate_melt_value(
    spot_usd_oz: Decimal,
    weight: Decimal,
    unit: str,
    purity: Decimal,
) -> Decimal:
    """Calculate pure silver Melt Value in USD without premature intermediate rounding."""
    weight_oz = weight_to_troy_oz(weight, unit)
    return round_usd(Decimal(spot_usd_oz) * weight_oz * Decimal(purity))


def resolve_active_tier(tiers: Iterable, quantity: int):
    """Find the matching volume tier for quantity, falling back to the highest tier."""
    tier_list = sorted(tiers, key=lambda t: t.min_qty)
    if not tier_list:
        return None
    for tier in tier_list:
        if quantity >= tier.min_qty and (tier.max_qty is None or quantity <= tier.max_qty):
            return tier
    # If quantity is below the smallest min_qty, pick smallest; otherwise pick highest
    if quantity < tier_list[0].min_qty:
        return tier_list[0]
    return tier_list[-1]


def format_tier_label(tier) -> str | None:
    if tier is None:
        return None
    return f"{tier.min_qty}+"


def _get_product_tiers(product) -> list:
    # Works smoothly with prefetched QuerySets (no extra SQL) and lightweight test objects
    if hasattr(product, "_prefetched_objects_cache") and "tiers" in product._prefetched_objects_cache:
        return list(product._prefetched_objects_cache["tiers"])
    if hasattr(product, "tiers"):
        tiers_attr = product.tiers
        if hasattr(tiers_attr, "all"):
            return list(tiers_attr.all())
        return list(tiers_attr)
    return []


def calculate_internal_price(
    product,
    spot_usd_oz: Decimal,
    quantity: int = 1,
    global_markup_percent: Decimal = ZERO,
    tiers: Iterable | None = None,
) -> InternalPriceBreakdown:
    """Compute authoritative unit price plus internal melt/commission breakdown."""
    spot = Decimal(spot_usd_oz)
    markup = Decimal(global_markup_percent or ZERO)
    melt_value = calculate_melt_value(
        spot, product.weight, product.weight_unit, product.purity
    )

    if product.pricing_mode == "manual" and product.manual_price is not None:
        unit_price = round_usd(Decimal(product.manual_price) * (Decimal("1") + markup / HUNDRED))
        return InternalPriceBreakdown(
            unit_price=unit_price,
            melt_value=melt_value,
            commission_applied=round_usd(unit_price - melt_value),
            active_tier=None,
        )

    tier_list = list(tiers) if tiers is not None else _get_product_tiers(product)
    active_tier = resolve_active_tier(tier_list, quantity)

    fixed_comm = (
        Decimal(active_tier.premium_fixed)
        if active_tier is not None
        else Decimal(product.premium_fixed or ZERO)
    )
    pct_comm = (
        Decimal(active_tier.premium_percent)
        if (active_tier is not None and active_tier.premium_percent is not None)
        else Decimal(product.premium_percent or ZERO)
    )

    base_total = melt_value + fixed_comm + (melt_value * (pct_comm / HUNDRED))
    unit_price = round_usd(base_total * (Decimal("1") + markup / HUNDRED))

    return InternalPriceBreakdown(
        unit_price=unit_price,
        melt_value=melt_value,
        commission_applied=round_usd(unit_price - melt_value),
        active_tier=active_tier,
    )


def calculate_public_price(
    product,
    spot_usd_oz: Decimal,
    quantity: int = 1,
    global_markup_percent: Decimal = ZERO,
    tiers: Iterable | None = None,
) -> PublicPriceQuote:
    """Return ONLY customer-facing final Total price & tier label (no commission leakage)."""
    internal = calculate_internal_price(
        product=product,
        spot_usd_oz=spot_usd_oz,
        quantity=quantity,
        global_markup_percent=global_markup_percent,
        tiers=tiers,
    )
    return PublicPriceQuote(
        unit_price=internal.unit_price,
        active_tier_label=format_tier_label(internal.active_tier),
    )


def calculate_public_tier_prices(
    product,
    spot_usd_oz: Decimal,
    global_markup_percent: Decimal = ZERO,
    tiers: Iterable | None = None,
) -> list[dict]:
    """Compute final Total unit prices for each volume tier (strips all commission fields)."""
    if product.pricing_mode == "manual" and product.manual_price is not None:
        return []

    tier_list = sorted(
        list(tiers) if tiers is not None else _get_product_tiers(product),
        key=lambda t: t.min_qty,
    )
    result = []
    for tier in tier_list:
        internal = calculate_internal_price(
            product=product,
            spot_usd_oz=spot_usd_oz,
            quantity=tier.min_qty,
            global_markup_percent=global_markup_percent,
            tiers=tier_list,
        )
        result.append(
            {
                "min_qty": tier.min_qty,
                "max_qty": tier.max_qty,
                "unit_price": internal.unit_price,
            }
        )
    return result

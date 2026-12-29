"""Exhaustive unit tests for exact Decimal silver bullion pricing & confidentiality boundary."""
from dataclasses import fields
from decimal import Decimal
from types import SimpleNamespace

from django.test import SimpleTestCase

from apps.pricing.services.calculator import (
    GRAMS_PER_TROY_OZ,
    PublicPriceQuote,
    TROY_OZ_PER_KG,
    calculate_internal_price,
    calculate_melt_value,
    calculate_public_price,
    calculate_public_tier_prices,
    calculate_spot_unit_rates,
    resolve_active_tier,
    weight_to_troy_oz,
)


def _tier(min_qty, max_qty, fixed, pct=None):
    return SimpleNamespace(
        min_qty=min_qty,
        max_qty=max_qty,
        premium_fixed=Decimal(str(fixed)),
        premium_percent=Decimal(str(pct)) if pct is not None else None,
    )


def _product(**overrides):
    base = dict(
        weight=Decimal("1.0000"),
        weight_unit="oz",
        purity=Decimal("0.9990"),
        pricing_mode="live",
        premium_fixed=Decimal("6.00"),
        premium_percent=Decimal("0.00"),
        manual_price=None,
        tiers=[],
    )
    base.update(overrides)
    return SimpleNamespace(**base)


class PricingCalculatorTests(SimpleTestCase):
    def test_exact_constants_and_weight_conversions(self):
        self.assertEqual(GRAMS_PER_TROY_OZ, Decimal("31.1034768"))
        self.assertEqual(weight_to_troy_oz(Decimal("1"), "oz"), Decimal("1"))
        self.assertEqual(
            weight_to_troy_oz(Decimal("31.1034768"), "g"),
            Decimal("1"),
        )
        self.assertEqual(weight_to_troy_oz(Decimal("1"), "kg"), TROY_OZ_PER_KG)
        with self.assertRaises(ValueError):
            weight_to_troy_oz(Decimal("1"), "lb")

    def test_spot_unit_rates_derived_from_oz(self):
        rates = calculate_spot_unit_rates(Decimal("32.0000"))
        self.assertEqual(rates["price_usd_oz"], Decimal("32.00"))
        self.assertEqual(rates["price_usd_gram"], Decimal("1.03"))
        self.assertEqual(rates["price_usd_kg"], Decimal("1028.82"))

    def test_melt_values_across_units_and_purities(self):
        spot = Decimal("32.0000")
        # 1 oz .999 -> 31.968 -> $31.97
        self.assertEqual(calculate_melt_value(spot, Decimal("1"), "oz", Decimal("0.9990")), Decimal("31.97"))
        # 1 oz .9999 -> 31.9968 -> $32.00
        self.assertEqual(calculate_melt_value(spot, Decimal("1"), "oz", Decimal("0.9999")), Decimal("32.00"))
        # 100 g .925 sterling -> 32 * (100 / 31.1034768) * 0.925 = 95.1662... -> $95.17
        self.assertEqual(calculate_melt_value(spot, Decimal("100"), "g", Decimal("0.9250")), Decimal("95.17"))
        # 100 g .999 -> 32 * (100 / 31.1034768) * 0.999 = 102.7795... -> $102.78
        self.assertEqual(calculate_melt_value(spot, Decimal("100"), "g", Decimal("0.9990")), Decimal("102.78"))
        # 1 kg .999 -> 32 * (1000 / 31.1034768) * 0.999 = 1027.7950... -> $1,027.80
        self.assertEqual(calculate_melt_value(spot, Decimal("1"), "kg", Decimal("0.9990")), Decimal("1027.80"))
        # 7.94 oz .900 junk silver -> 32 * 7.94 * 0.9 = 228.672 -> $228.67
        self.assertEqual(calculate_melt_value(spot, Decimal("7.94"), "oz", Decimal("0.9000")), Decimal("228.67"))

    def test_volume_tier_boundaries(self):
        tiers = [
            _tier(1, 19, "6.00"),
            _tier(20, 99, "5.50"),
            _tier(100, 499, "5.20"),
            _tier(500, None, "4.90"),
        ]
        self.assertEqual(resolve_active_tier(tiers, 1).min_qty, 1)
        self.assertEqual(resolve_active_tier(tiers, 19).min_qty, 1)
        self.assertEqual(resolve_active_tier(tiers, 20).min_qty, 20)
        self.assertEqual(resolve_active_tier(tiers, 99).min_qty, 20)
        self.assertEqual(resolve_active_tier(tiers, 100).min_qty, 100)
        self.assertEqual(resolve_active_tier(tiers, 499).min_qty, 100)
        self.assertEqual(resolve_active_tier(tiers, 500).min_qty, 500)
        self.assertEqual(resolve_active_tier(tiers, 1000).min_qty, 500)

    def test_percent_commission_and_global_markup_stacking(self):
        bar = _product(
            weight=Decimal("100"),
            weight_unit="g",
            purity=Decimal("0.9990"),
            premium_fixed=Decimal("0.00"),
            premium_percent=Decimal("4.50"),
            tiers=[
                _tier(1, 9, "0.00", "4.50"),
                _tier(10, 24, "0.00", "3.80"),
                _tier(25, None, "0.00", "3.20"),
            ],
        )
        # Spot 32 -> melt 102.78; +4.5% = 107.4051; +2% global = 109.553202 -> $109.55
        internal = calculate_internal_price(
            bar, Decimal("32.00"), quantity=1, global_markup_percent=Decimal("2.00")
        )
        self.assertEqual(internal.melt_value, Decimal("102.78"))
        self.assertEqual(internal.unit_price, Decimal("109.55"))
        self.assertEqual(internal.commission_applied, Decimal("6.77"))

    def test_manual_mode_ignores_spot_and_tiers(self):
        rare = _product(
            pricing_mode="manual",
            manual_price=Decimal("250.00"),
            tiers=[_tier(1, 10, "5.00")],
        )
        internal = calculate_internal_price(
            rare, Decimal("32.00"), quantity=5, global_markup_percent=Decimal("4.00")
        )
        self.assertEqual(internal.unit_price, Decimal("260.00"))
        self.assertIsNone(internal.active_tier)
        self.assertEqual(calculate_public_tier_prices(rare, Decimal("32.00")), [])

    def test_public_dto_strictly_omits_private_fields(self):
        public_field_names = {f.name for f in fields(PublicPriceQuote)}
        self.assertEqual(public_field_names, {"unit_price", "active_tier_label"})

        eagle = _product(
            tiers=[_tier(1, 19, "6.00"), _tier(20, 99, "5.50")]
        )
        pub = calculate_public_price(eagle, Decimal("32.00"), quantity=20)
        self.assertEqual(pub.unit_price, Decimal("37.47"))
        self.assertEqual(pub.active_tier_label, "20+")

        tier_prices = calculate_public_tier_prices(eagle, Decimal("32.00"))
        self.assertEqual(
            tier_prices,
            [
                {"min_qty": 1, "max_qty": 19, "unit_price": Decimal("37.97")},
                {"min_qty": 20, "max_qty": 99, "unit_price": Decimal("37.47")},
            ],
        )
        for row in tier_prices:
            self.assertEqual(set(row.keys()), {"min_qty", "max_qty", "unit_price"})

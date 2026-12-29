"""Idempotent seed command mirroring BM_coins/src/data/mockData.ts."""
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.catalog.models import (
    Category,
    PriceTier,
    Product,
    ProductHighlight,
    ProductStatusChoices,
)
from apps.core.models import CustomerReview, StoreSettings
from apps.pricing.models import PricingConfig, SpotPrice, SpotProviderChoices

PARENT_CATEGORIES = [
    {
        "slug": "silver-coins",
        "name": "Silver Coins",
        "description": "Sovereign minted .999 & .9999 fine silver legal tender coins.",
        "sort_order": 1,
        "default_premium_fixed": Decimal("5.50"),
        "default_premium_percent": Decimal("0.00"),
        "badge": "Sovereign Mint",
        "accent_label": "Most Popular",
        "visual_type": "eagle-coin",
    },
    {
        "slug": "silver-bars",
        "name": "Silver Bars",
        "description": "Low-premium cast and minted bullion bars from 1 oz to 100 oz.",
        "sort_order": 2,
        "default_premium_fixed": Decimal("2.25"),
        "default_premium_percent": Decimal("0.00"),
        "badge": "Lowest Premium",
        "accent_label": "High Value",
        "visual_type": "bar-10oz",
    },
    {
        "slug": "silver-rounds",
        "name": "Silver Rounds",
        "description": "Private-minted .999 fine silver rounds with classic designs.",
        "sort_order": 3,
        "default_premium_fixed": Decimal("2.75"),
        "default_premium_percent": Decimal("0.00"),
        "badge": "Stacker Choice",
        "accent_label": "",
        "visual_type": "buffalo-round",
    },
    {
        "slug": "junk-silver",
        "name": "Junk Silver",
        "description": "Pre-1965 US 90% constitutional silver coins by face value.",
        "sort_order": 4,
        "default_premium_fixed": Decimal("3.50"),
        "default_premium_percent": Decimal("0.00"),
        "badge": "90% US Silver",
        "accent_label": "",
        "visual_type": "junk-silver",
    },
]

CHILD_CATEGORIES = [
    {
        "parent_slug": "silver-coins",
        "slug": "american-silver-eagles",
        "name": "American Eagles",
        "description": "Official US Mint 1 oz .999 Silver Eagle bullion coins.",
        "sort_order": 1,
        "default_premium_fixed": Decimal("6.00"),
        "default_premium_percent": Decimal("0.00"),
        "visual_type": "eagle-coin",
    },
    {
        "parent_slug": "silver-coins",
        "slug": "canadian-silver-maples",
        "name": "Canadian Maples",
        "description": "Royal Canadian Mint .9999 pure silver with Bullion DNA.",
        "sort_order": 2,
        "default_premium_fixed": Decimal("4.50"),
        "default_premium_percent": Decimal("0.00"),
        "visual_type": "maple-coin",
    },
    {
        "parent_slug": "silver-coins",
        "slug": "silver-britannias",
        "name": "Britannias",
        "description": "The Royal Mint .999 silver featuring micro-security optics.",
        "sort_order": 3,
        "default_premium_fixed": Decimal("4.25"),
        "default_premium_percent": Decimal("0.00"),
        "visual_type": "britannia-coin",
    },
    {
        "parent_slug": "silver-bars",
        "slug": "1-oz-silver-bars",
        "name": "1 oz Silver Bars",
        "description": "Fractional stackable .999 fine silver ingots.",
        "sort_order": 1,
        "default_premium_fixed": Decimal("3.25"),
        "default_premium_percent": Decimal("0.00"),
        "visual_type": "bar-1oz",
    },
    {
        "parent_slug": "silver-bars",
        "slug": "10-oz-silver-bars",
        "name": "10 oz Silver Bars",
        "description": "The stacker standard — low spread, easy liquidity.",
        "sort_order": 2,
        "default_premium_fixed": Decimal("12.00"),
        "default_premium_percent": Decimal("0.00"),
        "visual_type": "bar-10oz",
    },
    {
        "parent_slug": "silver-bars",
        "slug": "100-oz-silver-bars",
        "name": "100 oz Silver Bars",
        "description": "Institutional COMEX-grade vault bars.",
        "sort_order": 3,
        "default_premium_fixed": Decimal("95.00"),
        "default_premium_percent": Decimal("0.00"),
        "visual_type": "bar-100oz",
    },
    {
        "parent_slug": "silver-bars",
        "slug": "kilo-silver-bars",
        "name": "Kilo Bars",
        "description": "32.1507 Troy Oz poured & minted kilo bullion bars.",
        "sort_order": 4,
        "default_premium_fixed": Decimal("40.00"),
        "default_premium_percent": Decimal("0.00"),
        "visual_type": "bar-1kg",
    },
]

SEED_PRODUCTS = [
    {
        "sku": "BM-ASE-1OZ-2026",
        "slug": "2026-1-oz-american-silver-eagle",
        "name": "1 oz American Silver Eagle",
        "short_name": "1 oz American Silver Eagle",
        "description": (
            "Struck at the United States Mint in .999 fine silver, the American Silver Eagle "
            "remains North America's most liquid sovereign bullion coin."
        ),
        "category_slug": "american-silver-eagles",
        "brand": "U.S. Mint",
        "year": "2026",
        "weight": Decimal("1.0000"),
        "weight_unit": "oz",
        "purity": Decimal("0.9990"),
        "diameter_or_dimensions": "40.6 mm × 2.98 mm",
        "premium_fixed": Decimal("6.00"),
        "premium_percent": Decimal("0.00"),
        "stock": 1450,
        "status": ProductStatusChoices.IN_STOCK,
        "is_featured": True,
        "is_best_seller": True,
        "sort_order": 1,
        "visual_type": "eagle-coin",
        "tiers": [
            (1, 19, Decimal("6.00"), None),
            (20, 99, Decimal("5.50"), None),
            (100, 499, Decimal("5.20"), None),
            (500, None, Decimal("4.90"), None),
        ],
        "highlights": [
            "1 Troy Oz .999 Fine Silver",
            "US Legal Tender ($1 Face)",
            "IRA Eligible",
        ],
    },
    {
        "sku": "BM-MAPLE-1OZ-2026",
        "slug": "2026-1-oz-canadian-silver-maple",
        "name": "1 oz Canadian Silver Maple",
        "short_name": "1 oz Canadian Silver Maple",
        "description": (
            "Minted in .9999 ultra-pure silver by the Royal Canadian Mint with radial lines "
            "and MINTSHIELD™ surface protection."
        ),
        "category_slug": "canadian-silver-maples",
        "brand": "Royal Canadian Mint",
        "year": "2026",
        "weight": Decimal("1.0000"),
        "weight_unit": "oz",
        "purity": Decimal("0.9999"),
        "diameter_or_dimensions": "38.0 mm × 3.29 mm",
        "premium_fixed": Decimal("4.60"),
        "premium_percent": Decimal("0.00"),
        "stock": 980,
        "status": ProductStatusChoices.IN_STOCK,
        "is_featured": True,
        "is_best_seller": True,
        "sort_order": 2,
        "visual_type": "maple-coin",
        "tiers": [
            (1, 24, Decimal("4.60"), None),
            (25, 99, Decimal("4.10"), None),
            (100, 499, Decimal("3.75"), None),
            (500, None, Decimal("3.45"), None),
        ],
        "highlights": [
            ".9999 Ultra-Pure Silver",
            "MINTSHIELD™ Anti-Milk-Spot",
            "Laser Micro-Engraved",
        ],
    },
    {
        "sku": "BM-BAR-10OZ",
        "slug": "10-oz-bmcoins-silver-bar",
        "name": "10 oz Silver Bullion Bar",
        "short_name": "10 oz Silver Bullion Bar",
        "description": (
            "Precision-minted 10 Troy Ounce .999 fine silver bar featuring serialized assay "
            "engraving and chamfered stacking edges."
        ),
        "category_slug": "10-oz-silver-bars",
        "brand": "BMcoins Mint",
        "year": "New",
        "weight": Decimal("10.0000"),
        "weight_unit": "oz",
        "purity": Decimal("0.9990"),
        "diameter_or_dimensions": "90 mm × 52 mm × 7 mm",
        "premium_fixed": Decimal("14.00"),
        "premium_percent": Decimal("0.00"),
        "stock": 320,
        "status": ProductStatusChoices.IN_STOCK,
        "is_featured": True,
        "is_best_seller": True,
        "sort_order": 3,
        "visual_type": "bar-10oz",
        "tiers": [
            (1, 4, Decimal("14.00"), None),
            (5, 19, Decimal("12.00"), None),
            (20, 49, Decimal("10.50"), None),
            (50, None, Decimal("9.00"), None),
        ],
        "highlights": [
            "10 Troy Oz .999 Fine Silver",
            "Low $0.90/oz Bulk Spread",
            "Individually Serialized",
        ],
    },
    {
        "sku": "BM-BRIT-1OZ-2026",
        "slug": "2026-1-oz-silver-britannia",
        "name": "1 oz Silver Britannia",
        "short_name": "1 oz Silver Britannia",
        "description": (
            "Struck by The Royal Mint with four visual security features including latent image, "
            "surface animation, micro-text, and tincture lines."
        ),
        "category_slug": "silver-britannias",
        "brand": "The Royal Mint",
        "year": "2026",
        "weight": Decimal("1.0000"),
        "weight_unit": "oz",
        "purity": Decimal("0.9990"),
        "diameter_or_dimensions": "38.61 mm × 3.0 mm",
        "premium_fixed": Decimal("4.35"),
        "premium_percent": Decimal("0.00"),
        "stock": 640,
        "status": ProductStatusChoices.IN_STOCK,
        "is_featured": True,
        "is_best_seller": False,
        "sort_order": 4,
        "visual_type": "britannia-coin",
        "tiers": [
            (1, 24, Decimal("4.35"), None),
            (25, 99, Decimal("3.90"), None),
            (100, 499, Decimal("3.55"), None),
            (500, None, Decimal("3.20"), None),
        ],
        "highlights": [
            "Advanced Latent Security",
            ".999 Fine Silver",
            "Legal Tender £2",
        ],
    },
    {
        "sku": "BM-BUF-1OZ",
        "slug": "1-oz-buffalo-silver-round",
        "name": "1 oz Buffalo Silver Round",
        "short_name": "1 oz Buffalo Silver Round",
        "description": (
            "Classic American Buffalo design on a mirror-finish .999 fine silver round. "
            "Built for stackers maximizing total ounces per dollar."
        ),
        "category_slug": "silver-rounds",
        "brand": "Sunshine Minting",
        "year": "New",
        "weight": Decimal("1.0000"),
        "weight_unit": "oz",
        "purity": Decimal("0.9990"),
        "diameter_or_dimensions": "39.0 mm × 3.1 mm",
        "premium_fixed": Decimal("2.85"),
        "premium_percent": Decimal("0.00"),
        "stock": 2200,
        "status": ProductStatusChoices.IN_STOCK,
        "is_featured": True,
        "is_best_seller": True,
        "sort_order": 5,
        "visual_type": "buffalo-round",
        "tiers": [
            (1, 19, Decimal("2.85"), None),
            (20, 99, Decimal("2.45"), None),
            (100, 499, Decimal("2.15"), None),
            (500, None, Decimal("1.85"), None),
        ],
        "highlights": [
            "Lowest 1 oz Coin/Round Spread",
            "Mint-Fresh Tube of 20",
            ".999 Fine Silver",
        ],
    },
    {
        "sku": "BM-BAR-100G",
        "slug": "100-g-minted-silver-bar",
        "name": "100 g Minted Silver Bar",
        "short_name": "100 g Minted Silver Bar",
        "description": (
            "100 grams (3.215 Troy Oz) of .999 fine silver sealed in tamper-evident "
            "assay packaging with matching certificate number."
        ),
        "category_slug": "1-oz-silver-bars",
        "brand": "Valcambi Suisse",
        "year": "New",
        "weight": Decimal("100.0000"),
        "weight_unit": "g",
        "purity": Decimal("0.9990"),
        "diameter_or_dimensions": "55 mm × 31 mm × 5.8 mm",
        "premium_fixed": Decimal("0.00"),
        "premium_percent": Decimal("4.50"),
        "stock": 185,
        "status": ProductStatusChoices.IN_STOCK,
        "is_featured": True,
        "is_best_seller": False,
        "sort_order": 6,
        "visual_type": "bar-100g",
        "tiers": [
            (1, 9, Decimal("0.00"), Decimal("4.50")),
            (10, 24, Decimal("0.00"), Decimal("3.80")),
            (25, None, Decimal("0.00"), Decimal("3.20")),
        ],
        "highlights": [
            "3.215 Troy Oz Content",
            "Assay Card Included",
            "LBMA Good Delivery Refiner",
        ],
    },
    {
        "sku": "BM-BAR-1KG",
        "slug": "1-kg-cast-silver-bar",
        "name": "1 kg Cast Silver Bar",
        "short_name": "1 kg Cast Silver Bar",
        "description": (
            "A dense 32.1507 Troy Ounce poured silver kilo bar with raw cooling ripples "
            "and stamped purity hallmarks."
        ),
        "category_slug": "kilo-silver-bars",
        "brand": "Germania Mint",
        "year": "New",
        "weight": Decimal("1.0000"),
        "weight_unit": "kg",
        "purity": Decimal("0.9990"),
        "diameter_or_dimensions": "112 mm × 52 mm × 17.5 mm",
        "premium_fixed": Decimal("42.00"),
        "premium_percent": Decimal("0.00"),
        "stock": 74,
        "status": ProductStatusChoices.IN_STOCK,
        "is_featured": True,
        "is_best_seller": True,
        "sort_order": 7,
        "visual_type": "bar-1kg",
        "tiers": [
            (1, 4, Decimal("42.00"), None),
            (5, 14, Decimal("36.00"), None),
            (15, None, Decimal("30.00"), None),
        ],
        "highlights": [
            "32.1507 Troy Oz Fine Silver",
            "Hand-Poured Matte Finish",
            "Hologram Seal",
        ],
    },
    {
        "sku": "BM-JUNK-90-10FV",
        "slug": "10-face-value-90-silver-half-dollars",
        "name": "$10 Silver Half Dollars (90%)",
        "short_name": "$10 Silver Half Dollars",
        "description": (
            "Authentic pre-1965 US 90% silver Kennedy, Franklin, and Walking Liberty "
            "half dollars containing ~7.15 Troy Ounces of pure silver."
        ),
        "category_slug": "junk-silver",
        "brand": "U.S. Mint (Pre-1965)",
        "year": "1940–1964",
        "weight": Decimal("7.9400"),
        "weight_unit": "oz",
        "purity": Decimal("0.9000"),
        "diameter_or_dimensions": "20 Coins ($10 Face)",
        "premium_fixed": Decimal("22.00"),
        "premium_percent": Decimal("0.00"),
        "stock": 56,
        "status": ProductStatusChoices.IN_STOCK,
        "is_featured": True,
        "is_best_seller": False,
        "sort_order": 8,
        "visual_type": "junk-silver",
        "tiers": [
            (1, 4, Decimal("22.00"), None),
            (5, 19, Decimal("18.00"), None),
            (20, None, Decimal("14.50"), None),
        ],
        "highlights": [
            "~7.15 Oz Actual Silver Weight",
            "Fractional Barter Recognition",
            "Authentic US History",
        ],
    },
]

SEED_REVIEWS = [
    {
        "author": "Marcus V.",
        "location": "Austin, TX",
        "verified_product": "20 x 1 oz American Silver Eagles",
        "rating": 5,
        "title": "Fastest spot lock & transparent spread",
        "comment": (
            "Locked my Eagle tube right on a dip. Sales confirmed my wire within 8 minutes "
            "via WhatsApp and shipped insured the next morning."
        ),
        "display_date": "2 days ago",
        "sort_order": 1,
    },
    {
        "author": "Elena R.",
        "location": "Scottsdale, AZ",
        "verified_product": "2 x 1 kg Cast Silver Bars",
        "rating": 5,
        "title": "Modern UI that makes SD Bullion look dated",
        "comment": (
            "Seeing the exact melt value and volume tier updates live while adjusting bar "
            "quantities is how bullion buying should work in 2026."
        ),
        "display_date": "5 days ago",
        "sort_order": 2,
    },
    {
        "author": "Daniel K.",
        "location": "Charlotte, NC",
        "verified_product": "5 x 10 oz BMcoins Silver Bars",
        "rating": 5,
        "title": "Zero surprise fees, crisp packaging",
        "comment": (
            "Submitted the order request on mobile in under 90 seconds. The sales desk "
            "walked me through ACH options clearly and cleanly."
        ),
        "display_date": "1 week ago",
        "sort_order": 3,
    },
]


class Command(BaseCommand):
    help = "Idempotently seeds BMcoins config, initial spot, categories, products, tiers, and reviews."

    @transaction.atomic
    def handle(self, *args, **options):
        # 1. Singletons
        StoreSettings.objects.update_or_create(
            pk=1,
            defaults={
                "brand_name": "BMcoins",
                "whatsapp_number": "15551234567",
                "support_phone": "+1 (555) 123-4567",
                "support_email": "desk@bmcoins.com",
                "checkout_disclaimer": (
                    "Final price, insured shipping options, and applicable sales tax "
                    "will be confirmed by our US sales desk."
                ),
            },
        )
        PricingConfig.objects.update_or_create(
            pk=1,
            defaults={
                "primary_provider": SpotProviderChoices.GOLDPRICE_ORG,
                "fallback_provider": SpotProviderChoices.GOLD_API,
                "tertiary_provider": SpotProviderChoices.YAHOO_FINANCE,
                "enable_cross_check": True,
                "spot_offset_usd": Decimal("0.0000"),
                "refresh_interval_seconds": 60,
                "global_markup_percent": Decimal("0.00"),
                "price_lock_minutes": 10,
            },
        )

        # 2. Initial XAG Spot (only created if missing so live quotes are never overwritten)
        SpotPrice.objects.get_or_create(
            metal="XAG",
            defaults={
                "raw_price_usd_oz": Decimal("32.1400"),
                "price_usd_oz": Decimal("32.1400"),
                "previous_close": Decimal("31.7200"),
                "open_24h": Decimal("31.7200"),
                "high_24h": Decimal("32.3800"),
                "low_24h": Decimal("31.5900"),
                "change_usd": Decimal("0.4200"),
                "change_percent": Decimal("1.3241"),
                "provider": "seed",
                "cross_checked": False,
            },
        )

        # 3. Categories (4 parents + 7 children)
        cat_map: dict[str, Category] = {}
        for item in PARENT_CATEGORIES:
            cat, _ = Category.objects.update_or_create(
                slug=item["slug"],
                defaults={**item, "parent": None, "is_active": True},
            )
            cat_map[cat.slug] = cat

        for item in CHILD_CATEGORIES:
            parent_slug = item["parent_slug"]
            defaults = {k: v for k, v in item.items() if k != "parent_slug"}
            defaults["parent"] = cat_map[parent_slug]
            defaults["is_active"] = True
            cat, _ = Category.objects.update_or_create(
                slug=item["slug"],
                defaults=defaults,
            )
            cat_map[cat.slug] = cat

        # 4. Products, Volume Tiers & Highlights
        for item in SEED_PRODUCTS:
            tiers = item["tiers"]
            highlights = item["highlights"]
            cat = cat_map[item["category_slug"]]
            defaults = {
                k: v
                for k, v in item.items()
                if k not in {"tiers", "highlights", "category_slug", "slug"}
            }
            defaults["category"] = cat
            defaults["is_active"] = True
            product, _ = Product.objects.update_or_create(
                slug=item["slug"],
                defaults=defaults,
            )

            # Sync tiers deterministically
            valid_min_qtys = []
            for min_qty, max_qty, p_fixed, p_pct in tiers:
                valid_min_qtys.append(min_qty)
                PriceTier.objects.update_or_create(
                    product=product,
                    min_qty=min_qty,
                    defaults={
                        "max_qty": max_qty,
                        "premium_fixed": p_fixed,
                        "premium_percent": p_pct,
                    },
                )
            product.tiers.exclude(min_qty__in=valid_min_qtys).delete()

            # Sync highlights deterministically
            product.highlights.all().delete()
            ProductHighlight.objects.bulk_create(
                [
                    ProductHighlight(product=product, text=text, sort_order=idx)
                    for idx, text in enumerate(highlights, start=1)
                ]
            )

        # 5. Customer Reviews
        for rev in SEED_REVIEWS:
            CustomerReview.objects.update_or_create(
                author=rev["author"],
                title=rev["title"],
                defaults={**rev, "is_published": True},
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Seed complete: {Category.objects.count()} categories, "
                f"{Product.objects.count()} products, "
                f"{CustomerReview.objects.count()} reviews."
            )
        )

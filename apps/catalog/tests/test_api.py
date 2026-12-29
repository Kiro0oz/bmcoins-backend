"""Integration tests for public catalog categories & products APIs + commission privacy."""
import tempfile
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.catalog.models import (
    Category,
    PriceTier,
    Product,
    ProductHighlight,
    ProductImage,
    ProductStatusChoices,
    WeightUnitChoices,
)
from apps.pricing.models import PricingConfig, SpotPrice

FORBIDDEN_PRIVATE_KEYS = {
    "defaultPremiumFixed",
    "defaultPremiumPercent",
    "premiumFixed",
    "premiumPercent",
    "manualPrice",
    "meltValue",
    "lowestPremiumOverSpot",
    "globalMarkupPercent",
    "commissionApplied",
}


def _collect_keys(obj) -> set[str]:
    found = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            found.add(k)
            found.update(_collect_keys(v))
    elif isinstance(obj, list):
        for item in obj:
            found.update(_collect_keys(item))
    return found


def _tiny_gif(name="coin.gif"):
    return SimpleUploadedFile(
        name,
        b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;",
        content_type="image/gif",
    )


class PublicCatalogApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        cfg = PricingConfig.get_solo()
        cfg.global_markup_percent = Decimal("0.00")
        cfg.save()

        SpotPrice.objects.create(
            metal="XAG",
            raw_price_usd_oz=Decimal("32.0000"),
            price_usd_oz=Decimal("32.0000"),
            provider="test",
        )

        self.coins = Category.objects.create(
            name="Silver Coins",
            slug="silver-coins",
            sort_order=1,
            default_premium_fixed=Decimal("5.50"),
        )
        self.eagles = Category.objects.create(
            name="American Eagles",
            slug="american-silver-eagles",
            parent=self.coins,
            sort_order=1,
            default_premium_fixed=Decimal("6.00"),
        )
        self.bars = Category.objects.create(
            name="Silver Bars",
            slug="silver-bars",
            sort_order=2,
            default_premium_fixed=Decimal("2.25"),
        )
        self.hidden_cat = Category.objects.create(
            name="Hidden Cat", slug="hidden-cat", is_active=False
        )

        self.eagle = Product.objects.create(
            category=self.eagles,
            sku="BM-ASE",
            name="1 oz American Silver Eagle",
            slug="american-silver-eagle",
            brand="U.S. Mint",
            weight=Decimal("1.0000"),
            weight_unit=WeightUnitChoices.OZ,
            purity=Decimal("0.9990"),
            premium_fixed=Decimal("6.00"),
            status=ProductStatusChoices.IN_STOCK,
            is_featured=True,
            is_best_seller=True,
        )
        PriceTier.objects.create(
            product=self.eagle, min_qty=1, max_qty=19, premium_fixed=Decimal("6.00")
        )
        PriceTier.objects.create(
            product=self.eagle, min_qty=20, max_qty=None, premium_fixed=Decimal("5.50")
        )
        ProductHighlight.objects.create(product=self.eagle, text="US Legal Tender", sort_order=1)

        self.bar_10oz = Product.objects.create(
            category=self.bars,
            sku="BM-BAR-10",
            name="10 oz Silver Bar",
            slug="10-oz-silver-bar",
            brand="BMcoins Mint",
            weight=Decimal("10.0000"),
            weight_unit=WeightUnitChoices.OZ,
            purity=Decimal("0.9990"),
            premium_fixed=Decimal("14.00"),
            status=ProductStatusChoices.PRE_ORDER,
            is_featured=True,
        )
        self.coming_soon = Product.objects.create(
            category=self.coins,
            sku="BM-SOON",
            name="Coming Soon Proof",
            slug="coming-soon-proof",
            brand="Royal Mint",
            weight=Decimal("100.0000"),
            weight_unit=WeightUnitChoices.GRAM,
            purity=Decimal("0.9999"),
            premium_fixed=Decimal("5.00"),
            status=ProductStatusChoices.COMING_SOON,
        )
        self.inactive_prod = Product.objects.create(
            category=self.coins,
            name="Hidden Coin",
            slug="hidden-coin",
            weight=Decimal("1.0000"),
            is_active=False,
        )
        self.hidden_cat_prod = Product.objects.create(
            category=self.hidden_cat,
            name="Hidden Cat Coin",
            slug="hidden-cat-coin",
            weight=Decimal("1.0000"),
        )

    def test_categories_tree_counts_and_privacy(self):
        resp = self.client.get("/api/v1/categories/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Cache-Control"], "public, max-age=120, s-maxage=120")
        data = resp.json()

        self.assertEqual(len(data), 2)
        coins = data[0]
        self.assertEqual(coins["slug"], "silver-coins")
        # 1 direct (coming_soon) + 1 child (eagle); inactive excluded
        self.assertEqual(coins["productCount"], 2)
        self.assertEqual(len(coins["children"]), 1)
        self.assertEqual(coins["children"][0]["productCount"], 1)
        self.assertFalse(FORBIDDEN_PRIVATE_KEYS & _collect_keys(data))

    def test_products_filter_search_batch_ids_and_sort(self):
        # Parent category filter returns child product + direct product
        r_cat = self.client.get("/api/v1/products/?category=silver-coins")
        self.assertEqual(r_cat.status_code, 200)
        self.assertEqual(r_cat["Cache-Control"], "public, max-age=30, s-maxage=30")
        slugs = {p["slug"] for p in r_cat.json()}
        self.assertEqual(slugs, {"american-silver-eagle", "coming-soon-proof"})

        # Batch ids gracefully drops inactive and malformed IDs
        r_ids = self.client.get(
            f"/api/v1/products/?ids={self.eagle.id},{self.inactive_prod.id},not-a-uuid"
        )
        self.assertEqual(r_ids.status_code, 200)
        self.assertEqual([p["slug"] for p in r_ids.json()], ["american-silver-eagle"])

        # Search & status filter
        r_search = self.client.get("/api/v1/products/?search=Royal&status=coming_soon")
        self.assertEqual([p["slug"] for p in r_search.json()], ["coming-soon-proof"])
        self.assertFalse(r_search.json()[0]["isOrderable"])

        # Pre-order is orderable
        r_pre = self.client.get("/api/v1/products/?status=pre_order")
        self.assertEqual(len(r_pre.json()), 1)
        self.assertTrue(r_pre.json()[0]["isOrderable"])

        # Price ascending & descending sort
        r_asc = self.client.get("/api/v1/products/?sort=price_asc")
        asc_prices = [p["unitPrice"] for p in r_asc.json()]
        self.assertEqual(asc_prices, sorted(asc_prices))

        r_desc = self.client.get("/api/v1/products/?sort=price_desc")
        desc_prices = [p["unitPrice"] for p in r_desc.json()]
        self.assertEqual(desc_prices, sorted(desc_prices, reverse=True))

        # Weight filter in oz (100g ~= 3.215 oz, so minWeightOz=5 returns only 10 oz bar)
        r_wt = self.client.get("/api/v1/products/?minWeightOz=5")
        self.assertEqual([p["slug"] for p in r_wt.json()], ["10-oz-silver-bar"])

        # Zero commission leakage
        self.assertFalse(FORBIDDEN_PRIVATE_KEYS & _collect_keys(r_asc.json()))

    @override_settings(MEDIA_ROOT=tempfile.gettempdir())
    def test_product_detail_images_related_and_privacy(self):
        ProductImage.objects.create(
            product=self.eagle, image=_tiny_gif("eagle_obv.gif"), is_primary=True, view_type="obverse"
        )
        resp = self.client.get("/api/v1/products/american-silver-eagle/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Cache-Control"], "public, max-age=30, s-maxage=30")
        data = resp.json()

        self.assertEqual(data["unitPrice"], 37.97)  # 31.97 melt + 6.00
        self.assertEqual(data["categorySlug"], "silver-coins")
        self.assertEqual(data["highlights"], ["US Legal Tender"])
        self.assertEqual(len(data["tiers"]), 2)
        self.assertEqual(data["tiers"][1]["unitPrice"], 37.47)
        self.assertTrue(data["imageUrl"].startswith("http://testserver/media/"))
        self.assertEqual(len(data["images"]), 1)
        self.assertEqual(len(data["relatedProducts"]), 2)
        self.assertFalse(FORBIDDEN_PRIVATE_KEYS & _collect_keys(data))

        # Missing or inactive product -> 404 envelope
        r_404 = self.client.get("/api/v1/products/hidden-coin/")
        self.assertEqual(r_404.status_code, 404)
        self.assertEqual(r_404.json()["error"]["code"], "NOT_FOUND")

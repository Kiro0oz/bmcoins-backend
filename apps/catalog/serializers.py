"""Public serializers for categories and products (STRICTLY zero commission leakage)."""
from rest_framework import serializers


def _build_media_url(request, field_file) -> str | None:
    if not field_file:
        return None
    url = field_file.url
    return request.build_absolute_uri(url) if request is not None else url


class PublicCategorySerializer(serializers.Serializer):
    """Storefront-safe hierarchical category serializer."""

    id = serializers.CharField()
    name = serializers.CharField()
    slug = serializers.CharField()
    description = serializers.CharField()
    parent_id = serializers.CharField(allow_null=True)
    is_active = serializers.BooleanField()
    sort_order = serializers.IntegerField()
    badge = serializers.CharField()
    accent_label = serializers.CharField()
    visual_type = serializers.CharField()
    image_url = serializers.CharField(allow_null=True)
    product_count = serializers.IntegerField()
    children = serializers.ListField(child=serializers.DictField())


class PublicProductImageSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    url = serializers.CharField()
    alt_text = serializers.CharField()
    view_type = serializers.CharField()
    is_primary = serializers.BooleanField()


class PublicProductTierSerializer(serializers.Serializer):
    min_qty = serializers.IntegerField()
    max_qty = serializers.IntegerField(allow_null=True)
    unit_price = serializers.FloatField()


class PublicProductSerializer(serializers.Serializer):
    """Storefront-safe silver product serializer exposing final Total unitPrice ONLY."""

    id = serializers.CharField()
    sku = serializers.CharField(allow_null=True)
    name = serializers.CharField()
    short_name = serializers.CharField()
    slug = serializers.CharField()
    description = serializers.CharField()
    category_id = serializers.CharField()
    category_slug = serializers.CharField()
    brand = serializers.CharField()
    year = serializers.CharField()
    weight = serializers.FloatField()
    weight_unit = serializers.CharField()
    purity = serializers.FloatField()
    diameter_or_dimensions = serializers.CharField()
    pricing_mode = serializers.CharField()
    unit_price = serializers.FloatField()
    tiers = PublicProductTierSerializer(many=True)
    stock = serializers.IntegerField()
    status = serializers.CharField()
    is_orderable = serializers.BooleanField()
    is_featured = serializers.BooleanField()
    is_best_seller = serializers.BooleanField()
    is_active = serializers.BooleanField()
    visual_type = serializers.CharField()
    image_url = serializers.CharField(allow_null=True)
    images = PublicProductImageSerializer(many=True)
    highlights = serializers.ListField(child=serializers.CharField())


class PublicProductDetailSerializer(PublicProductSerializer):
    related_products = PublicProductSerializer(many=True)


def serialize_category_node(node: dict, request=None) -> dict:
    cat = node["obj"]
    return {
        "id": str(cat.id),
        "name": cat.name,
        "slug": cat.slug,
        "description": cat.description,
        "parent_id": str(cat.parent_id) if cat.parent_id else None,
        "is_active": cat.is_active,
        "sort_order": cat.sort_order,
        "badge": cat.badge,
        "accent_label": cat.accent_label,
        "visual_type": cat.visual_type,
        "image_url": _build_media_url(request, cat.image),
        "product_count": node["product_count"],
        "children": [serialize_category_node(ch, request=request) for ch in node["children"]],
    }


def serialize_product_dict(product, unit_price, tier_prices: list[dict], request=None) -> dict:
    images_qs = list(product.images.all())
    images = [
        {
            "id": img.id,
            "url": _build_media_url(request, img.image),
            "alt_text": img.alt_text or product.short_name,
            "view_type": img.view_type,
            "is_primary": img.is_primary,
        }
        for img in images_qs
    ]
    primary_url = next((i["url"] for i in images if i["is_primary"]), images[0]["url"] if images else None)
    root_slug = product.category.parent.slug if product.category.parent_id else product.category.slug

    return {
        "id": str(product.id),
        "sku": product.sku,
        "name": product.name,
        "short_name": product.short_name,
        "slug": product.slug,
        "description": product.description,
        "category_id": str(product.category_id),
        "category_slug": root_slug,
        "brand": product.brand,
        "year": product.year,
        "weight": float(product.weight),
        "weight_unit": product.weight_unit,
        "purity": float(product.purity),
        "diameter_or_dimensions": product.diameter_or_dimensions,
        "pricing_mode": product.pricing_mode,
        "unit_price": float(unit_price),
        "tiers": [
            {
                "min_qty": t["min_qty"],
                "max_qty": t["max_qty"],
                "unit_price": float(t["unit_price"]),
            }
            for t in tier_prices
        ],
        "stock": product.stock,
        "status": product.status,
        "is_orderable": product.is_orderable,
        "is_featured": product.is_featured,
        "is_best_seller": product.is_best_seller,
        "is_active": product.is_active,
        "visual_type": product.visual_type,
        "image_url": primary_url,
        "images": images,
        "highlights": [h.text for h in product.highlights.all()],
    }

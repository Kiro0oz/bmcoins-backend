"""django-import-export resource definitions for Categories and Silver Products."""
from import_export import fields, resources
from import_export.widgets import ForeignKeyWidget

from .models import Category, Product


class CategoryResource(resources.ModelResource):
    parent = fields.Field(
        column_name="parent_slug",
        attribute="parent",
        widget=ForeignKeyWidget(Category, field="slug"),
    )

    class Meta:
        model = Category
        import_id_fields = ("slug",)
        fields = (
            "id",
            "name",
            "slug",
            "parent",
            "description",
            "badge",
            "accent_label",
            "visual_type",
            "default_premium_fixed",
            "default_premium_percent",
            "sort_order",
            "is_active",
            "seo_title",
            "seo_description",
        )
        export_order = fields


class ProductResource(resources.ModelResource):
    category = fields.Field(
        column_name="category_slug",
        attribute="category",
        widget=ForeignKeyWidget(Category, field="slug"),
    )

    class Meta:
        model = Product
        import_id_fields = ("slug",)
        fields = (
            "id",
            "sku",
            "name",
            "short_name",
            "slug",
            "category",
            "brand",
            "year",
            "metal",
            "weight",
            "weight_unit",
            "purity",
            "diameter_or_dimensions",
            "pricing_mode",
            "premium_fixed",
            "premium_percent",
            "manual_price",
            "stock",
            "status",
            "is_featured",
            "is_best_seller",
            "is_active",
            "sort_order",
            "visual_type",
            "seo_title",
            "seo_description",
        )
        export_order = fields
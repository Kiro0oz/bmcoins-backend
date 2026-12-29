"""django-import-export resource definition for Orders."""
from import_export import resources

from .models import Order


class OrderResource(resources.ModelResource):
    class Meta:
        model = Order
        import_id_fields = ("order_number",)
        fields = (
            "order_number",
            "status",
            "first_name",
            "last_name",
            "phone",
            "email",
            "city",
            "state",
            "preferred_contact",
            "spot_price_snapshot",
            "subtotal_snapshot",
            "total_snapshot",
            "stock_deducted",
            "email_status",
            "created_at",
        )
        export_order = fields
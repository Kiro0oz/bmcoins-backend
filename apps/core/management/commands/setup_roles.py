"""Idempotent RBAC role setup command matching PRD 05 Section 5."""
from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

ROLE_PERMISSIONS = {
    "Store Manager": {
        "catalog": {
            "category": ["view", "add", "change", "delete"],
            "product": ["view", "add", "change", "delete"],
            "pricetier": ["view", "add", "change", "delete"],
            "productimage": ["view", "add", "change", "delete"],
            "producthighlight": ["view", "add", "change", "delete"],
        },
        "pricing": {
            "pricingconfig": ["view", "change"],
            "spotprice": ["view"],
            "spotpricehistory": ["view"],
        },
        "orders": {
            "order": ["view", "change"],
            "orderitem": ["view"],
            "orderstatuslog": ["view", "add"],
            "customerlead": ["view", "change"],
            "pricelock": ["view"],
        },
        "core": {
            "storesettings": ["view", "change"],
            "customerreview": ["view", "add", "change", "delete"],
        },
    },
    "Sales Representative": {
        "catalog": {
            "category": ["view"],
            "product": ["view"],
            "pricetier": ["view"],
            "productimage": ["view"],
            "producthighlight": ["view"],
        },
        "pricing": {
            "pricingconfig": ["view"],
            "spotprice": ["view"],
            "spotpricehistory": ["view"],
        },
        "orders": {
            "order": ["view", "change"],
            "orderitem": ["view"],
            "orderstatuslog": ["view", "add"],
            "customerlead": ["view", "change"],
            "pricelock": ["view"],
        },
    },
}


class Command(BaseCommand):
    help = "Idempotently creates BMcoins Store Manager and Sales Representative RBAC groups."

    def handle(self, *args, **options):
        for role_name, app_map in ROLE_PERMISSIONS.items():
            group, _ = Group.objects.get_or_create(name=role_name)
            perms = []
            for app_label, model_map in app_map.items():
                for model_name, actions in model_map.items():
                    for action in actions:
                        codename = f"{action}_{model_name}"
                        perm = Permission.objects.filter(
                            content_type__app_label=app_label,
                            codename=codename,
                        ).first()
                        if perm:
                            perms.append(perm)
            group.permissions.set(perms)
            self.stdout.write(
                self.style.SUCCESS(f"Synced group '{role_name}' with {len(perms)} permissions.")
            )

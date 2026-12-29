"""Staff-protected views for the Jazzmin Dashboard and Admin live pricing preview."""
import json
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import JsonResponse
from django.shortcuts import redirect
from django.views.decorators.http import require_POST

from apps.catalog.models import Category, PricingModeChoices, WeightUnitChoices
from apps.pricing.models import PricingConfig, SpotPrice
from apps.pricing.services.calculator import calculate_internal_price, round_usd
from apps.pricing.services.ingestion import sync_silver_spot


def _require_pricing_change_perm(user) -> None:
    if not (user.is_superuser or user.has_perm("pricing.change_pricingconfig")):
        raise PermissionDenied("You do not have permission to modify live pricing controls.")


@staff_member_required
@require_POST
def refresh_spot_now(request):
    """Trigger an immediate dual-verified silver spot fetch from the Admin Dashboard."""
    _require_pricing_change_perm(request.user)
    result = sync_silver_spot()
    if result.status == "updated":
        messages.success(
            request,
            f"Silver spot refreshed: ${result.effective_price_usd_oz:.2f}/oz via {result.provider}.",
        )
    elif result.status == "skipped_frozen":
        messages.warning(request, f"Spot refresh skipped: {result.message}")
    else:
        messages.error(request, f"Spot refresh failed: {result.message}")
    return redirect("admin:index")


@staff_member_required
@require_POST
def toggle_price_freeze(request):
    """Toggle manual emergency price freeze from the Admin Dashboard."""
    _require_pricing_change_perm(request.user)
    config = PricingConfig.get_solo()
    if config.is_frozen:
        config.is_frozen = False
        config.freeze_reason = ""
        config.save()
        messages.success(request, "Silver spot pricing UNFROZEN — live updates resumed.")
    else:
        config.is_frozen = True
        config.freeze_reason = f"Manual freeze by {request.user.get_username()}"
        config.save()
        messages.warning(request, "Silver spot pricing FROZEN manually.")
    return redirect("admin:index")


def _parse_decimal(raw_val, field_name: str, default: Decimal | None = None) -> Decimal | None:
    if raw_val is None or str(raw_val).strip() == "":
        return default
    try:
        return Decimal(str(raw_val).strip())
    except InvalidOperation as exc:
        raise ValueError(f"Invalid decimal value for '{field_name}'.") from exc


@staff_member_required
@require_POST
def pricing_preview_view(request):
    """Return live Melt Value, private Admin Commission, and final Total for Jazzmin Product form."""
    if request.content_type and "application/json" in request.content_type:
        try:
            payload = json.loads(request.body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return JsonResponse({"error": "Invalid JSON payload."}, status=400)
    else:
        payload = request.POST

    try:
        weight = _parse_decimal(payload.get("weight"), "weight")
        if weight is None or weight <= 0:
            return JsonResponse({"error": "Weight must be greater than 0."}, status=400)

        weight_unit = str(payload.get("weight_unit") or WeightUnitChoices.OZ).strip()
        if weight_unit not in {c.value for c in WeightUnitChoices}:
            return JsonResponse({"error": f"Unsupported weight unit: {weight_unit}."}, status=400)

        purity = _parse_decimal(payload.get("purity"), "purity", Decimal("0.9990"))
        if purity is None or purity <= 0 or purity > Decimal("1.0000"):
            return JsonResponse({"error": "Purity must be between 0.0001 and 1.0000."}, status=400)

        pricing_mode = str(payload.get("pricing_mode") or PricingModeChoices.LIVE).strip()
        if pricing_mode not in {c.value for c in PricingModeChoices}:
            return JsonResponse({"error": f"Invalid pricing mode: {pricing_mode}."}, status=400)

        premium_fixed = _parse_decimal(payload.get("premium_fixed"), "premium_fixed", None)
        premium_percent = _parse_decimal(payload.get("premium_percent"), "premium_percent", None)
        manual_price = _parse_decimal(payload.get("manual_price"), "manual_price", None)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    category_id = str(payload.get("category_id") or "").strip()
    if category_id and (premium_fixed is None or premium_percent is None):
        try:
            cat = Category.objects.filter(pk=category_id).first()
        except (ValueError, ValidationError):
            cat = None
        if cat is not None:
            if premium_fixed is None:
                premium_fixed = cat.default_premium_fixed
            if premium_percent is None:
                premium_percent = cat.default_premium_percent

    premium_fixed = Decimal("0.00") if premium_fixed is None else premium_fixed
    premium_percent = Decimal("0.00") if premium_percent is None else premium_percent

    if pricing_mode == PricingModeChoices.MANUAL and (manual_price is None or manual_price <= 0):
        return JsonResponse(
            {"error": "Enter a positive manual price when pricing mode is Manual."},
            status=400,
        )

    spot = SpotPrice.objects.filter(metal="XAG").first()
    if spot is None and pricing_mode == PricingModeChoices.LIVE:
        return JsonResponse(
            {"error": "Silver spot price is not initialized yet. Run fetch_spot_once first."},
            status=503,
        )

    spot_usd_oz = spot.price_usd_oz if spot is not None else Decimal("0.00")
    config = PricingConfig.get_solo()

    dummy_product = SimpleNamespace(
        weight=weight,
        weight_unit=weight_unit,
        purity=purity,
        pricing_mode=pricing_mode,
        premium_fixed=premium_fixed,
        premium_percent=premium_percent,
        manual_price=manual_price,
        tiers=[],
    )
    breakdown = calculate_internal_price(
        product=dummy_product,
        spot_usd_oz=spot_usd_oz,
        quantity=1,
        global_markup_percent=config.global_markup_percent,
        tiers=[],
    )
    return JsonResponse(
        {
            "pricingMode": pricing_mode,
            "spotUsdOz": f"{round_usd(spot_usd_oz):.2f}",
            "globalMarkupPercent": f"{round_usd(config.global_markup_percent):.2f}",
            "meltValue": f"{breakdown.melt_value:.2f}",
            "commissionApplied": f"{breakdown.commission_applied:.2f}",
            "effectiveFixedCommission": f"{round_usd(premium_fixed):.2f}",
            "effectivePercentCommission": f"{round_usd(premium_percent):.2f}",
            "unitPrice": f"{breakdown.unit_price:.2f}",
        }
    )

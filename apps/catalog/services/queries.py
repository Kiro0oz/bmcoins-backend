"""Read-only query helpers for public catalog endpoints (filtering, sorting, related)."""
import uuid
from decimal import Decimal, InvalidOperation

from django.db.models import Count, Q

from apps.catalog.models import Category, Product
from apps.pricing.models import PricingConfig, SpotPrice
from apps.pricing.services.calculator import (
    calculate_public_price,
    calculate_public_tier_prices,
    weight_to_troy_oz,
)


def _parse_bool(value: str | None) -> bool | None:
    if value is None:
        return None
    low = value.strip().lower()
    if low in {"true", "1", "yes"}:
        return True
    if low in {"false", "0", "no"}:
        return False
    return None


def _parse_decimal(value: str | None) -> Decimal | None:
    if not value:
        return None
    try:
        return Decimal(value.strip())
    except InvalidOperation:
        return None


def _parse_uuids(raw: str | None) -> list[uuid.UUID]:
    if not raw:
        return []
    result = []
    for part in raw.split(","):
        candidate = part.strip()
        if not candidate:
            continue
        try:
            result.append(uuid.UUID(candidate))
        except ValueError:
            continue
    return result


def get_active_spot_and_markup() -> tuple[Decimal, Decimal]:
    spot = SpotPrice.objects.filter(metal="XAG").first()
    config = PricingConfig.get_solo()
    spot_price = spot.price_usd_oz if spot else Decimal("0.0000")
    return spot_price, config.global_markup_percent


def get_category_tree() -> list[dict]:
    """Return active 2-level category tree with accurate active product counts."""
    counts_qs = (
        Product.objects.public_active()
        .values("category_id")
        .annotate(total=Count("id"))
    )
    direct_counts: dict = {row["category_id"]: row["total"] for row in counts_qs}

    categories = list(
        Category.objects.filter(is_active=True)
        .select_related("parent")
        .order_by("sort_order", "name")
    )

    children_by_parent: dict = {}
    roots: list[Category] = []
    for cat in categories:
        if cat.parent_id is None:
            roots.append(cat)
        elif cat.parent and cat.parent.is_active:
            children_by_parent.setdefault(cat.parent_id, []).append(cat)

    tree: list[dict] = []
    for root in roots:
        child_nodes = []
        child_total = 0
        for child in children_by_parent.get(root.id, []):
            c_count = direct_counts.get(child.id, 0)
            child_total += c_count
            child_nodes.append(
                {
                    "obj": child,
                    "product_count": c_count,
                    "children": [],
                }
            )
        tree.append(
            {
                "obj": root,
                "product_count": direct_counts.get(root.id, 0) + child_total,
                "children": child_nodes,
            }
        )
    return tree


def base_public_products_qs():
    return (
        Product.objects.public_active()
        .select_related("category", "category__parent")
        .prefetch_related("tiers", "images", "highlights")
    )


def filter_and_sort_products(
    params,
    spot_usd_oz: Decimal,
    global_markup_percent: Decimal,
) -> list[tuple[Product, Decimal, list[dict]]]:
    """Apply all public storefront filters & dynamic live-Total sorting."""
    qs = base_public_products_qs()

    category_slug = (params.get("category") or "").strip()
    if category_slug and category_slug.lower() != "all":
        qs = qs.filter(
            Q(category__slug=category_slug) | Q(category__parent__slug=category_slug)
        )

    search = (params.get("search") or "").strip()
    if search:
        qs = qs.filter(
            Q(name__icontains=search)
            | Q(short_name__icontains=search)
            | Q(brand__icontains=search)
            | Q(description__icontains=search)
            | Q(sku__icontains=search)
            | Q(category__name__icontains=search)
        )

    featured = _parse_bool(params.get("featured"))
    if featured is not None:
        qs = qs.filter(is_featured=featured)

    best_seller = _parse_bool(params.get("bestSeller") or params.get("best_seller"))
    if best_seller is not None:
        qs = qs.filter(is_best_seller=best_seller)

    status_param = (params.get("status") or "").strip()
    if status_param:
        qs = qs.filter(status=status_param)

    weight_unit = (params.get("weightUnit") or params.get("weight_unit") or "").strip()
    if weight_unit in {"oz", "g", "kg"}:
        qs = qs.filter(weight_unit=weight_unit)

    purity = _parse_decimal(params.get("purity"))
    if purity is not None:
        qs = qs.filter(purity=purity)

    brand = (params.get("brand") or "").strip()
    if brand:
        qs = qs.filter(brand__icontains=brand)

    ids_param = params.get("ids")
    if ids_param is not None:
        parsed_ids = _parse_uuids(ids_param)
        qs = qs.filter(id__in=parsed_ids)

    slugs_param = params.get("slugs")
    if slugs_param is not None:
        slug_list = [s.strip() for s in slugs_param.split(",") if s.strip()]
        qs = qs.filter(slug__in=slug_list)

    min_oz = _parse_decimal(params.get("minWeightOz") or params.get("min_weight_oz"))
    max_oz = _parse_decimal(params.get("maxWeightOz") or params.get("max_weight_oz"))

    rows: list[tuple[Product, Decimal, list[dict]]] = []
    for product in qs:
        if min_oz is not None or max_oz is not None:
            w_oz = weight_to_troy_oz(product.weight, product.weight_unit)
            if min_oz is not None and w_oz < min_oz:
                continue
            if max_oz is not None and w_oz > max_oz:
                continue
        pub_price = calculate_public_price(
            product=product,
            spot_usd_oz=spot_usd_oz,
            quantity=1,
            global_markup_percent=global_markup_percent,
        )
        tier_prices = calculate_public_tier_prices(
            product=product,
            spot_usd_oz=spot_usd_oz,
            global_markup_percent=global_markup_percent,
        )
        rows.append((product, pub_price.unit_price, tier_prices))

    sort_key = (params.get("sort") or "featured").strip().lower()
    if sort_key == "price_asc":
        rows.sort(key=lambda r: (r[1], r[0].sort_order, r[0].name))
    elif sort_key == "price_desc":
        rows.sort(key=lambda r: (-r[1], r[0].sort_order, r[0].name))
    elif sort_key == "newest":
        rows.sort(key=lambda r: r[0].created_at, reverse=True)
    else:
        # "featured" default: best sellers first, then featured, then sort_order
        rows.sort(
            key=lambda r: (
                -int(r[0].is_best_seller),
                -int(r[0].is_featured),
                r[0].sort_order,
                r[0].name,
            )
        )
    return rows


def get_related_products(product: Product, limit: int = 4) -> list[Product]:
    """Return up to `limit` active related products from the same category/parent."""
    base_qs = base_public_products_qs().exclude(id=product.id)
    root_cat_id = product.category.parent_id or product.category_id
    same_cat = list(
        base_qs.filter(
            Q(category_id=root_cat_id) | Q(category__parent_id=root_cat_id)
        )[:limit]
    )
    if len(same_cat) >= limit:
        return same_cat

    picked_ids = {p.id for p in same_cat}
    extras = list(
        base_qs.exclude(id__in=picked_ids).order_by("-is_featured", "-is_best_seller", "sort_order")[
            : limit - len(same_cat)
        ]
    )
    return same_cat + extras

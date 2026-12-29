"""Public catalog API views: categories tree, product listing, and product detail."""
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.catalog.serializers import (
    PublicCategorySerializer,
    PublicProductDetailSerializer,
    PublicProductSerializer,
    serialize_category_node,
    serialize_product_dict,
)
from apps.catalog.services.queries import (
    base_public_products_qs,
    filter_and_sort_products,
    get_active_spot_and_markup,
    get_category_tree,
    get_related_products,
)
from apps.core.exceptions import BMcoinsAPIException
from apps.pricing.services.calculator import (
    calculate_public_price,
    calculate_public_tier_prices,
)


class CategoryListView(APIView):
    """Returns active 2-level category hierarchy with active product counts."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public"

    @extend_schema(
        summary="List active hierarchical silver categories",
        responses={200: PublicCategorySerializer(many=True)},
        tags=["Catalog"],
    )
    def get(self, request):
        tree = get_category_tree()
        data = [serialize_category_node(node, request=request) for node in tree]
        resp = Response(data, status=status.HTTP_200_OK)
        resp["Cache-Control"] = "public, max-age=120, s-maxage=120"
        return resp


class ProductListView(APIView):
    """Lists active silver products with dynamic filtering, batch IDs, and Total-price sorting."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public"

    @extend_schema(
        summary="List active silver products (final Total price only)",
        parameters=[
            OpenApiParameter(name="category", type=str, required=False),
            OpenApiParameter(name="search", type=str, required=False),
            OpenApiParameter(name="featured", type=bool, required=False),
            OpenApiParameter(name="bestSeller", type=bool, required=False),
            OpenApiParameter(
                name="status",
                type=str,
                required=False,
                enum=["in_stock", "out_of_stock", "coming_soon", "pre_order"],
            ),
            OpenApiParameter(name="weightUnit", type=str, required=False, enum=["oz", "g", "kg"]),
            OpenApiParameter(name="purity", type=str, required=False),
            OpenApiParameter(name="minWeightOz", type=str, required=False),
            OpenApiParameter(name="maxWeightOz", type=str, required=False),
            OpenApiParameter(name="brand", type=str, required=False),
            OpenApiParameter(name="ids", type=str, required=False),
            OpenApiParameter(name="slugs", type=str, required=False),
            OpenApiParameter(
                name="sort",
                type=str,
                required=False,
                enum=["featured", "price_asc", "price_desc", "newest"],
            ),
        ],
        responses={200: PublicProductSerializer(many=True)},
        tags=["Catalog"],
    )
    def get(self, request):
        spot_price, markup = get_active_spot_and_markup()
        rows = filter_and_sort_products(request.query_params, spot_price, markup)
        data = [
            serialize_product_dict(prod, unit_price, tiers, request=request)
            for prod, unit_price, tiers in rows
        ]
        resp = Response(data, status=status.HTTP_200_OK)
        resp["Cache-Control"] = "public, max-age=30, s-maxage=30"
        return resp


class ProductDetailView(APIView):
    """Returns full silver product detail, gallery, Total tiers, and related items."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public"

    @extend_schema(
        summary="Get silver product detail by slug (final Total price only)",
        responses={200: PublicProductDetailSerializer, 404: dict},
        tags=["Catalog"],
    )
    def get(self, request, slug: str):
        product = base_public_products_qs().filter(slug=slug).first()
        if product is None:
            raise BMcoinsAPIException(
                detail="Silver product not found.",
                code="NOT_FOUND",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        spot_price, markup = get_active_spot_and_markup()
        pub_price = calculate_public_price(product, spot_price, 1, markup)
        tier_prices = calculate_public_tier_prices(product, spot_price, markup)
        data = serialize_product_dict(product, pub_price.unit_price, tier_prices, request=request)

        related_payload = []
        for rel in get_related_products(product, limit=4):
            rel_price = calculate_public_price(rel, spot_price, 1, markup)
            rel_tiers = calculate_public_tier_prices(rel, spot_price, markup)
            related_payload.append(
                serialize_product_dict(rel, rel_price.unit_price, rel_tiers, request=request)
            )
        data["related_products"] = related_payload

        resp = Response(data, status=status.HTTP_200_OK)
        resp["Cache-Control"] = "public, max-age=30, s-maxage=30"
        return resp

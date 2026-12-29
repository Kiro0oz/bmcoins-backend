"""Template tag supplying KPI & live spot overview data to admin/index.html."""
from django import template

from apps.dashboard.services import get_dashboard_overview_context

register = template.Library()


@register.simple_tag
def get_dashboard_overview():
    return get_dashboard_overview_context()

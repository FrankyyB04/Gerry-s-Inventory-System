from django.utils import timezone
from .services import compute_branch_kpis


def branch_workspace_context(request):
    """Injects live SM City Lucena alert counts, low-stock items, and date into the app shell."""
    if not request.user.is_authenticated:
        return {}

    kpis = getattr(request, '_branch_kpis', None)
    if kpis is None:
        kpis = compute_branch_kpis()
        request._branch_kpis = kpis

    queued_orders = request.session.get('queued_dish_orders', {})
    try:
        queued_orders_count = sum(int(v) for v in queued_orders.values() if int(v) > 0)
    except (TypeError, ValueError):
        queued_orders_count = 0

    return {
        'branch_alert_count': kpis['alert_count'],
        'branch_alert_items': kpis['alert_items'][:6],
        'queued_orders_count': queued_orders_count,
        'workspace_today': timezone.localtime(),
    }

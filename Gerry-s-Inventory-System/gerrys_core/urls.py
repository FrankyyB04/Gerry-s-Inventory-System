from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.urls import include, path

from accounts.decorators import get_client_ip
from accounts.models import SecurityAuditLog

admin.site.site_header = "Gerry's Grill SM City Lucena — Developer Provisioning Admin"
admin.site.site_title = "Gerry's Grill Admin"
admin.site.index_title = "Provisioned User Accounts & System Administration"


def _superuser_only_admin_has_permission(request):
    """
    Business Rule 2:
    User accounts are managed exclusively by the authorized development team / system administrator.
    Store Managers and Staff are strictly blocked from the provisioning admin portal.
    """
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated:
        return False
    if user.is_active and user.is_superuser:
        return True

    SecurityAuditLog.objects.create(
        event_type=SecurityAuditLog.EventType.ACCESS_DENIED,
        account_id_attempted=getattr(user, 'account_id', ''),
        user=user,
        ip_address=get_client_ip(request),
        user_agent=request.META.get('HTTP_USER_AGENT', '')[:255],
        detail=f"Non-superuser ({user.role}) attempted access to restricted admin portal: {request.path}",
    )
    raise PermissionDenied(
        "Access Denied: Account provisioning and system administration are restricted strictly to system developers."
    )


admin.site.has_permission = _superuser_only_admin_has_permission

urlpatterns = [
    path(settings.ADMIN_URL_PATH, admin.site.urls),
    path('accounts/', include('accounts.urls')),
    path('system-admin/', include('accounts.system_admin_urls')),
    path('', include('inventory.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

handler403 = 'inventory.views.error_403_view'
handler404 = 'inventory.views.error_404_view'
handler500 = 'inventory.views.error_500_view'

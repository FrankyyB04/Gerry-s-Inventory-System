from functools import wraps
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse

from .models import AccountUser, SecurityAuditLog


def get_client_ip(request):
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        return x_forwarded_for.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR')


def _is_ajax_or_json(request) -> bool:
    return (
        request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        or 'application/json' in request.headers.get('Accept', '')
    )


def _deny_and_audit(request, detail: str, message: str):
    user = request.user if getattr(request, 'user', None) and request.user.is_authenticated else None
    SecurityAuditLog.objects.create(
        event_type=SecurityAuditLog.EventType.ACCESS_DENIED,
        account_id_attempted=getattr(user, 'account_id', ''),
        user=user,
        ip_address=get_client_ip(request),
        user_agent=request.META.get('HTTP_USER_AGENT', '')[:255],
        detail=detail[:255],
    )
    if _is_ajax_or_json(request):
        return JsonResponse({'ok': False, 'error': message}, status=403)
    raise PermissionDenied(message)


def branch_member_required(view_func):
    """
    Business Rules 1 & 15:
    Ensures user is authenticated, active, holds a valid branch role,
    and belongs exclusively to Gerry's Grill SM City Lucena.
    """
    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        user = request.user
        valid_roles = (
            AccountUser.Role.SYSTEM_ADMIN,
            AccountUser.Role.STORE_MANAGER,
            AccountUser.Role.STAFF,
        )
        if not user.is_active or user.branch_name != 'SM City Lucena' or user.role not in valid_roles:
            return _deny_and_audit(
                request,
                detail=f"Branch/role check failed on {request.method} {request.path}",
                message="Access restricted to authorized SM City Lucena branch personnel.",
            )
        return view_func(request, *args, **kwargs)
    return _wrapped


def capability_required(capability: str, manager_only: bool = False):
    """
    Granular server-side RBAC decorator enforcing role & capability authorization
    on every protected read/write route (Process & Calculation Contract Section 6).
    """
    def decorator(view_func):
        @branch_member_required
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            user = request.user
            if manager_only and not user.is_store_manager:
                return _deny_and_audit(
                    request,
                    detail=f"Staff ({user.account_id}) attempted Store Manager action [{capability}]: {request.method} {request.path}",
                    message="Forbidden: Only the Store Manager is authorized to perform this action.",
                )
            if not user.has_capability(capability):
                return _deny_and_audit(
                    request,
                    detail=f"Role {user.role} ({user.account_id}) lacks capability '{capability}' on {request.method} {request.path}",
                    message=f"Forbidden: Your role ({user.get_role_display()}) does not have permission for this operation.",
                )
            return view_func(request, *args, **kwargs)
        return _wrapped
    return decorator


def system_admin_required(view_func):
    """
    Restricts system administration (analytics dashboard and account provisioning)
    to the System Administrator role. Branch roles are denied with HTTP 403 and audited.
    """
    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        user = request.user
        if not user.is_active or not user.is_system_admin:
            return _deny_and_audit(
                request,
                detail=f"Role {getattr(user, 'role', '?')} ({getattr(user, 'account_id', '?')}) attempted system administration: {request.method} {request.path}",
                message="Forbidden: Only the System Administrator can access this area.",
            )
        return view_func(request, *args, **kwargs)
    return _wrapped


def manager_required(view_func):
    """
    Strict server-side RBAC enforcement for Store Manager exclusive actions:
    - Adding, editing, or deleting inventory items (Business Rule 14)
    - Editing dish recipes and disclosed ingredients (Business Rule 13)
    Staff direct POST/API attempts are blocked with HTTP 403 and logged.
    """
    @branch_member_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        user = request.user
        if not user.is_store_manager:
            return _deny_and_audit(
                request,
                detail=f"Staff account ({user.account_id}) attempted Store Manager action: {request.method} {request.path}",
                message="Only the Store Manager is authorized to perform this action.",
            )
        return view_func(request, *args, **kwargs)
    return _wrapped

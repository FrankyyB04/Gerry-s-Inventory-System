import time
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect

from .decorators import get_client_ip
from .models import AccountUser, SecurityAuditLog


class SecurityHeadersMiddleware:
    """
    Adds strict Content-Security-Policy, Permissions-Policy, and anti-caching headers
    so authenticated inventory & cost pages cannot be viewed via browser back-button after logout.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        # Content Security Policy (allows self-hosted static assets and Google Fonts Inter)
        csp = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            "img-src 'self' data:; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self';"
        )
        response.setdefault('Content-Security-Policy', csp)
        response.setdefault('Permissions-Policy', 'geolocation=(), microphone=(), camera=(), payment=()')

        # Prevent sensitive inventory data caching in shared branch terminals
        if request.user.is_authenticated:
            response['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0, private'
            response['Pragma'] = 'no-cache'
            response['Expires'] = '0'

        return response


class BranchAccountAuthorizationMiddleware:
    """
    Continuous session authorization guard:
    Immediately revokes active sessions if an account is deactivated, reassigned outside
    SM City Lucena, or lacks a valid provisioned branch role.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            user = request.user
            valid_roles = (
                AccountUser.Role.SYSTEM_ADMIN,
                AccountUser.Role.STORE_MANAGER,
                AccountUser.Role.STAFF,
            )
            if not user.is_active or user.branch_name != 'SM City Lucena' or user.role not in valid_roles:
                SecurityAuditLog.objects.create(
                    event_type=SecurityAuditLog.EventType.ACCESS_DENIED,
                    account_id_attempted=getattr(user, 'account_id', ''),
                    user=user,
                    ip_address=get_client_ip(request),
                    user_agent=request.META.get('HTTP_USER_AGENT', '')[:255],
                    detail=f"Session revoked: invalid active/branch/role state on {request.path}",
                )
                logout(request)
                messages.error(request, 'Your workspace authorization is no longer active. Contact system administration.')
                return redirect('accounts:login')

        return self.get_response(request)


class SessionIdleTimeoutMiddleware:
    """Automatically ends inactive branch terminal sessions after configured idle timeout."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            now = int(time.time())
            last_activity = request.session.get('_last_activity_ts')
            timeout = getattr(settings, 'SESSION_IDLE_TIMEOUT_SECONDS', 3600)

            if last_activity is not None and (now - int(last_activity)) > timeout:
                user = request.user
                SecurityAuditLog.objects.create(
                    event_type=SecurityAuditLog.EventType.SESSION_TIMEOUT,
                    account_id_attempted=user.account_id,
                    user=user,
                    ip_address=get_client_ip(request),
                    user_agent=request.META.get('HTTP_USER_AGENT', '')[:255],
                    detail='Session expired due to inactivity.',
                )
                logout(request)
                messages.warning(request, 'Your session expired due to inactivity. Please sign in again.')
                return redirect('accounts:login')

            request.session['_last_activity_ts'] = now

        return self.get_response(request)

from datetime import timedelta
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from .decorators import get_client_ip
from .forms import AccountIDLoginForm
from .models import AccountUser, LoginAttemptTracker, SecurityAuditLog
from .permissions import sync_user_role_permissions

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15
DUMMY_PASSWORD_HASH = make_password('GerrysGrillLucenaDummyConstantTimeCheck#2026')


@never_cache
@require_http_methods(['GET', 'POST'])
def login_view(request):
    """
    Process Flow 01/ACCESS (A1 -> A2 -> A3 -> A4 -> A5):
    - Authenticates developer-provisioned Account ID + password.
    - Enforces constant-time password verification to prevent Account ID enumeration.
    - Enforces brute-force lockout protection & audit logging.
    - Synchronizes role-based permission group and rotates session key on login.
    """
    if request.user.is_authenticated:
        return redirect('inventory:dashboard')

    form = AccountIDLoginForm(request.POST or None)
    lockout_message = None

    if request.method == 'POST' and form.is_valid():
        account_id = form.cleaned_data['account_id']
        password = form.cleaned_data['password']
        remember_me = form.cleaned_data['remember_me']
        ip_address = get_client_ip(request) or '0.0.0.0'
        user_agent = request.META.get('HTTP_USER_AGENT', '')[:255]

        tracker_key = f"{account_id}:{ip_address}"
        tracker, _ = LoginAttemptTracker.objects.get_or_create(identifier=tracker_key)

        if tracker.is_locked():
            remaining = int((tracker.locked_until - timezone.now()).total_seconds() // 60) + 1
            lockout_message = (
                f"Too many failed sign-in attempts. Terminal access for this Account ID is temporarily locked "
                f"for {remaining} minute(s)."
            )
            SecurityAuditLog.objects.create(
                event_type=SecurityAuditLog.EventType.LOGIN_LOCKED,
                account_id_attempted=account_id,
                ip_address=ip_address,
                user_agent=user_agent,
                detail='Attempted login while locked out.',
            )
            return render(request, 'accounts/login.html', {'form': form, 'lockout_message': lockout_message}, status=429)

        # Constant-time lookup & authentication check to prevent timing-based user enumeration
        candidate = AccountUser.objects.filter(account_id=account_id).first()
        if candidate is None:
            check_password(password, DUMMY_PASSWORD_HASH)
            user = None
        else:
            user = authenticate(request, username=account_id, password=password)

        if user is not None and user.is_active:
            # Ensure role permission group is up to date
            sync_user_role_permissions(user)

            # Reset failed attempts tracker
            tracker.failed_attempts = 0
            tracker.locked_until = None
            tracker.save(update_fields=['failed_attempts', 'locked_until', 'last_attempt_at'])

            login(request, user)
            request.session.cycle_key()  # Prevent session fixation

            if remember_me:
                request.session.set_expiry(settings.SESSION_COOKIE_AGE)
            else:
                request.session.set_expiry(0)  # Expire on browser close

            SecurityAuditLog.objects.create(
                event_type=SecurityAuditLog.EventType.LOGIN_SUCCESS,
                account_id_attempted=user.account_id,
                user=user,
                ip_address=ip_address,
                user_agent=user_agent,
                detail=f"Authenticated as {user.get_role_display()} ({user.job_position})",
            )
            return redirect('inventory:dashboard')

        # Failed login handling
        tracker.failed_attempts += 1
        if tracker.failed_attempts >= MAX_FAILED_ATTEMPTS:
            tracker.locked_until = timezone.now() + timedelta(minutes=LOCKOUT_MINUTES)
            lockout_message = (
                f"Account temporarily locked after {MAX_FAILED_ATTEMPTS} invalid attempts. "
                f"Please wait {LOCKOUT_MINUTES} minutes or contact system administration."
            )
            event_type = SecurityAuditLog.EventType.LOGIN_LOCKED
        else:
            remaining_tries = MAX_FAILED_ATTEMPTS - tracker.failed_attempts
            form.add_error(
                None,
                f"Invalid Account ID or password. ({remaining_tries} attempt(s) remaining before temporary lockout.)"
            )
            event_type = SecurityAuditLog.EventType.LOGIN_FAILED

        tracker.save(update_fields=['failed_attempts', 'locked_until', 'last_attempt_at'])
        SecurityAuditLog.objects.create(
            event_type=event_type,
            account_id_attempted=account_id,
            user=candidate,
            ip_address=ip_address,
            user_agent=user_agent,
            detail=f"Failed login attempt #{tracker.failed_attempts}",
        )

    return render(request, 'accounts/login.html', {'form': form, 'lockout_message': lockout_message})


@require_POST
def logout_view(request):
    """
    Process Flow 13 (Log Out):
    POST-only CSRF-protected logout that flushes session data and returns to Login (A1).
    """
    if request.user.is_authenticated:
        SecurityAuditLog.objects.create(
            event_type=SecurityAuditLog.EventType.LOGOUT,
            account_id_attempted=request.user.account_id,
            user=request.user,
            ip_address=get_client_ip(request),
            user_agent=request.META.get('HTTP_USER_AGENT', '')[:255],
            detail='User signed out explicitly.',
        )
    logout(request)
    messages.info(request, 'You have been securely logged out of the SM City Lucena workspace.')
    return redirect('accounts:login')


@never_cache
@require_http_methods(['GET', 'POST'])
def blocked_registration_view(request):
    """
    Business Rule 2 - Account Provisioning:
    Public self-registration is strictly disabled. Any direct access to registration
    routes is rejected with HTTP 403 and recorded in the security audit trail.
    """
    user = request.user if request.user.is_authenticated else None
    SecurityAuditLog.objects.create(
        event_type=SecurityAuditLog.EventType.REGISTRATION_BLOCKED,
        account_id_attempted=getattr(user, 'account_id', ''),
        user=user,
        ip_address=get_client_ip(request),
        user_agent=request.META.get('HTTP_USER_AGENT', '')[:255],
        detail=f"Blocked public registration access ({request.method} {request.path})",
    )
    raise PermissionDenied(
        "Public self-registration is disabled. Employee accounts are provisioned exclusively by authorized system administrators."
    )

import io
import time
import uuid
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.sessions.models import Session
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db.models import Count, Q, Sum
from django.http import Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
from PIL import Image, ImageOps

from inventory.exports import build_analytics_workbook, excel_response, _pdf_response
from inventory.models import DeductionItem, DeductionTransaction
from inventory.services import compute_branch_kpis
from inventory.views import group_logs_by_date

from .decorators import branch_member_required, get_client_ip, system_admin_required
from .forms import AccountIDLoginForm, AvatarUploadForm, BranchAccountForm
from .models import AccountUser, LoginAttemptTracker, SecurityAuditLog
from .permissions import sync_user_role_permissions

MAX_FAILED_ATTEMPTS = 5
MAX_ACCOUNT_FAILED_ATTEMPTS = 10
LOCKOUT_MINUTES = 15


def post_login_redirect(user):
    """System Administrators land on the analysis dashboard; branch roles on the branch dashboard."""
    if user.is_system_admin:
        return redirect('system_admin:dashboard')
    return redirect('inventory:dashboard')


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
        return post_login_redirect(request.user)

    form = AccountIDLoginForm(request.POST or None)
    lockout_message = None

    if request.method == 'POST' and form.is_valid():
        account_id = form.cleaned_data['account_id']
        password = form.cleaned_data['password']
        remember_me = form.cleaned_data['remember_me']
        ip_address = get_client_ip(request) or '0.0.0.0'
        user_agent = request.META.get('HTTP_USER_AGENT', '')[:255]

        now = timezone.now()
        tracker_key = f"{account_id}:{ip_address}"
        account_tracker_key = f"account:{account_id}"

        tracker, _ = LoginAttemptTracker.objects.get_or_create(identifier=tracker_key)
        account_tracker, _ = LoginAttemptTracker.objects.get_or_create(identifier=account_tracker_key)

        if tracker.is_locked() or account_tracker.is_locked():
            lock_expiries = [
                t.locked_until for t in (tracker, account_tracker)
                if t.is_locked() and t.locked_until
            ]
            latest_expiry = max(lock_expiries)
            remaining = int((latest_expiry - now).total_seconds() // 60) + 1
            lockout_scope = 'Account-wide' if account_tracker.is_locked() else 'IP-scoped'
            lockout_message = (
                f"Too many failed sign-in attempts. Terminal access for this Account ID is temporarily locked "
                f"for {remaining} minute(s)."
            )
            SecurityAuditLog.objects.create(
                event_type=SecurityAuditLog.EventType.LOGIN_LOCKED,
                account_id_attempted=account_id,
                ip_address=ip_address,
                user_agent=user_agent,
                detail=f"Attempted login while locked out ({lockout_scope}).",
            )
            return render(request, 'accounts/login.html', {'form': form, 'lockout_message': lockout_message}, status=429)

        # Clear expired lockout counters so users get a fresh window after cooldown
        for item in (tracker, account_tracker):
            if item.locked_until and item.locked_until <= now:
                item.failed_attempts = 0
                item.locked_until = None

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

            # Reset both per-IP and account-wide failed attempts trackers
            for item in (tracker, account_tracker):
                item.failed_attempts = 0
                item.locked_until = None
                item.save(update_fields=['failed_attempts', 'locked_until', 'last_attempt_at'])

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
            return post_login_redirect(user)

        # Failed login handling (increment both per-IP and account-wide counters)
        tracker.failed_attempts += 1
        account_tracker.failed_attempts += 1

        ip_triggered = tracker.failed_attempts >= MAX_FAILED_ATTEMPTS
        account_triggered = account_tracker.failed_attempts >= MAX_ACCOUNT_FAILED_ATTEMPTS

        if ip_triggered:
            tracker.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
        if account_triggered:
            account_tracker.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)

        if ip_triggered or account_triggered:
            trigger_reason = (
                f"{MAX_ACCOUNT_FAILED_ATTEMPTS} distributed attempts across IPs"
                if account_triggered else f"{MAX_FAILED_ATTEMPTS} invalid attempts"
            )
            lockout_message = (
                f"Account temporarily locked after {trigger_reason}. "
                f"Please wait {LOCKOUT_MINUTES} minutes or contact system administration."
            )
            event_type = SecurityAuditLog.EventType.LOGIN_LOCKED
        else:
            remaining_tries = min(
                MAX_FAILED_ATTEMPTS - tracker.failed_attempts,
                MAX_ACCOUNT_FAILED_ATTEMPTS - account_tracker.failed_attempts,
            )
            form.add_error(
                None,
                f"Invalid Account ID or password. ({remaining_tries} attempt(s) remaining before temporary lockout.)"
            )
            event_type = SecurityAuditLog.EventType.LOGIN_FAILED

        tracker.save(update_fields=['failed_attempts', 'locked_until', 'last_attempt_at'])
        account_tracker.save(update_fields=['failed_attempts', 'locked_until', 'last_attempt_at'])
        SecurityAuditLog.objects.create(
            event_type=event_type,
            account_id_attempted=account_id,
            user=candidate,
            ip_address=ip_address,
            user_agent=user_agent,
            detail=(
                f"Failed login attempt #{tracker.failed_attempts} from {ip_address} "
                f"(account total: #{account_tracker.failed_attempts})"
            ),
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


# ---------------------------------------------------------------------------
# Profile picture
# ---------------------------------------------------------------------------

AVATAR_OUTPUT_SIZE = 512
AVATAR_MAX_SERVED_BYTES = 5 * 1024 * 1024


def _safe_redirect_target(request):
    """Only follow a same-origin 'next' value supplied by the page that posted the form."""
    candidate = request.POST.get('next') or ''
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return None


AVATAR_STORAGE_DIRECTORY = 'avatars'
AVATAR_ORPHAN_GRACE_SECONDS = 600
AVATAR_DELETE_ATTEMPTS = 4


def _delete_avatar_file(name: str) -> bool:
    """
    Deletes a stored profile picture, retrying briefly because Windows can still hold the
    file open while a response streams it. A file that survives is removed later by
    purge_orphan_avatars(), so a replaced or removed picture is never left referenced.
    """
    if not name:
        return True
    try:
        if not default_storage.exists(name):
            return True
    except Exception:
        return False

    for attempt in range(AVATAR_DELETE_ATTEMPTS):
        try:
            default_storage.delete(name)
            return True
        except Exception:
            time.sleep(0.08 * (attempt + 1))
    return False


def purge_orphan_avatars(grace_seconds: int = AVATAR_ORPHAN_GRACE_SECONDS) -> int:
    """
    Deletes picture files that no account references — typically a file that was still open
    when it was replaced. Files younger than the grace period are skipped so an upload being
    written right now is never touched. This helper never raises.
    """
    try:
        _, filenames = default_storage.listdir(AVATAR_STORAGE_DIRECTORY)
        if not filenames:
            return 0
        referenced = {
            name for name in AccountUser.objects.exclude(avatar='').values_list('avatar', flat=True) if name
        }
        cutoff = timezone.now().timestamp() - grace_seconds
        removed = 0
        for filename in filenames:
            name = f'{AVATAR_STORAGE_DIRECTORY}/{filename}'
            if name in referenced:
                continue
            try:
                modified = default_storage.get_modified_time(name).timestamp()
            except Exception:
                continue
            if modified > cutoff:
                continue
            if _delete_avatar_file(name):
                removed += 1
        return removed
    except Exception:
        return 0


@never_cache
@require_POST
@branch_member_required
def avatar_update_view(request):
    """
    Stores a square profile picture. The browser crop is only a convenience:
    AvatarUploadForm sniffs, size-limits and decodes the file once, then this view
    reuses that decoded image to centre-crop, scale and re-encode it as JPEG so no
    metadata or crafted payload from the original file reaches the media folder.
    """
    form = AvatarUploadForm(request.POST, request.FILES)
    if not form.is_valid():
        field_errors = form.errors.get_json_data().get('avatar') or []
        error = field_errors[0]['message'] if field_errors else 'Choose a valid image file.'
        return JsonResponse({'ok': False, 'error': error}, status=400)

    source = form.decoded_image
    try:
        if source is None:
            upload = form.cleaned_data['avatar']
            source = Image.open(io.BytesIO(upload.read()))
            source.load()

        image = ImageOps.exif_transpose(source)

        width, height = image.size
        side = min(width, height)
        left = (width - side) // 2
        top = (height - side) // 2
        image = image.crop((left, top, left + side, top + side))
        image = image.resize((AVATAR_OUTPUT_SIZE, AVATAR_OUTPUT_SIZE), Image.LANCZOS)

        if image.mode in ('RGBA', 'LA', 'P'):
            image = image.convert('RGBA')
            flattened = Image.new('RGB', image.size, (255, 255, 255))
            flattened.paste(image, mask=image.split()[-1])
            image = flattened
        else:
            image = image.convert('RGB')

        buffer = io.BytesIO()
        image.save(buffer, format='JPEG', quality=88, optimize=True, progressive=True)
    except Exception:
        return JsonResponse(
            {'ok': False, 'error': 'That image could not be processed. Please try another photo.'},
            status=400,
        )
    finally:
        if source is not None:
            source.close()

    # Random file name per upload: no collisions, and the new URL bypasses stale caches.
    try:
        new_name = default_storage.save(
            f'{AVATAR_STORAGE_DIRECTORY}/{uuid.uuid4().hex}.jpg', ContentFile(buffer.getvalue())
        )
    except Exception:
        return JsonResponse(
            {'ok': False, 'error': 'The photo could not be stored. Please try again.'},
            status=400,
        )

    old_name = request.user.avatar.name if request.user.avatar else ''
    try:
        request.user.avatar = new_name
        request.user.save(update_fields=['avatar'])
    except Exception:
        # The database write failed: drop the new file and keep the picture the account already had.
        request.user.avatar = old_name
        _delete_avatar_file(new_name)
        return JsonResponse(
            {'ok': False, 'error': 'The photo could not be saved to your account. Please try again.'},
            status=400,
        )

    _delete_avatar_file(old_name)
    purge_orphan_avatars()

    SecurityAuditLog.objects.create(
        event_type=SecurityAuditLog.EventType.AVATAR_UPDATED,
        account_id_attempted=request.user.account_id,
        user=request.user,
        ip_address=get_client_ip(request),
        user_agent=request.META.get('HTTP_USER_AGENT', '')[:255],
        detail='Uploaded and re-encoded a new profile picture.',
    )

    return JsonResponse({'ok': True, 'avatar_url': request.user.avatar_url})


@never_cache
@require_POST
@branch_member_required
def avatar_remove_view(request):
    """Removes the stored profile picture and falls back to the default avatar."""
    old_name = request.user.avatar.name if request.user.avatar else ''
    if old_name:
        try:
            request.user.avatar = ''
            request.user.save(update_fields=['avatar'])
        except Exception:
            request.user.avatar = old_name
            messages.error(request, 'The profile picture could not be removed. Please try again.')
            return redirect(_safe_redirect_target(request) or post_login_redirect(request.user).url)

        _delete_avatar_file(old_name)
        purge_orphan_avatars()
        SecurityAuditLog.objects.create(
            event_type=SecurityAuditLog.EventType.AVATAR_REMOVED,
            account_id_attempted=request.user.account_id,
            user=request.user,
            ip_address=get_client_ip(request),
            user_agent=request.META.get('HTTP_USER_AGENT', '')[:255],
            detail='Removed the stored profile picture.',
        )
        messages.success(request, 'Profile picture removed.')
    return redirect(_safe_redirect_target(request) or post_login_redirect(request.user).url)


@never_cache
@require_http_methods(['GET', 'HEAD'])
@branch_member_required
def avatar_file_view(request):
    """
    Streams the signed-in account's profile picture. Serving it through Django instead of the
    DEBUG-only MEDIA_URL route keeps avatars working in production, and a missing file answers
    404 so the page falls back to the default avatar instead of a broken image.
    """
    avatar = request.user.avatar
    if not avatar:
        raise Http404('No profile picture set.')
    try:
        if not avatar.storage.exists(avatar.name):
            raise Http404('Profile picture file is missing.')
        if avatar.storage.size(avatar.name) > AVATAR_MAX_SERVED_BYTES:
            raise Http404('Profile picture file is too large.')
        # Read into memory instead of streaming the file: on Windows an open handle would
        # block replacing or deleting that picture until the response finished.
        with avatar.storage.open(avatar.name, 'rb') as handle:
            data = handle.read()
    except Http404:
        raise
    except Exception:
        raise Http404('Profile picture could not be read.')

    response = HttpResponse(data, content_type='image/jpeg')
    response['Content-Length'] = str(len(data))
    return response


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


# ---------------------------------------------------------------------------
# System Administrator: account provisioning
# ---------------------------------------------------------------------------

BRANCH_ACCOUNT_ROLES = (AccountUser.Role.STORE_MANAGER, AccountUser.Role.STAFF)
MANAGED_ACCOUNT_ROLES = (
    AccountUser.Role.SYSTEM_ADMIN,
    AccountUser.Role.STORE_MANAGER,
    AccountUser.Role.STAFF,
)


def _audit_provisioning(request, detail):
    SecurityAuditLog.objects.create(
        event_type=SecurityAuditLog.EventType.ACCOUNT_PROVISIONED,
        account_id_attempted=request.user.account_id,
        user=request.user,
        ip_address=get_client_ip(request),
        user_agent=request.META.get('HTTP_USER_AGENT', '')[:255],
        detail=detail[:255],
    )


@never_cache
@system_admin_required
@require_http_methods(['GET'])
def system_admin_accounts_view(request):
    """System Administrator: list, search and edit provisioned accounts."""
    search_q = request.GET.get('q', '').strip()
    role_filter = request.GET.get('role', '').strip()
    status_filter = request.GET.get('status', '').strip()

    accounts = AccountUser.objects.filter(role__in=MANAGED_ACCOUNT_ROLES)
    if search_q:
        accounts = accounts.filter(
            Q(account_id__icontains=search_q)
            | Q(full_name__icontains=search_q)
            | Q(job_position__icontains=search_q)
        )
    if role_filter in MANAGED_ACCOUNT_ROLES:
        accounts = accounts.filter(role=role_filter)
    if status_filter == 'active':
        accounts = accounts.filter(is_active=True)
    elif status_filter == 'inactive':
        accounts = accounts.filter(is_active=False)

    edit_id = request.GET.get('edit', '').strip()
    edit_account = None
    if edit_id.isdigit():
        edit_account = AccountUser.objects.filter(
            pk=int(edit_id), role__in=MANAGED_ACCOUNT_ROLES
        ).first()

    form = BranchAccountForm(instance=edit_account, is_create=edit_account is None)

    # Trackers are keyed as "ACCOUNT_ID:IP" or "account:ACCOUNT_ID". Surface any
    # account that currently has an unexpired lockout so the administrator can clear it.
    locked_account_ids = set()
    for identifier in LoginAttemptTracker.objects.filter(
        locked_until__gt=timezone.now()
    ).values_list('identifier', flat=True):
        if identifier.startswith('account:'):
            locked_account_ids.add(identifier.split(':', 1)[1])
        else:
            locked_account_ids.add(identifier.split(':', 1)[0])

    return render(request, 'accounts/account_list.html', {
        'active_nav': 'accounts_admin',
        'breadcrumb_section': 'System Administration',
        'breadcrumb_label': 'Staff accounts',
        'accounts': accounts.order_by('role', 'account_id'),
        'form': form,
        'edit_account': edit_account,
        'search_q': search_q,
        'role_filter': role_filter,
        'status_filter': status_filter,
        'total_accounts': accounts.count(),
        'locked_account_ids': locked_account_ids,
    })


@never_cache
@system_admin_required
@require_POST
def system_admin_account_create_view(request):
    """System Administrator: provision a new Store Manager or Staff account."""
    form = BranchAccountForm(request.POST, is_create=True)
    if form.is_valid():
        user = form.save()
        sync_user_role_permissions(user)
        _audit_provisioning(
            request,
            f"Provisioned {user.account_id} as {user.get_role_display()} ({user.job_position}).",
        )
        messages.success(
            request,
            f"Provisioned account {user.account_id} for {user.full_name} ({user.get_role_display()}).",
        )
    else:
        error_text = "; ".join(
            f"{field}: {', '.join(errs)}" for field, errs in form.errors.items()
        )
        messages.error(request, f"Could not provision account — {error_text}")
    return redirect('system_admin:accounts')


def _revoke_user_sessions(target_user: AccountUser, exclude_session_key: str = '') -> int:
    """Deletes all active database sessions belonging to target_user."""
    revoked_count = 0
    target_id_str = str(target_user.pk)
    active_sessions = Session.objects.filter(expire_date__gt=timezone.now())
    for session in active_sessions.iterator():
        if exclude_session_key and session.session_key == exclude_session_key:
            continue
        try:
            session_data = session.get_decoded()
        except Exception:
            continue
        if str(session_data.get('_auth_user_id', '')) == target_id_str:
            session.delete()
            revoked_count += 1
    return revoked_count


@never_cache
@system_admin_required
@require_POST
def system_admin_account_update_view(request, pk: int):
    """System Administrator: update identity, job position, role, status or password."""
    account = get_object_or_404(AccountUser, pk=pk, role__in=MANAGED_ACCOUNT_ROLES)
    old_active = account.is_active
    old_role = account.role
    form = BranchAccountForm(request.POST, instance=account, is_create=False, actor=request.user)
    if form.is_valid():
        password_changed = bool(form.cleaned_data.get('password'))
        user = form.save()
        role_changed = old_role != user.role
        sync_user_role_permissions(user)
        _audit_provisioning(
            request,
            f"Updated {user.account_id} ({user.get_role_display()}, {user.job_position}); "
            f"role {old_role} -> {user.role}; active {old_active} -> {user.is_active}; "
            f"password_reset={password_changed}.",
        )
        if password_changed:
            SecurityAuditLog.objects.create(
                event_type=SecurityAuditLog.EventType.PASSWORD_RESET,
                account_id_attempted=user.account_id,
                user=request.user,
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', '')[:255],
                detail=f"Password reset by {request.user.account_id} for {user.account_id}.",
            )

        if password_changed or role_changed:
            revoked_sessions = _revoke_user_sessions(
                user,
                exclude_session_key=request.session.session_key or '',
            )
            reasons = []
            if password_changed:
                reasons.append('password reset')
            if role_changed:
                reasons.append(f"role changed ({old_role} -> {user.role})")
            SecurityAuditLog.objects.create(
                event_type=SecurityAuditLog.EventType.SESSION_REVOKED,
                account_id_attempted=user.account_id,
                user=request.user,
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', '')[:255],
                detail=(
                    f"Revoked {revoked_sessions} active session(s) for {user.account_id} "
                    f"due to {' & '.join(reasons)}."
                ),
            )

        messages.success(request, f"Updated account {user.account_id} ({user.full_name}).")
    else:
        error_text = "; ".join(
            f"{field}: {', '.join(errs)}" for field, errs in form.errors.items()
        )
        messages.error(request, f"Could not update account — {error_text}")
    return redirect('system_admin:accounts')


@never_cache
@system_admin_required
@require_POST
def system_admin_unlock_account_view(request, pk: int):
    """
    System Administrator: clear the brute-force login lockout for a managed account.

    Lockouts are tracked per Account ID and client IP, so every tracker row for the
    account is removed. The action itself is written to the immutable security log.
    """
    account = get_object_or_404(AccountUser, pk=pk, role__in=MANAGED_ACCOUNT_ROLES)
    trackers = LoginAttemptTracker.objects.filter(
        Q(identifier__startswith=f"{account.account_id}:")
        | Q(identifier=f"account:{account.account_id}")
    )
    cleared = trackers.count()
    trackers.delete()

    SecurityAuditLog.objects.create(
        event_type=SecurityAuditLog.EventType.ACCOUNT_UNLOCKED,
        account_id_attempted=account.account_id,
        user=request.user,
        ip_address=get_client_ip(request),
        user_agent=request.META.get('HTTP_USER_AGENT', '')[:255],
        detail=(
            f"Login lockout cleared for {account.account_id} by "
            f"{request.user.account_id} ({cleared} tracker record(s) removed)."
        ),
    )
    messages.success(
        request,
        f"Login lockout cleared for {account.full_name} ({account.account_id}).",
    )
    return redirect('system_admin:accounts')


# ---------------------------------------------------------------------------
# System Administrator: branch analysis dashboard
# ---------------------------------------------------------------------------

def _build_system_admin_analytics(request=None):
    kpis = compute_branch_kpis()
    now = timezone.localtime()
    last_30_days = now - timedelta(days=30)

    transactions = DeductionTransaction.objects.all()
    branches = AccountUser.objects.filter(role__in=BRANCH_ACCOUNT_ROLES)

    total_deducted_cost = transactions.filter(is_reversed=False).aggregate(
        total=Sum('total_ingredient_cost')
    )['total'] or Decimal('0.00')
    cost_30_days = transactions.filter(
        is_reversed=False, created_at__gte=last_30_days
    ).aggregate(total=Sum('total_ingredient_cost'))['total'] or Decimal('0.00')

    top_consumed = list(
        DeductionItem.objects.filter(
            transaction__is_reversed=False,
            transaction__created_at__gte=last_30_days,
        )
        .values('ingredient_name_snapshot', 'unit_snapshot')
        .annotate(total_cost=Sum('line_cost_snapshot'), total_qty=Sum('quantity_deducted'))
        .order_by('-total_cost')[:6]
    )
    max_consumed = max((row['total_cost'] for row in top_consumed), default=Decimal('0.00')) or Decimal('1.00')
    for row in top_consumed:
        row['bar_pct'] = int((row['total_cost'] / max_consumed) * 100)

    employee_activity = list(
        transactions.filter(created_at__gte=last_30_days)
        .values(
            'performed_by__full_name',
            'performed_by__account_id',
            'performed_by__job_position',
        )
        .annotate(deductions=Count('id'), cost=Sum('total_ingredient_cost'))
        .order_by('-deductions')[:8]
    )

    start_day = timezone.localdate() - timedelta(days=6)
    trend_by_day = {
        row['created_at__date']: row
        for row in transactions.filter(created_at__date__gte=start_day)
        .values('created_at__date')
        .annotate(count=Count('id'), cost=Sum('total_ingredient_cost', filter=Q(is_reversed=False)))
    }
    daily_trend = []
    for offset in range(7):
        day = start_day + timedelta(days=offset)
        row = trend_by_day.get(day)
        daily_trend.append({
            'label': day.strftime('%a'),
            'date': day.strftime('%b %d'),
            'count': row['count'] if row else 0,
            'cost': (row['cost'] if row and row['cost'] is not None else Decimal('0.00')),
        })
    max_daily = max((row['count'] for row in daily_trend), default=0) or 1
    for row in daily_trend:
        row['bar_pct'] = int((row['count'] / max_daily) * 100)

    return {
        'kpis': kpis,
        'transactions': transactions,
        'branches': branches,
        'total_deducted_cost': total_deducted_cost,
        'cost_30_days': cost_30_days,
        'top_consumed': top_consumed,
        'employee_activity': employee_activity,
        'daily_trend': daily_trend,
    }


@never_cache
@system_admin_required
@require_http_methods(['GET'])
def system_admin_dashboard_export_view(request):
    fmt = request.GET.get('format', '').lower().strip()
    if fmt not in {'pdf', 'excel'}:
        return HttpResponseBadRequest('Unsupported export format.')
    ctx = _build_system_admin_analytics(request)
    generated_at = timezone.localtime()
    stamp = generated_at.strftime('%Y%m%d-%H%M')
    if fmt == 'excel':
        buf = build_analytics_workbook(
            kpis=ctx['kpis'],
            daily_trend=ctx['daily_trend'],
            top_consumed=ctx['top_consumed'],
            employee_activity=ctx['employee_activity'],
            transactions=ctx['transactions'],
            departments=ctx['kpis']['departments_breakdown'],
            generated_at=generated_at,
        )
        return excel_response(buf, f'gerrys-system-analytics-{stamp}.xlsx')

    from inventory.exports import _money
    k = ctx['kpis']
    sections = [
        {'heading': 'Key Metrics', 'headers': ['Metric', 'Value'], 'rows': [
            ['Total inventory value', f"PHP {_money(k.get('total_value')):,.2f}"],
            ['Total items', str(k.get('total_items', 0))],
            ['Healthy / Running out / Out of stock', f"{k.get('healthy_count',0)} / {k.get('running_out_count',0)} / {k.get('out_of_stock_count',0)}"],
            ['Deduction transactions', str(ctx['transactions'].count())],
            ['Reversed transactions', str(ctx['transactions'].filter(is_reversed=True).count())],
        ]},
        {'heading': 'Department Valuation', 'headers': ['Department', 'Stock Value', 'Share %', 'Low-stock Alerts'], 'rows': [
            [d.get('name'), f"PHP {_money(d.get('value')):,.2f}", f"{_money(d.get('share_pct')):.2f}%", str(d.get('alert_count',0))]
            for d in k.get('departments_breakdown', [])
        ]},
        {'heading': 'Top Consumed Ingredients (30 days)', 'headers': ['Ingredient', 'Qty', 'Total Cost'], 'rows': [
            [r.get('ingredient_name_snapshot'), f"{_money(r.get('total_qty')):g} {r.get('unit_snapshot','')}", f"PHP {_money(r.get('total_cost')):,.2f}"]
            for r in ctx['top_consumed']
        ]},
    ]
    return _pdf_response(f'gerrys-system-analytics-{stamp}.pdf', "Gerry's Grill SM City Lucena - System Analytics", f'Generated {generated_at.strftime("%B %d, %Y %I:%M %p")}', sections)


@never_cache
@system_admin_required
@require_http_methods(['GET'])
def system_admin_dashboard_view(request):
    """
    System Administrator analysis dashboard:
    branch valuation, stock health, deduction activity and employee activity.
    All figures are computed from live records. Security events now live on
    their own System Administration tab.
    """
    ctx = _build_system_admin_analytics(request)
    kpis = ctx['kpis']
    request._branch_kpis = kpis
    transactions = ctx['transactions']
    branches = ctx['branches']

    return render(request, 'accounts/system_admin_dashboard.html', {
        'active_nav': 'system_admin',
        'breadcrumb_section': 'System Administration',
        'breadcrumb_label': 'System analytics',
        'kpis': kpis,
        'staff_total': branches.filter(role=AccountUser.Role.STAFF).count(),
        'staff_active': branches.filter(role=AccountUser.Role.STAFF, is_active=True).count(),
        'manager_total': branches.filter(role=AccountUser.Role.STORE_MANAGER).count(),
        'admin_total': AccountUser.objects.filter(role=AccountUser.Role.SYSTEM_ADMIN).count(),
        'transaction_total': transactions.count(),
        'reversed_total': transactions.filter(is_reversed=True).count(),
        'total_deducted_cost': ctx['total_deducted_cost'],
        'cost_30_days': ctx['cost_30_days'],
        'top_consumed': ctx['top_consumed'],
        'employee_activity': ctx['employee_activity'],
        'daily_trend': ctx['daily_trend'],
    })


@never_cache
@system_admin_required
@require_http_methods(['GET'])
def system_admin_security_view(request):
    """
    System Administrator: authentication & authorization security event log with
    event-type, search, actor role/position and date-range filtering. Served as
    its own tab under the System Administration section.
    """
    security_logs = SecurityAuditLog.objects.select_related('user')
    sec_q = request.GET.get('sec_q', '').strip()
    sec_event = request.GET.get('sec_event', '').strip()
    sec_role = request.GET.get('sec_role', '').strip()
    sec_position = request.GET.get('sec_position', '').strip()
    sec_from = request.GET.get('sec_from', '').strip()
    sec_to = request.GET.get('sec_to', '').strip()

    valid_events = {choice for choice, _label in SecurityAuditLog.EventType.choices}
    if sec_event in valid_events:
        security_logs = security_logs.filter(event_type=sec_event)
    if sec_q:
        security_logs = security_logs.filter(
            Q(account_id_attempted__icontains=sec_q)
            | Q(detail__icontains=sec_q)
            | Q(ip_address__icontains=sec_q)
        )
    if sec_role:
        security_logs = security_logs.filter(Q(actor_role=sec_role) | Q(user__role=sec_role))
    if sec_position:
        security_logs = security_logs.filter(
            Q(actor_job_position__icontains=sec_position) | Q(user__job_position__icontains=sec_position)
        )
    parsed_sec_from = parse_date(sec_from) if sec_from else None
    parsed_sec_to = parse_date(sec_to) if sec_to else None
    if parsed_sec_from:
        security_logs = security_logs.filter(created_at__date__gte=parsed_sec_from)
    if parsed_sec_to:
        security_logs = security_logs.filter(created_at__date__lte=parsed_sec_to)
    security_logs = list(security_logs.order_by('-created_at')[:60])

    position_choices = [('', 'All positions')]
    position_values = set(
        AccountUser.objects.exclude(job_position='').values_list('job_position', flat=True).distinct()
    )
    position_values.update(
        SecurityAuditLog.objects.exclude(actor_job_position='').values_list('actor_job_position', flat=True).distinct()
    )
    position_choices += [(value, value) for value in sorted(position_values)]

    return render(request, 'accounts/system_admin_security.html', {
        'active_nav': 'security_events',
        'breadcrumb_section': 'System Administration',
        'breadcrumb_label': 'Security events',
        'security_logs': security_logs,
        'security_date_groups': group_logs_by_date(security_logs),
        'sec_q': sec_q,
        'sec_event': sec_event,
        'sec_role': sec_role,
        'sec_position': sec_position,
        'sec_from': sec_from,
        'sec_to': sec_to,
        'security_event_choices': SecurityAuditLog.EventType.choices,
        'role_choices': [('', 'All roles')] + [(c[0], c[1]) for c in AccountUser.Role.choices],
        'position_choices': position_choices,
    })

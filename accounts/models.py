import os

from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.core.validators import RegexValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone

from .managers import AccountUserManager
from .permissions import ROLE_CAPABILITIES


account_id_validator = RegexValidator(
    regex=r'^[A-Z0-9\-]{4,30}$',
    message='Account ID must contain 4–30 uppercase letters, numbers, or hyphens (e.g., MGR-LUC-001).'
)


class AccountUser(AbstractBaseUser, PermissionsMixin):
    """
    Provisioned employee account for Gerry's Grill SM City Lucena.
    Public registration is disabled by business rule; accounts are created by system administrators.
    """
    class Role(models.TextChoices):
        SYSTEM_ADMIN = 'SYSTEM_ADMIN', 'System Administrator'
        STORE_MANAGER = 'STORE_MANAGER', 'Store Manager'
        STAFF = 'STAFF', 'Staff'

    account_id = models.CharField(
        max_length=30,
        unique=True,
        validators=[account_id_validator],
        help_text='Developer-provisioned employee Account ID (e.g., MGR-LUC-001 or STF-LUC-001).'
    )
    full_name = models.CharField(max_length=120)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.STAFF)
    job_position = models.CharField(
        max_length=80,
        default='Kitchen Staff',
        help_text='Displayed for identification only (e.g., Store Manager, Kitchen Staff, Bar Staff).'
    )
    avatar = models.ImageField(
        upload_to='avatars/',
        null=True,
        blank=True,
        help_text='Square profile photo, validated and re-encoded by the server.'
    )
    branch_name = models.CharField(max_length=100, default='SM City Lucena', editable=False)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(
        default=False,
        help_text='Allows access to the restricted developer Django Admin portal only.'
    )
    date_joined = models.DateTimeField(default=timezone.now)

    objects = AccountUserManager()

    USERNAME_FIELD = 'account_id'
    REQUIRED_FIELDS = ['full_name']

    class Meta:
        ordering = ['role', 'account_id']
        verbose_name = 'Provisioned Account'
        verbose_name_plural = 'Provisioned Accounts'

    def __str__(self):
        return f"{self.account_id} — {self.full_name} ({self.get_role_display()})"

    def save(self, *args, **kwargs):
        if self.account_id:
            self.account_id = self.account_id.strip().upper()
        self.branch_name = 'SM City Lucena'
        # Business Rule 2: Branch Store Manager and Staff accounts do not manage user accounts
        # in the developer admin portal unless explicitly provisioned as a system superuser.
        if not self.is_superuser:
            self.is_staff = False
        super().save(*args, **kwargs)

    @property
    def avatar_url(self) -> str:
        """
        URL of the stored profile picture, or '' when the account has none.
        Checks the file really exists, so a deleted or unreadable file always falls back
        to the default avatar instead of rendering a broken image.
        """
        if not self.avatar:
            return ''
        try:
            if not self.avatar.storage.exists(self.avatar.name):
                return ''
        except Exception:
            return ''
        return f"{reverse('accounts:avatar_file')}?v={os.path.basename(self.avatar.name)}"

    @property
    def is_system_admin(self) -> bool:
        return self.role == self.Role.SYSTEM_ADMIN or self.is_superuser

    @property
    def is_store_manager(self) -> bool:
        return self.role == self.Role.STORE_MANAGER

    @property
    def is_branch_staff(self) -> bool:
        return self.role == self.Role.STAFF

    @property
    def allowed_capabilities(self) -> frozenset:
        return ROLE_CAPABILITIES.get(self.role, frozenset())

    def has_capability(self, capability: str) -> bool:
        if not self.is_active or self.branch_name != 'SM City Lucena':
            return False
        return capability in self.allowed_capabilities


class LoginAttemptTracker(models.Model):
    """Tracks failed login attempts per Account ID and IP address for brute-force protection."""
    identifier = models.CharField(max_length=120, unique=True, db_index=True)
    failed_attempts = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    last_attempt_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Login Attempt Tracker'
        verbose_name_plural = 'Login Attempt Trackers'

    def is_locked(self) -> bool:
        if self.locked_until and timezone.now() < self.locked_until:
            return True
        return False


class SecurityAuditLog(models.Model):
    """Immutable security log for authentication and authorization events."""
    class EventType(models.TextChoices):
        ACCOUNT_PROVISIONED = 'ACCOUNT_PROVISIONED', 'Account Provisioned / Updated'
        LOGIN_SUCCESS = 'LOGIN_SUCCESS', 'Login Success'
        LOGIN_FAILED = 'LOGIN_FAILED', 'Login Failed'
        LOGIN_LOCKED = 'LOGIN_LOCKED', 'Account/IP Lockout'
        ACCOUNT_UNLOCKED = 'ACCOUNT_UNLOCKED', 'Account Lockout Cleared'
        LOGOUT = 'LOGOUT', 'Logout'
        SESSION_TIMEOUT = 'SESSION_TIMEOUT', 'Session Idle Timeout'
        SESSION_REVOKED = 'SESSION_REVOKED', 'Session Revoked (Authorization Changed)'
        ACCESS_DENIED = 'ACCESS_DENIED', 'Unauthorized Access Attempt (403)'
        REGISTRATION_BLOCKED = 'REGISTRATION_BLOCKED', 'Blocked Self-Registration Attempt'
        PASSWORD_RESET = 'PASSWORD_RESET', 'Password Reset by Administrator'
        AVATAR_UPDATED = 'AVATAR_UPDATED', 'Profile Picture Updated'
        AVATAR_REMOVED = 'AVATAR_REMOVED', 'Profile Picture Removed'

    event_type = models.CharField(max_length=30, choices=EventType.choices)
    account_id_attempted = models.CharField(max_length=40, blank=True)
    user = models.ForeignKey(
        AccountUser, null=True, blank=True, on_delete=models.SET_NULL, related_name='security_logs'
    )
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    detail = models.CharField(max_length=255, blank=True)
    # Snapshots captured when the event happens, so filtering by role/position stays
    # historically accurate even after an account is re-roled or renamed.
    actor_role = models.CharField(max_length=20, blank=True)
    actor_job_position = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Security Audit Log'
        verbose_name_plural = 'Security Audit Logs'

    def save(self, *args, **kwargs):
        if self._state.adding and self.user_id:
            if not self.actor_role:
                self.actor_role = self.user.role
            if not self.actor_job_position:
                self.actor_job_position = self.user.job_position
        super().save(*args, **kwargs)

    def __str__(self):
        return f"[{self.created_at:%Y-%m-%d %H:%M}] {self.event_type} ({self.account_id_attempted})"

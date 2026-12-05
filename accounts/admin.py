from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import AccountUser, LoginAttemptTracker, SecurityAuditLog


@admin.register(AccountUser)
class AccountUserAdmin(UserAdmin):
    model = AccountUser
    list_display = ('account_id', 'full_name', 'role', 'job_position', 'branch_name', 'is_active', 'is_superuser', 'last_login')
    list_filter = ('role', 'is_active', 'is_superuser', 'branch_name')
    search_fields = ('account_id', 'full_name', 'job_position')
    ordering = ('role', 'account_id')
    readonly_fields = ('branch_name', 'date_joined', 'last_login')

    fieldsets = (
        ('Provisioned Credentials', {'fields': ('account_id', 'password')}),
        ('Employee Identity & Role', {'fields': ('full_name', 'role', 'job_position', 'branch_name')}),
        ('System Developer Admin Access', {'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')}),
        ('Timestamps', {'fields': ('last_login', 'date_joined')}),
    )
    add_fieldsets = (
        ('Create Provisioned Branch Account', {
            'classes': ('wide',),
            'fields': ('account_id', 'full_name', 'role', 'job_position', 'password1', 'password2', 'is_active', 'is_superuser'),
        }),
    )


@admin.register(SecurityAuditLog)
class SecurityAuditLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'event_type', 'account_id_attempted', 'ip_address', 'detail')
    list_filter = ('event_type', 'created_at')
    search_fields = ('account_id_attempted', 'ip_address', 'detail')
    readonly_fields = ('created_at', 'event_type', 'account_id_attempted', 'user', 'ip_address', 'user_agent', 'detail')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(LoginAttemptTracker)
class LoginAttemptTrackerAdmin(admin.ModelAdmin):
    list_display = ('identifier', 'failed_attempts', 'locked_until', 'last_attempt_at')
    search_fields = ('identifier',)

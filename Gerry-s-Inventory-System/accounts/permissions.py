"""
Role-Based Access Control (RBAC) policy and Django Group/Permission synchronization
for Gerry's Grill — SM City Lucena Inventory System.

Implements:
- Business Rule 1: Authorized User Access (Store Manager vs Staff separation)
- Business Rule 2: Account Provisioning (Branch roles excluded from developer admin portal)
- Business Rule 3: Staff Job Positions (Kitchen Staff, Bar Staff, etc. share identical Staff permissions)
- Business Rule 13: Recipe Management (Store Manager exclusive)
- Business Rule 14: Inventory Management Permissions (Store Manager exclusive add/edit/delete)
- Business Rule 15: Branch-Specific Inventory (SM City Lucena exclusive)
"""
from django.contrib.auth.models import Group, Permission
from django.db.utils import OperationalError, ProgrammingError

ROLE_GROUP_NAMES = {
    'STORE_MANAGER': 'Store Manager',
    'STAFF': 'Branch Staff',
    'SYSTEM_ADMIN': 'System Administrator',
}

# Capability-level authorization matrix enforced by decorators and templates
ROLE_CAPABILITIES = {
    'STORE_MANAGER': frozenset({
        'view_dashboard',
        'view_cost_analytics',
        'view_inventory',
        'add_ingredient',
        'change_ingredient',
        'delete_ingredient',
        'calculate_orders',
        'deduct_stock',
        'reverse_deduction',
        'view_recipes',
        'change_recipe',
        'view_transactions',
        'view_security_audit',
    }),
    'STAFF': frozenset({
        'view_dashboard',
        'view_inventory',
        'calculate_orders',
        'deduct_stock',
        'reverse_deduction',
        'view_recipes',
        'view_transactions',
    }),
    # System administrators provision accounts and oversee branch analytics. They are
    # granted the branch read/reporting capabilities plus account management, while
    # inventory/recipe editing stays with the Store Manager role decorators.
    'SYSTEM_ADMIN': frozenset({
        'view_dashboard',
        'view_system_analytics',
        'manage_accounts',
        'view_cost_analytics',
        'view_inventory',
        'calculate_orders',
        'deduct_stock',
        'reverse_deduction',
        'view_recipes',
        'view_transactions',
        'view_security_audit',
    }),
}

# Django model permission codenames mapped to each branch role group
ROLE_DJANGO_PERMISSIONS = {
    'STORE_MANAGER': [
        ('inventory', 'view_department'),
        ('inventory', 'view_ingredient'),
        ('inventory', 'add_ingredient'),
        ('inventory', 'change_ingredient'),
        ('inventory', 'delete_ingredient'),
        ('inventory', 'view_menucategory'),
        ('inventory', 'view_dish'),
        ('inventory', 'view_recipeingredient'),
        ('inventory', 'add_recipeingredient'),
        ('inventory', 'change_recipeingredient'),
        ('inventory', 'delete_recipeingredient'),
        ('inventory', 'view_deductiontransaction'),
        ('inventory', 'add_deductiontransaction'),
        ('inventory', 'change_deductiontransaction'),
        ('inventory', 'view_deductionitem'),
        ('inventory', 'view_inventoryauditlog'),
        ('accounts', 'view_securityauditlog'),
    ],
    'SYSTEM_ADMIN': [
        ('inventory', 'view_department'),
        ('inventory', 'view_ingredient'),
        ('inventory', 'view_menucategory'),
        ('inventory', 'view_dish'),
        ('inventory', 'view_recipeingredient'),
        ('inventory', 'view_deductiontransaction'),
        ('inventory', 'view_deductionitem'),
        ('inventory', 'view_inventoryauditlog'),
        ('accounts', 'view_accountuser'),
        ('accounts', 'add_accountuser'),
        ('accounts', 'change_accountuser'),
        ('accounts', 'view_securityauditlog'),
    ],
    'STAFF': [
        ('inventory', 'view_department'),
        ('inventory', 'view_ingredient'),
        ('inventory', 'view_menucategory'),
        ('inventory', 'view_dish'),
        ('inventory', 'view_recipeingredient'),
        ('inventory', 'view_deductiontransaction'),
        ('inventory', 'add_deductiontransaction'),
        ('inventory', 'change_deductiontransaction'),
        ('inventory', 'view_deductionitem'),
        ('inventory', 'view_inventoryauditlog'),
    ],
}

# Structured matrix for Store Manager visibility on the Audit & Permissions view
RBAC_POLICY_SUMMARY = [
    {
        'feature': 'Workspace Dashboard & Stock Alerts',
        'manager': 'Full Analytics, Valuations & Alerts',
        'staff': 'Prep Monitor, Valuations & Alerts',
    },
    {
        'feature': 'View & Filter Branch Inventory',
        'manager': 'Allowed',
        'staff': 'Allowed (Read-Only)',
    },
    {
        'feature': 'Add / Edit / Delete Inventory Items',
        'manager': 'Allowed (Server-Enforced)',
        'staff': 'Denied (HTTP 403 + Audit Logged)',
    },
    {
        'feature': 'Dish Orders & Ingredient Calculator',
        'manager': 'Allowed',
        'staff': 'Allowed',
    },
    {
        'feature': 'Confirm Stock Deduction & One-Time Reversal',
        'manager': 'Allowed (Atomic + Reason Required)',
        'staff': 'Allowed (Atomic + Reason Required)',
    },
    {
        'feature': 'View Menu & Disclosed Recipes',
        'manager': 'Allowed',
        'staff': 'Allowed (Manager Controlled)',
    },
    {
        'feature': 'Edit Disclosed Dish Recipes',
        'manager': 'Allowed (Server-Enforced)',
        'staff': 'Denied (HTTP 403 + Audit Logged)',
    },
    {
        'feature': 'Security Access Log & Account Provisioning',
        'manager': 'View Access Log (No Account Provisioning)',
        'staff': 'Denied (System Administrator only)',
    },
]


def sync_role_groups_and_permissions():
    """
    Creates or updates the Store Manager, Branch Staff and System Administrator
    Django Groups with their exact model permission sets.
    """
    try:
        groups = {}
        for role_key, group_name in ROLE_GROUP_NAMES.items():
            group, _ = Group.objects.get_or_create(name=group_name)
            perm_specs = ROLE_DJANGO_PERMISSIONS.get(role_key, [])
            perms = []
            for app_label, codename in perm_specs:
                perm = Permission.objects.filter(
                    content_type__app_label=app_label,
                    codename=codename,
                ).first()
                if perm is not None:
                    perms.append(perm)
            group.permissions.set(perms)
            groups[role_key] = group
        return groups
    except (OperationalError, ProgrammingError):
        # Database tables may not exist yet before initial migrate
        return {}


def sync_user_role_permissions(user):
    """
    Synchronizes an AccountUser's Django Group membership with their assigned role.
    All Staff job positions (Kitchen Staff, Bar Staff, etc.) receive the exact same
    'Branch Staff' permissions per Business Rule 3.
    """
    if not user or not user.pk:
        return
    try:
        groups = sync_role_groups_and_permissions()
        target_group = groups.get(user.role)
        managed_group_ids = [g.id for g in groups.values()]
        if managed_group_ids:
            user.groups.remove(*managed_group_ids)
        if target_group is not None:
            user.groups.add(target_group)
    except (OperationalError, ProgrammingError):
        pass

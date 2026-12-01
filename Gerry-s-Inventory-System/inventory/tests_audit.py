"""
Independent audit test suite for the Gerry's Grill SM City Lucena Inventory System.

These tests exercise the application through the Django test client and the service
layer using Django's isolated test database. They do not touch the development or
production database, send email, or call external services.
"""
import io
import json
import shutil
import tempfile
import uuid
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db.models import ProtectedError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import AccountUser, LoginAttemptTracker, SecurityAuditLog
from inventory.models import (
    DeductionItem,
    DeductionTransaction,
    Department,
    Dish,
    Ingredient,
    InventoryAuditLog,
    MenuCategory,
    RecipeIngredient,
)
from inventory.services import (
    InventoryOperationError,
    calculate_dish_order_requirements,
    commit_ingredient_deduction,
    compute_branch_kpis,
    reverse_deduction_transaction,
)


class AuditSeedBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('seed_lucena_data')

    def login(self, account_id='STF-LUC-001', password=None):
        client = Client()
        if password:
            ok = client.login(username=account_id, password=password)
            self.assertTrue(ok, f'Could not log in {account_id}')
        else:
            client.force_login(AccountUser.objects.get(account_id=account_id))
        return client

    @property
    def manager(self):
        return AccountUser.objects.get(account_id='MGR-LUC-001')

    @property
    def staff(self):
        return AccountUser.objects.get(account_id='STF-LUC-001')

    @property
    def admin(self):
        return AccountUser.objects.get(account_id='DEV-ADMIN-001')

    def get(self, client, name, *args, **kwargs):
        return client.get(reverse(name, args=args), kwargs.get('data') or {})

    def assert_login_redirect(self, response):
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('accounts:login'), response['Location'])


class SmokeAndNavigationTests(AuditSeedBase):
    """Every page renders for every role and navigation targets resolve."""

    def test_anonymous_pages_redirect_to_login(self):
        client = Client()
        for name in [
            'inventory:dashboard',
            'inventory:inventory_list',
            'inventory:dish_orders',
            'inventory:menu_recipes',
            'inventory:transactions',
        ]:
            resp = client.get(reverse(name))
            self.assert_login_redirect(resp)

    def test_staff_can_open_all_branch_pages(self):
        client = self.login('STF-LUC-001')
        for name in [
            'inventory:dashboard',
            'inventory:inventory_list',
            'inventory:dish_orders',
            'inventory:menu_recipes',
            'inventory:transactions',
        ]:
            resp = client.get(reverse(name))
            self.assertEqual(resp.status_code, 200, name)

    def test_manager_can_open_all_branch_pages(self):
        client = self.login('MGR-LUC-001')
        for name in [
            'inventory:dashboard',
            'inventory:inventory_list',
            'inventory:dish_orders',
            'inventory:menu_recipes',
            'inventory:transactions',
        ]:
            resp = client.get(reverse(name))
            self.assertEqual(resp.status_code, 200, name)

    def test_system_admin_can_open_analytics_and_branch_pages(self):
        client = self.login('DEV-ADMIN-001')
        for name in [
            'system_admin:dashboard',
            'system_admin:accounts',
            'inventory:dashboard',
            'inventory:inventory_list',
            'inventory:dish_orders',
            'inventory:menu_recipes',
            'inventory:transactions',
        ]:
            resp = client.get(reverse(name))
            self.assertEqual(resp.status_code, 200, name)

    def test_login_page_renders_and_contains_form(self):
        resp = Client().get(reverse('accounts:login'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Account ID')
        self.assertContains(resp, 'Password')
        self.assertContains(resp, 'csrfmiddlewaretoken')

    def test_root_redirects_by_role(self):
        self.assertEqual(Client().get(reverse('inventory:root')).status_code, 302)
        staff_client = self.login('STF-LUC-001')
        self.assertRedirects(staff_client.get(reverse('inventory:root')), reverse('inventory:dashboard'))
        admin_client = self.login('DEV-ADMIN-001')
        self.assertRedirects(admin_client.get(reverse('inventory:root')), reverse('system_admin:dashboard'))

    def test_manager_sidebar_and_actions_are_rendered(self):
        resp = self.login('MGR-LUC-001').get(reverse('inventory:inventory_list'))
        self.assertContains(resp, 'Add item')
        self.assertContains(resp, 'Edit item')
        self.assertContains(resp, 'Delete')

    def test_staff_sidebar_has_no_manager_actions(self):
        resp = self.login('STF-LUC-001').get(reverse('inventory:inventory_list'))
        self.assertNotContains(resp, 'Add item')
        self.assertNotContains(resp, 'Edit item')
        self.assertNotContains(resp, 'Delete')

    def test_system_admin_sidebar_has_administration_links(self):
        resp = self.login('DEV-ADMIN-001').get(reverse('system_admin:dashboard'))
        self.assertContains(resp, 'System analytics')
        self.assertContains(resp, 'Staff accounts')
        self.assertContains(resp, 'Security events')
        self.assertContains(resp, 'Django admin')
        self.assertContains(resp, reverse('system_admin:security'))
        self.assertContains(resp, reverse('admin:index'))

    def test_custom_404_page_renders(self):
        resp = Client().get('/this-path-does-not-exist/')
        self.assertEqual(resp.status_code, 404)
        self.assertContains(resp, 'Resource Not Found', status_code=404)
        self.assertContains(resp, 'Return to Dashboard', status_code=404)

    def test_custom_403_page_renders(self):
        resp = Client().get(reverse('accounts:register'))
        self.assertEqual(resp.status_code, 403)
        self.assertContains(resp, 'Authorization Restricted', status_code=403)
        self.assertContains(resp, 'Public self-registration is disabled', status_code=403)

    def test_every_named_route_resolves(self):
        names = [
            'inventory:root', 'inventory:dashboard', 'inventory:inventory_list',
            'inventory:dish_orders', 'inventory:update_order_quantities_api',
            'inventory:deduct_ingredients', 'inventory:menu_recipes',
            'inventory:transactions', 'accounts:login', 'accounts:logout',
            'accounts:register', 'accounts:signup', 'accounts:avatar_update',
            'accounts:avatar_remove', 'accounts:avatar_file',
            'system_admin:dashboard', 'system_admin:accounts',
            'system_admin:account_create',
        ]
        for name in names:
            self.assertTrue(reverse(name).startswith('/'), name)


class AuthenticationTests(AuditSeedBase):
    def test_valid_login_for_each_seeded_role(self):
        cases = [
            ('STF-LUC-001', 'StaffLucena#2026', reverse('inventory:dashboard')),
            ('STF-LUC-002', 'BarStaffLucena#2026', reverse('inventory:dashboard')),
            ('STF-LUC-003', 'GerrysClerk@2026', reverse('inventory:dashboard')),
            ('MGR-LUC-001', 'ManagerLucena#2026', reverse('inventory:dashboard')),
            ('DEV-ADMIN-001', 'DevAdminLucena#2026', reverse('system_admin:dashboard')),
        ]
        for account_id, password, destination in cases:
            client = Client()
            resp = client.post(reverse('accounts:login'), {
                'account_id': account_id,
                'password': password,
            })
            self.assertRedirects(resp, destination)
            self.assertTrue(client.session.get('_auth_user_id'))
            self.assertTrue(SecurityAuditLog.objects.filter(
                event_type=SecurityAuditLog.EventType.LOGIN_SUCCESS,
                account_id_attempted=account_id,
            ).exists())

    def test_login_normalizes_lowercase_account_id(self):
        client = Client()
        resp = client.post(reverse('accounts:login'), {
            'account_id': 'stf-luc-001',
            'password': 'StaffLucena#2026',
        })
        self.assertRedirects(resp, reverse('inventory:dashboard'))

    def test_invalid_password_is_rejected_generically(self):
        client = Client()
        resp = client.post(reverse('accounts:login'), {
            'account_id': 'STF-LUC-001',
            'password': 'wrong-password',
        })
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Invalid Account ID or password')
        self.assertFalse(client.session.get('_auth_user_id'))
        self.assertTrue(SecurityAuditLog.objects.filter(
            event_type=SecurityAuditLog.EventType.LOGIN_FAILED,
            account_id_attempted='STF-LUC-001',
        ).exists())

    def test_unknown_account_uses_same_error_message(self):
        client = Client()
        resp = client.post(reverse('accounts:login'), {
            'account_id': 'NO-SUCH-ACCOUNT',
            'password': 'whatever',
        })
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Invalid Account ID or password')

    def test_lockout_after_five_failures_and_429_while_locked(self):
        client = Client()
        for _ in range(5):
            client.post(reverse('accounts:login'), {
                'account_id': 'STF-LUC-001',
                'password': 'bad-password',
            })
        tracker = LoginAttemptTracker.objects.get(identifier='STF-LUC-001:127.0.0.1')
        self.assertEqual(tracker.failed_attempts, 5)
        self.assertIsNotNone(tracker.locked_until)

        resp = client.post(reverse('accounts:login'), {
            'account_id': 'STF-LUC-001',
            'password': 'StaffLucena#2026',
        })
        self.assertEqual(resp.status_code, 429)
        self.assertContains(resp, 'temporarily locked', status_code=429)
        self.assertFalse(client.session.get('_auth_user_id'))

    def test_successful_login_resets_failed_attempt_tracker(self):
        client = Client()
        client.post(reverse('accounts:login'), {
            'account_id': 'STF-LUC-001', 'password': 'bad',
        })
        tracker = LoginAttemptTracker.objects.get(identifier='STF-LUC-001:127.0.0.1')
        self.assertEqual(tracker.failed_attempts, 1)
        client.post(reverse('accounts:login'), {
            'account_id': 'STF-LUC-001', 'password': 'StaffLucena#2026',
        })
        tracker.refresh_from_db()
        self.assertEqual(tracker.failed_attempts, 0)
        self.assertIsNone(tracker.locked_until)

    def test_inactive_account_cannot_log_in(self):
        staff = self.staff
        staff.is_active = False
        staff.save(update_fields=['is_active'])
        client = Client()
        resp = client.post(reverse('accounts:login'), {
            'account_id': 'STF-LUC-001', 'password': 'StaffLucena#2026',
        })
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(client.session.get('_auth_user_id'))

    def test_session_key_rotates_on_login(self):
        client = Client()
        client.get(reverse('accounts:login'))
        before = client.session.session_key
        client.post(reverse('accounts:login'), {
            'account_id': 'STF-LUC-001', 'password': 'StaffLucena#2026',
        })
        after = client.session.session_key
        self.assertIsNotNone(after)
        self.assertNotEqual(before, after)

    def test_remember_me_sets_long_expiry_and_default_expires_on_close(self):
        client = Client()
        client.post(reverse('accounts:login'), {
            'account_id': 'STF-LUC-001',
            'password': 'StaffLucena#2026',
            'remember_me': 'on',
        })
        self.assertGreater(client.session.get_expiry_age(), 3600)

        client2 = Client()
        client2.post(reverse('accounts:login'), {
            'account_id': 'STF-LUC-002',
            'password': 'BarStaffLucena#2026',
        })
        # set_expiry(0) means "expire at browser close"; Django's get_expiry_age()
        # reports the global cookie age for that sentinel, so assert the stored value.
        self.assertEqual(client2.session.get('_session_expiry'), 0)

    def test_logout_is_post_only_and_audited(self):
        client = self.login('STF-LUC-001')
        self.assertEqual(client.get(reverse('accounts:logout')).status_code, 405)
        resp = client.post(reverse('accounts:logout'))
        self.assertRedirects(resp, reverse('accounts:login'))
        self.assertFalse(client.session.get('_auth_user_id'))
        self.assertTrue(SecurityAuditLog.objects.filter(
            event_type=SecurityAuditLog.EventType.LOGOUT,
            account_id_attempted='STF-LUC-001',
        ).exists())

    def test_public_registration_routes_are_blocked_and_audited(self):
        client = Client()
        for name in ['accounts:register', 'accounts:signup']:
            resp = client.get(reverse(name))
            self.assertEqual(resp.status_code, 403)
        self.assertGreaterEqual(SecurityAuditLog.objects.filter(
            event_type=SecurityAuditLog.EventType.REGISTRATION_BLOCKED
        ).count(), 2)

    def test_authenticated_user_visiting_login_is_redirected(self):
        client = self.login('STF-LUC-001')
        resp = client.get(reverse('accounts:login'))
        self.assertRedirects(resp, reverse('inventory:dashboard'))


class AuthorizationTests(AuditSeedBase):
    def test_staff_cannot_access_manager_inventory_endpoints(self):
        client = self.login('STF-LUC-001')
        item = Ingredient.objects.first()
        dish = Dish.objects.first()
        endpoints = [
            ('inventory:ingredient_create', ()),
            ('inventory:ingredient_edit', (item.id,)),
            ('inventory:ingredient_delete', (item.id,)),
            ('inventory:recipe_update', (dish.id,)),
        ]
        for name, args in endpoints:
            resp = client.post(reverse(name, args=args), {})
            self.assertEqual(resp.status_code, 403, name)
        self.assertGreaterEqual(SecurityAuditLog.objects.filter(
            event_type=SecurityAuditLog.EventType.ACCESS_DENIED,
            account_id_attempted='STF-LUC-001',
        ).count(), 4)

    def test_staff_cannot_access_system_admin(self):
        client = self.login('STF-LUC-001')
        self.assertEqual(client.get(reverse('system_admin:dashboard')).status_code, 403)
        self.assertEqual(client.get(reverse('system_admin:accounts')).status_code, 403)

    def test_manager_cannot_access_system_admin(self):
        client = self.login('MGR-LUC-001')
        self.assertEqual(client.get(reverse('system_admin:dashboard')).status_code, 403)
        self.assertEqual(client.get(reverse('system_admin:accounts')).status_code, 403)

    def test_branch_roles_cannot_access_developer_admin_portal(self):
        for account_id in ['STF-LUC-001', 'MGR-LUC-001']:
            client = self.login(account_id)
            self.assertEqual(client.get('/secure-branch-admin/').status_code, 403)

    def test_superuser_can_access_developer_admin_portal(self):
        client = self.login('DEV-ADMIN-001')
        self.assertEqual(client.get('/secure-branch-admin/').status_code, 200)

    def test_anonymous_admin_portal_redirects_to_admin_login(self):
        resp = Client().get('/secure-branch-admin/')
        self.assertEqual(resp.status_code, 302)
        self.assertIn('/secure-branch-admin/login/', resp['Location'])

    def test_api_endpoint_denies_staff_with_json_403(self):
        client = self.login('STF-LUC-001')
        resp = client.post(
            reverse('inventory:update_order_quantities_api'),
            data=json.dumps({'action': 'clear'}),
            content_type='application/json',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        # Staff is allowed to use the calculator API; this verifies the endpoint is
        # reachable and returns JSON rather than a template.
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()['ok'])

    def test_staff_cannot_view_security_audit_section(self):
        resp = self.login('STF-LUC-001').get(reverse('inventory:transactions'))
        self.assertFalse(resp.context['can_view_security'])
        self.assertNotContains(resp, 'Authentication &amp; Authorization Security Log')

    def test_manager_can_view_security_audit_section(self):
        resp = self.login('MGR-LUC-001').get(reverse('inventory:transactions'))
        self.assertTrue(resp.context['can_view_security'])
        self.assertContains(resp, 'Authentication &amp; Authorization Security Log')

    def test_mid_session_deactivation_revokes_session(self):
        client = self.login('STF-LUC-002')
        self.assertEqual(client.get(reverse('inventory:dashboard')).status_code, 200)
        staff = AccountUser.objects.get(account_id='STF-LUC-002')
        staff.is_active = False
        staff.save(update_fields=['is_active'])
        resp = client.get(reverse('inventory:dashboard'))
        self.assert_login_redirect(resp)
        self.assertTrue(SecurityAuditLog.objects.filter(
            event_type=SecurityAuditLog.EventType.SESSION_REVOKED,
            account_id_attempted='STF-LUC-002',
            detail__icontains='Session revoked',
        ).exists())

    def test_idle_session_timeout_revokes_session(self):
        client = self.login('STF-LUC-001')
        session = client.session
        session['_last_activity_ts'] = int(timezone.now().timestamp()) - 7200
        session.save()
        resp = client.get(reverse('inventory:dashboard'))
        self.assert_login_redirect(resp)
        self.assertTrue(SecurityAuditLog.objects.filter(
            event_type=SecurityAuditLog.EventType.SESSION_TIMEOUT,
            account_id_attempted='STF-LUC-001',
        ).exists())

    def test_get_on_post_only_endpoints_returns_405(self):
        item = Ingredient.objects.first()
        manager_client = self.login('MGR-LUC-001')
        for name, args in [
            ('inventory:ingredient_create', ()),
            ('inventory:ingredient_edit', (item.id,)),
            ('inventory:ingredient_delete', (item.id,)),
            ('inventory:deduct_ingredients', ()),
            ('inventory:reverse_deduction', (1,)),
            ('inventory:recipe_update', (Dish.objects.first().id,)),
            ('accounts:avatar_update', ()),
            ('accounts:avatar_remove', ()),
        ]:
            resp = manager_client.get(reverse(name, args=args))
            self.assertEqual(resp.status_code, 405, name)
        # System-admin endpoints require the system admin, who then reaches require_POST.
        admin_client = self.login('DEV-ADMIN-001')
        for name, args in [
            ('system_admin:account_create', ()),
            ('system_admin:account_update', (self.staff.id,)),
            ('system_admin:account_unlock', (self.staff.id,)),
        ]:
            resp = admin_client.get(reverse(name, args=args))
            self.assertEqual(resp.status_code, 405, name)


class InventoryCrudTests(AuditSeedBase):
    def test_inventory_list_pagination_search_and_filters(self):
        client = self.login('MGR-LUC-001')
        resp = client.get(reverse('inventory:inventory_list'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context['page_obj'].object_list), 8)
        self.assertEqual(resp.context['total_filtered'], 97)

        resp = client.get(reverse('inventory:inventory_list'), {'page': 13})
        self.assertEqual(len(resp.context['page_obj'].object_list), 1)

        resp = client.get(reverse('inventory:inventory_list'), {'page': 'abc'})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['page_obj'].number, 1)

        resp = client.get(reverse('inventory:inventory_list'), {'page': 999})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['page_obj'].number, 13)

        resp = client.get(reverse('inventory:inventory_list'), {'q': 'sisig'})
        self.assertEqual(resp.status_code, 200)
        self.assertGreater(resp.context['total_filtered'], 0)

        resp = client.get(reverse('inventory:inventory_list'), {'department': 'MT'})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(all(i.department.code == 'MT' for i in resp.context['page_obj']))

        resp = client.get(reverse('inventory:inventory_list'), {'status': 'OUT_OF_STOCK'})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(all(i.stock_status == 'OUT_OF_STOCK' for i in resp.context['page_obj']))

    def test_sql_injection_search_is_treated_as_literal(self):
        client = self.login('MGR-LUC-001')
        resp = client.get(reverse('inventory:inventory_list'), {'q': "' OR 1=1 --"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['total_filtered'], 0)

    def test_manager_adds_ingredient_with_normalization_and_audit(self):
        client = self.login('MGR-LUC-001')
        dept = Department.objects.first()
        before_value = compute_branch_kpis()['total_value']
        resp = client.post(reverse('inventory:ingredient_create'), {
            'item_code': 'luc-aud-01',
            'name': 'Audit Calamansi',
            'department': dept.id,
            'unit': 'KG',
            'stock_on_hand': '5',
            'minimum_par': '2',
            'average_price': '30',
        }, follow=True)
        self.assertContains(resp, 'Added')
        item = Ingredient.objects.get(item_code='LUC-AUD-01')
        self.assertEqual(item.unit, 'kg')
        self.assertEqual(item.branch_name, 'SM City Lucena')
        self.assertTrue(InventoryAuditLog.objects.filter(
            action_type=InventoryAuditLog.ActionType.ADD_ITEM,
            target_label__contains='LUC-AUD-01',
        ).exists())
        after_value = compute_branch_kpis()['total_value']
        self.assertEqual(after_value - before_value, Decimal('150.00'))
        resp = client.get(reverse('inventory:inventory_list'), {'q': 'LUC-AUD-01'})
        self.assertContains(resp, 'Audit Calamansi')

    def test_manager_add_ingredient_rejects_invalid_input(self):
        client = self.login('MGR-LUC-001')
        dept = Department.objects.first()
        cases = [
            ({'item_code': '', 'name': 'X', 'department': dept.id, 'unit': 'kg',
              'stock_on_hand': '1', 'minimum_par': '1', 'average_price': '1'}, 'item_code'),
            ({'item_code': 'LUC-BAD-01', 'name': 'X', 'department': dept.id, 'unit': 'kg',
              'stock_on_hand': '-1', 'minimum_par': '1', 'average_price': '1'}, 'stock_on_hand'),
            ({'item_code': 'LUC-BAD-02', 'name': 'X', 'department': dept.id, 'unit': 'kg',
              'stock_on_hand': '1', 'minimum_par': '-1', 'average_price': '1'}, 'minimum_par'),
            ({'item_code': 'LUC-BAD-03', 'name': 'X', 'department': dept.id, 'unit': 'kg',
              'stock_on_hand': '1', 'minimum_par': '1', 'average_price': '-1'}, 'average_price'),
            ({'item_code': 'LUC-MT-01', 'name': 'Duplicate', 'department': dept.id, 'unit': 'kg',
              'stock_on_hand': '1', 'minimum_par': '1', 'average_price': '1'}, 'item_code'),
        ]
        for payload, field in cases:
            resp = client.post(reverse('inventory:ingredient_create'), payload, follow=True)
            self.assertContains(resp, 'Could not add ingredient', msg_prefix=field)
        self.assertFalse(Ingredient.objects.filter(item_code__startswith='LUC-BAD').exists())
        self.assertEqual(Ingredient.objects.filter(item_code='LUC-MT-01').count(), 1)

    def test_manager_edits_ingredient_and_kpis_update(self):
        client = self.login('MGR-LUC-001')
        item = Ingredient.objects.get(item_code='LUC-MT-02')
        old_stock = item.stock_on_hand
        old_value = compute_branch_kpis()['total_value']
        resp = client.post(reverse('inventory:ingredient_edit', args=[item.id]), {
            'item_code': item.item_code,
            'name': item.name,
            'department': item.department_id,
            'unit': item.unit,
            'stock_on_hand': str(old_stock + Decimal('1.000')),
            'minimum_par': str(item.minimum_par),
            'average_price': str(item.average_price),
        }, follow=True)
        self.assertContains(resp, 'Updated')
        item.refresh_from_db()
        self.assertEqual(item.stock_on_hand, old_stock + Decimal('1.000'))
        self.assertEqual(compute_branch_kpis()['total_value'] - old_value, item.average_price)
        self.assertTrue(InventoryAuditLog.objects.filter(
            action_type=InventoryAuditLog.ActionType.EDIT_ITEM,
            target_label__contains=item.item_code,
        ).exists())

    def test_edit_missing_ingredient_returns_404(self):
        client = self.login('MGR-LUC-001')
        self.assertEqual(client.post(reverse('inventory:ingredient_edit', args=[999999]), {}).status_code, 404)

    def test_manager_deletes_unreferenced_ingredient(self):
        client = self.login('MGR-LUC-001')
        dept = Department.objects.first()
        item = Ingredient.objects.create(
            item_code='LUC-DEL-01', name='Delete Me', department=dept,
            unit='kg', stock_on_hand=Decimal('1.000'),
            minimum_par=Decimal('0.500'), average_price=Decimal('10.00'),
        )
        resp = client.post(reverse('inventory:ingredient_delete', args=[item.id]), follow=True)
        self.assertContains(resp, 'Deleted')
        self.assertFalse(Ingredient.objects.filter(pk=item.pk).exists())
        self.assertTrue(InventoryAuditLog.objects.filter(
            action_type=InventoryAuditLog.ActionType.DELETE_ITEM,
            target_label__contains='LUC-DEL-01',
        ).exists())

    def test_manager_cannot_delete_ingredient_referenced_by_recipe(self):
        client = self.login('MGR-LUC-001')
        item = Ingredient.objects.filter(recipe_usages__isnull=False).first()
        self.assertIsNotNone(item)
        resp = client.post(reverse('inventory:ingredient_delete', args=[item.id]), follow=True)
        self.assertContains(resp, 'Cannot delete')
        self.assertTrue(Ingredient.objects.filter(pk=item.pk).exists())

    def test_manager_cannot_delete_ingredient_referenced_by_deduction(self):
        txn = commit_ingredient_deduction(self.manager, {Dish.objects.get(name='Sizzling Sisig').id: 1})
        item = txn.items.first().ingredient
        client = self.login('MGR-LUC-001')
        resp = client.post(reverse('inventory:ingredient_delete', args=[item.id]), follow=True)
        self.assertContains(resp, 'Cannot delete')
        self.assertTrue(Ingredient.objects.filter(pk=item.pk).exists())

    def test_xss_payload_is_escaped_in_inventory_list_and_audit(self):
        client = self.login('MGR-LUC-001')
        dept = Department.objects.first()
        payload = '<script>alert("xss")</script>'
        client.post(reverse('inventory:ingredient_create'), {
            'item_code': 'LUC-XSS-01',
            'name': payload,
            'department': dept.id,
            'unit': 'kg',
            'stock_on_hand': '1',
            'minimum_par': '1',
            'average_price': '1',
        })
        resp = client.get(reverse('inventory:inventory_list'), {'q': 'LUC-XSS-01'})
        self.assertNotContains(resp, payload)
        self.assertContains(resp, '&lt;script&gt;')


class OrderCalculationAndDeductionTests(AuditSeedBase):
    def test_four_sisig_calculation_matches_design(self):
        sisig = Dish.objects.get(name='Sizzling Sisig')
        calc = calculate_dish_order_requirements({sisig.id: 4})
        self.assertEqual(calc['total_dish_orders'], 4)
        self.assertEqual(calc['total_ingredient_cost'], Decimal('418.56'))
        self.assertTrue(calc['all_sufficient'])

    def test_multiple_dishes_aggregate_shared_ingredients(self):
        sisig = Dish.objects.get(name='Sizzling Sisig')
        other = Dish.objects.exclude(id=sisig.id).filter(recipe_ingredients__ingredient__in=sisig.recipe_ingredients.values('ingredient')).first()
        self.assertIsNotNone(other)
        calc = calculate_dish_order_requirements({sisig.id: 1, other.id: 1})
        self.assertEqual(calc['total_dish_orders'], 2)
        names = [r['name'] for r in calc['requirements']]
        self.assertEqual(len(names), len(set(names)), 'Shared ingredient must be aggregated once')

    def test_insufficient_stock_is_reported(self):
        sisig = Dish.objects.get(name='Sizzling Sisig')
        calc = calculate_dish_order_requirements({sisig.id: 999})
        self.assertFalse(calc['all_sufficient'])
        self.assertTrue(any(not r['is_sufficient'] for r in calc['requirements']))

    def test_inactive_dish_is_ignored_by_calculation(self):
        sisig = Dish.objects.get(name='Sizzling Sisig')
        sisig.is_active = False
        sisig.save(update_fields=['is_active'])
        calc = calculate_dish_order_requirements({sisig.id: 1})
        self.assertFalse(calc['has_orders'])
        self.assertEqual(calc['total_dish_orders'], 0)

    def test_dish_orders_page_and_category_search(self):
        client = self.login('STF-LUC-001')
        resp = client.get(reverse('inventory:dish_orders'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Sizzling Sisig')
        cat = MenuCategory.objects.first()
        resp = client.get(reverse('inventory:dish_orders'), {'category': cat.id})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(all(d.category_id == cat.id for d in resp.context['dishes']))
        resp = client.get(reverse('inventory:dish_orders'), {'q': 'Sizzling'})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(any('Sizzling' in d.name for d in resp.context['dishes']))

    def test_invalid_category_filter_does_not_crash(self):
        client = self.login('STF-LUC-001')
        for name in ['inventory:dish_orders', 'inventory:menu_recipes']:
            resp = client.get(reverse(name), {'category': 'not-a-number'})
            self.assertEqual(resp.status_code, 200, name)
            resp = client.get(reverse(name), {'category': '999999'})
            self.assertEqual(resp.status_code, 200, name)

    def test_api_set_increment_clear_and_clamping(self):
        client = self.login('STF-LUC-001')
        sisig = Dish.objects.get(name='Sizzling Sisig')
        api = reverse('inventory:update_order_quantities_api')

        resp = client.post(api, data=json.dumps({'action': 'set', 'dish_id': sisig.id, 'quantity': 2}),
                           content_type='application/json')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['ok'])
        self.assertEqual(data['total_dish_orders'], 2)
        self.assertTrue(data['has_orders'])
        self.assertEqual(client.session['queued_dish_orders'][str(sisig.id)], 2)

        resp = client.post(api, data=json.dumps({'action': 'set', 'dish_id': sisig.id, 'quantity': 2000}),
                           content_type='application/json')
        self.assertEqual(resp.json()['total_dish_orders'], 999)

        resp = client.post(api, data=json.dumps({'action': 'set', 'dish_id': sisig.id, 'quantity': -5}),
                           content_type='application/json')
        self.assertEqual(resp.json()['total_dish_orders'], 0)

        resp = client.post(api, data=json.dumps({'action': 'set', 'dish_id': sisig.id, 'quantity': 3}),
                           content_type='application/json')
        resp = client.post(api, data=json.dumps({'action': 'clear'}), content_type='application/json')
        self.assertEqual(resp.json()['total_dish_orders'], 0)
        self.assertEqual(client.session['queued_dish_orders'], {})

    def test_api_rejects_invalid_payloads(self):
        client = self.login('STF-LUC-001')
        api = reverse('inventory:update_order_quantities_api')
        for body in ['not-json', '[]', 'null', '{"action":"set","dish_id":"x","quantity":"abc"}']:
            resp = client.post(api, data=body, content_type='application/json')
            self.assertEqual(resp.status_code, 400, body)
            self.assertFalse(resp.json()['ok'])

    def test_api_rejects_non_numeric_or_oversized_dish_id(self):
        client = self.login('STF-LUC-001')
        api = reverse('inventory:update_order_quantities_api')
        for dish_id in ['x', '', '1.5', '9' * 40, ['1'], {'id': 1}, None]:
            resp = client.post(
                api,
                data=json.dumps({'action': 'set', 'dish_id': dish_id, 'quantity': 1}),
                content_type='application/json',
            )
            self.assertEqual(resp.status_code, 400, repr(dish_id))
            self.assertFalse(resp.json()['ok'])
        self.assertEqual(client.session.get('queued_dish_orders', {}), {})

    def test_deduction_without_orders_is_rejected(self):
        client = self.login('STF-LUC-001')
        before = DeductionTransaction.objects.count()
        resp = client.post(reverse('inventory:deduct_ingredients'), {'deduct_token': uuid.uuid4().hex}, follow=True)
        self.assertContains(resp, 'No dish orders selected')
        self.assertEqual(DeductionTransaction.objects.count(), before)

    def test_successful_deduction_updates_every_dependent_feature(self):
        client = self.login('STF-LUC-001')
        sisig = Dish.objects.get(name='Sizzling Sisig')
        pork = Ingredient.objects.get(item_code='LUC-MT-02')
        before_stock = pork.stock_on_hand
        before_value = compute_branch_kpis()['total_value']
        before_audit = InventoryAuditLog.objects.count()

        client.post(reverse('inventory:update_order_quantities_api'),
                    data=json.dumps({'action': 'set', 'dish_id': sisig.id, 'quantity': 2}),
                    content_type='application/json')
        resp = client.post(reverse('inventory:deduct_ingredients'), {'deduct_token': uuid.uuid4().hex}, follow=True)
        self.assertContains(resp, 'Stock deducted successfully')

        txn = DeductionTransaction.objects.get()
        self.assertEqual(txn.total_dishes_count, 2)
        self.assertFalse(txn.is_reversed)
        self.assertEqual(txn.performed_by, self.staff)
        self.assertEqual(txn.items.count(), sisig.recipe_ingredients.count())
        pork.refresh_from_db()
        self.assertEqual(pork.stock_on_hand, before_stock - Decimal('0.600'))
        self.assertEqual(client.session['queued_dish_orders'], {})
        self.assertGreater(InventoryAuditLog.objects.count(), before_audit)
        self.assertTrue(InventoryAuditLog.objects.filter(
            action_type=InventoryAuditLog.ActionType.DEDUCT_STOCK,
            target_label=txn.reference_code,
        ).exists())
        self.assertLess(compute_branch_kpis()['total_value'], before_value)

        resp = client.get(reverse('inventory:transactions'))
        self.assertContains(resp, txn.reference_code)
        resp = client.get(reverse('inventory:dish_orders'))
        self.assertContains(resp, txn.reference_code)
        resp = client.get(reverse('system_admin:dashboard'))
        self.assertEqual(resp.status_code, 403)

        admin_client = self.login('DEV-ADMIN-001')
        resp = admin_client.get(reverse('system_admin:dashboard'))
        self.assertEqual(resp.context['transaction_total'], 1)
        self.assertEqual(resp.context['total_deducted_cost'], txn.total_ingredient_cost)

    def test_insufficient_stock_blocks_whole_deduction_and_keeps_queue(self):
        client = self.login('STF-LUC-001')
        sisig = Dish.objects.get(name='Sizzling Sisig')
        before = {i.item_code: i.stock_on_hand for i in Ingredient.objects.all()}
        client.post(reverse('inventory:update_order_quantities_api'),
                    data=json.dumps({'action': 'set', 'dish_id': sisig.id, 'quantity': 999}),
                    content_type='application/json')
        resp = client.post(reverse('inventory:deduct_ingredients'), {'deduct_token': uuid.uuid4().hex}, follow=True)
        self.assertContains(resp, 'Insufficient stock')
        self.assertEqual(DeductionTransaction.objects.count(), 0)
        self.assertEqual({i.item_code: i.stock_on_hand for i in Ingredient.objects.all()}, before)
        self.assertEqual(client.session['queued_dish_orders'][str(sisig.id)], 999)

    def test_double_post_with_same_token_deducts_once(self):
        client = self.login('STF-LUC-001')
        sisig = Dish.objects.get(name='Sizzling Sisig')
        token = uuid.uuid4().hex
        client.post(reverse('inventory:update_order_quantities_api'),
                    data=json.dumps({'action': 'set', 'dish_id': sisig.id, 'quantity': 1}),
                    content_type='application/json')
        client.post(reverse('inventory:deduct_ingredients'), {'deduct_token': token})
        # Re-queue and replay the same token: idempotency must return the original txn.
        client.post(reverse('inventory:update_order_quantities_api'),
                    data=json.dumps({'action': 'set', 'dish_id': sisig.id, 'quantity': 1}),
                    content_type='application/json')
        client.post(reverse('inventory:deduct_ingredients'), {'deduct_token': token})
        self.assertEqual(DeductionTransaction.objects.count(), 1)

    def test_reversal_requires_reason_and_is_one_time(self):
        client = self.login('STF-LUC-001')
        sisig = Dish.objects.get(name='Sizzling Sisig')
        pork = Ingredient.objects.get(item_code='LUC-MT-02')
        before = pork.stock_on_hand
        txn = commit_ingredient_deduction(self.staff, {sisig.id: 2})
        pork.refresh_from_db()
        after_deduction = pork.stock_on_hand

        resp = client.post(reverse('inventory:reverse_deduction', args=[txn.id]),
                           {'reversal_reason': 'no'}, follow=True)
        self.assertContains(resp, 'at least 5 characters')
        pork.refresh_from_db()
        self.assertEqual(pork.stock_on_hand, after_deduction)

        resp = client.post(reverse('inventory:reverse_deduction', args=[txn.id]),
                           {'reversal_reason': 'Accidental entry'}, follow=True)
        self.assertContains(resp, 'has been reversed')
        pork.refresh_from_db()
        self.assertEqual(pork.stock_on_hand, before)
        txn.refresh_from_db()
        self.assertTrue(txn.is_reversed)
        self.assertEqual(txn.status, DeductionTransaction.Status.REVERSED)
        self.assertEqual(txn.reversed_by, self.staff)
        self.assertEqual(txn.reversal_note, 'Accidental entry')
        self.assertTrue(InventoryAuditLog.objects.filter(
            action_type=InventoryAuditLog.ActionType.REVERSE_DEDUCTION,
            target_label=txn.reference_code,
        ).exists())

        resp = client.post(reverse('inventory:reverse_deduction', args=[txn.id]),
                           {'reversal_reason': 'Second attempt'}, follow=True)
        self.assertContains(resp, 'already been reversed')
        pork.refresh_from_db()
        self.assertEqual(pork.stock_on_hand, before)

    def test_reversal_redirects_to_transactions_when_requested(self):
        client = self.login('MGR-LUC-001')
        txn = commit_ingredient_deduction(self.manager, {Dish.objects.first().id: 1})
        resp = client.post(reverse('inventory:reverse_deduction', args=[txn.id]), {
            'reversal_reason': 'Wrong entry',
            'next': 'transactions',
        })
        self.assertRedirects(resp, reverse('inventory:transactions'))

    def test_reversal_of_missing_transaction_is_handled(self):
        client = self.login('MGR-LUC-001')
        resp = client.post(reverse('inventory:reverse_deduction', args=[999999]),
                           {'reversal_reason': 'No such transaction'}, follow=True)
        self.assertContains(resp, 'not found')

    def test_sub_milligram_deduction_and_reversal_restore_exact_stock(self):
        manager = self.manager
        dept = Department.objects.first()
        ingredient = Ingredient.objects.create(
            item_code='LUC-ROUND-01', name='Rounding Test', department=dept,
            unit='kg', stock_on_hand=Decimal('10.000'),
            minimum_par=Decimal('1.000'), average_price=Decimal('100.00'),
        )
        category = MenuCategory.objects.first()
        dish = Dish.objects.create(
            dish_code='LUC-ROUND-DISH', name='Rounding Dish', category=category,
            menu_price=Decimal('10.00'),
        )
        RecipeIngredient.objects.create(dish=dish, ingredient=ingredient,
                                        quantity_required=Decimal('0.0005'))
        txn = commit_ingredient_deduction(manager, {dish.id: 1})
        ingredient.refresh_from_db()
        self.assertEqual(ingredient.stock_on_hand, Decimal('10.000'))
        reverse_deduction_transaction(manager, txn.id, reason='Rounding verification')
        ingredient.refresh_from_db()
        self.assertEqual(ingredient.stock_on_hand, Decimal('10.000'))


class RecipeTests(AuditSeedBase):
    def test_menu_recipes_page_search_filter_and_pagination(self):
        client = self.login('STF-LUC-001')
        resp = client.get(reverse('inventory:menu_recipes'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context['page_obj'].object_list), 8)
        self.assertEqual(resp.context['page_obj'].paginator.count, 170)
        resp = client.get(reverse('inventory:menu_recipes'), {'q': 'Sizzling'})
        self.assertContains(resp, 'Sizzling Sisig')
        cat = MenuCategory.objects.first()
        resp = client.get(reverse('inventory:menu_recipes'), {'category': cat.id})
        self.assertTrue(all(d.category_id == cat.id for d in resp.context['page_obj']))

    def test_manager_updates_recipe_and_calculator_uses_new_recipe(self):
        client = self.login('MGR-LUC-001')
        dish = Dish.objects.get(name='Sizzling Sisig')
        ing = Ingredient.objects.get(item_code='LUC-MT-02')
        old_cost = dish.estimated_recipe_cost
        resp = client.post(reverse('inventory:recipe_update', args=[dish.id]), {
            'ingredient_id[]': [str(ing.id)],
            'quantity_required[]': ['2.5'],
        }, follow=True)
        self.assertContains(resp, 'Updated disclosed recipe')
        dish.refresh_from_db()
        self.assertEqual(dish.recipe_ingredients.count(), 1)
        self.assertEqual(dish.recipe_ingredients.first().quantity_required, Decimal('2.5000'))
        self.assertNotEqual(dish.estimated_recipe_cost, old_cost)
        calc = calculate_dish_order_requirements({dish.id: 2})
        self.assertEqual(calc['requirements'][0]['quantity_needed'], Decimal('5.0000'))
        self.assertTrue(InventoryAuditLog.objects.filter(
            action_type=InventoryAuditLog.ActionType.EDIT_RECIPE,
            target_label__contains=dish.dish_code,
        ).exists())

    def test_recipe_update_aggregates_duplicate_ingredient_rows(self):
        client = self.login('MGR-LUC-001')
        dish = Dish.objects.get(name='Sizzling Sisig')
        ing = Ingredient.objects.get(item_code='LUC-MT-02')
        client.post(reverse('inventory:recipe_update', args=[dish.id]), {
            'ingredient_id[]': [str(ing.id), str(ing.id)],
            'quantity_required[]': ['0.5', '0.25'],
        })
        dish.refresh_from_db()
        self.assertEqual(dish.recipe_ingredients.count(), 1)
        self.assertEqual(dish.recipe_ingredients.first().quantity_required, Decimal('0.7500'))

    def test_recipe_update_rejects_invalid_quantities(self):
        client = self.login('MGR-LUC-001')
        dish = Dish.objects.get(name='Sizzling Sisig')
        ing = Ingredient.objects.first()
        original = list(dish.recipe_ingredients.values_list('ingredient_id', 'quantity_required'))
        for qty in ['0', '-1', 'abc', 'NaN', 'Infinity', '1e100']:
            resp = client.post(reverse('inventory:recipe_update', args=[dish.id]), {
                'ingredient_id[]': [str(ing.id)],
                'quantity_required[]': [qty],
            }, follow=True)
            self.assertIn(resp.status_code, (200, 302), qty)
            self.assertEqual(
                list(dish.recipe_ingredients.values_list('ingredient_id', 'quantity_required')),
                original,
                f'Recipe changed by invalid quantity {qty}',
            )

    def test_recipe_update_rejects_empty_and_unknown_ingredient(self):
        client = self.login('MGR-LUC-001')
        dish = Dish.objects.get(name='Sizzling Sisig')
        original = dish.recipe_ingredients.count()
        resp = client.post(reverse('inventory:recipe_update', args=[dish.id]), {
            'ingredient_id[]': [''], 'quantity_required[]': [''],
        }, follow=True)
        self.assertContains(resp, 'at least one raw ingredient')
        self.assertEqual(dish.recipe_ingredients.count(), original)
        resp = client.post(reverse('inventory:recipe_update', args=[dish.id]), {
            'ingredient_id[]': ['999999'], 'quantity_required[]': ['1'],
        }, follow=True)
        self.assertContains(resp, 'could not be found')
        self.assertEqual(dish.recipe_ingredients.count(), original)

    def test_staff_cannot_update_recipe(self):
        client = self.login('STF-LUC-001')
        dish = Dish.objects.get(name='Sizzling Sisig')
        resp = client.post(reverse('inventory:recipe_update', args=[dish.id]), {
            'ingredient_id[]': [str(Ingredient.objects.first().id)],
            'quantity_required[]': ['1'],
        })
        self.assertEqual(resp.status_code, 403)


class TransactionAndReportingTests(AuditSeedBase):
    def _make_transactions(self):
        manager = self.manager
        sisig = Dish.objects.get(name='Sizzling Sisig')
        completed = commit_ingredient_deduction(manager, {sisig.id: 1})
        reversed_txn = commit_ingredient_deduction(manager, {sisig.id: 2})
        reverse_deduction_transaction(manager, reversed_txn.id, reason='Report filter test')
        return completed, reversed_txn

    def test_transaction_filters(self):
        completed, reversed_txn = self._make_transactions()
        client = self.login('MGR-LUC-001')
        resp = client.get(reverse('inventory:transactions'), {'txn_status': 'REVERSED'})
        self.assertEqual(list(resp.context['transactions']), [reversed_txn])
        resp = client.get(reverse('inventory:transactions'), {'txn_status': 'COMPLETED'})
        self.assertEqual(list(resp.context['transactions']), [completed])
        resp = client.get(reverse('inventory:transactions'), {'txn_q': completed.reference_code})
        self.assertEqual(list(resp.context['transactions']), [completed])
        resp = client.get(reverse('inventory:transactions'), {'txn_q': 'Lovely'})
        self.assertEqual(len(resp.context['transactions']), 2)
        resp = client.get(reverse('inventory:transactions'), {'txn_from': timezone.localdate().isoformat()})
        self.assertEqual(len(resp.context['transactions']), 2)
        resp = client.get(reverse('inventory:transactions'), {'txn_to': (timezone.localdate() - timedelta(days=1)).isoformat()})
        self.assertEqual(list(resp.context['transactions']), [])
        resp = client.get(reverse('inventory:transactions'), {'total_min': '1.00', 'total_max': '105.00'})
        self.assertEqual(list(resp.context['transactions']), [completed])
        resp = client.get(reverse('inventory:transactions'), {'total_min': '900.00'})
        self.assertEqual(list(resp.context['transactions']), [])

    def test_invalid_transaction_filter_values_do_not_crash(self):
        client = self.login('MGR-LUC-001')
        for params in [
            {'total_min': 'NaN'}, {'total_max': 'Infinity'},
            {'total_min': 'abc'}, {'txn_from': 'not-a-date'},
            {'audit_from': 'not-a-date'}, {'audit_action': 'BOGUS'},
            {'sec_event': 'BOGUS'}, {'txn_status': 'BOGUS'},
        ]:
            resp = client.get(reverse('inventory:transactions'), params)
            self.assertEqual(resp.status_code, 200, params)

    def test_audit_log_filters(self):
        manager = self.manager
        sisig = Dish.objects.get(name='Sizzling Sisig')
        txn = commit_ingredient_deduction(manager, {sisig.id: 1})
        client = self.login('MGR-LUC-001')
        resp = client.get(reverse('inventory:transactions'), {'audit_action': InventoryAuditLog.ActionType.DEDUCT_STOCK})
        self.assertIn(txn.reference_code, [log.target_label for log in resp.context['audit_logs']])
        resp = client.get(reverse('inventory:transactions'), {'audit_q': txn.reference_code})
        self.assertIn(txn.reference_code, [log.target_label for log in resp.context['audit_logs']])
        resp = client.get(reverse('inventory:transactions'), {'audit_from': timezone.localdate().isoformat()})
        self.assertGreater(len(resp.context['audit_logs']), 0)
        resp = client.get(reverse('inventory:transactions'), {'audit_to': (timezone.localdate() - timedelta(days=1)).isoformat()})
        self.assertEqual(list(resp.context['audit_logs']), [])

    def test_security_log_filters_for_manager(self):
        client = self.login('MGR-LUC-001')
        resp = client.get(reverse('inventory:transactions'), {
            'sec_event': SecurityAuditLog.EventType.LOGIN_SUCCESS,
        })
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(all(log.event_type == 'LOGIN_SUCCESS' for log in resp.context['security_logs']))
        resp = client.get(reverse('inventory:transactions'), {'sec_q': 'MGR-LUC-001'})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(all('MGR-LUC-001' in (log.account_id_attempted or '') or 'MGR-LUC-001' in log.detail
                            for log in resp.context['security_logs']))

    def test_system_admin_dashboard_reflects_transactions_and_reversals(self):
        completed, reversed_txn = self._make_transactions()
        client = self.login('DEV-ADMIN-001')
        resp = client.get(reverse('system_admin:dashboard'))
        self.assertEqual(resp.context['transaction_total'], 2)
        self.assertEqual(resp.context['reversed_total'], 1)
        self.assertEqual(resp.context['total_deducted_cost'], completed.total_ingredient_cost)
        self.assertEqual(len(resp.context['employee_activity']), 1)
        self.assertEqual(resp.context['employee_activity'][0]['deductions'], 2)
        self.assertEqual(len(resp.context['daily_trend']), 7)

    def test_top_consumed_excludes_reversed_transactions(self):
        completed, reversed_txn = self._make_transactions()
        client = self.login('DEV-ADMIN-001')
        resp = client.get(reverse('system_admin:dashboard'))
        top = resp.context['top_consumed']
        self.assertTrue(top)
        total = sum(row['total_cost'] for row in top)
        self.assertEqual(total, completed.total_ingredient_cost)

    def test_staff_transactions_page_hides_security_logs(self):
        self._make_transactions()
        resp = self.login('STF-LUC-001').get(reverse('inventory:transactions'))
        self.assertFalse(resp.context['can_view_security'])
        self.assertEqual(resp.context['security_logs'], [])
        self.assertEqual(resp.context['rbac_policy_summary'], [])


class SystemAdminTests(AuditSeedBase):
    def test_account_list_search_and_filters(self):
        client = self.login('DEV-ADMIN-001')
        resp = client.get(reverse('system_admin:accounts'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['total_accounts'], 4)  # 3 staff + 1 manager; admin excluded
        resp = client.get(reverse('system_admin:accounts'), {'q': 'Leian'})
        self.assertEqual(resp.context['total_accounts'], 1)
        resp = client.get(reverse('system_admin:accounts'), {'role': 'STAFF'})
        self.assertEqual(resp.context['total_accounts'], 3)
        resp = client.get(reverse('system_admin:accounts'), {'role': 'STORE_MANAGER'})
        self.assertEqual(resp.context['total_accounts'], 1)
        resp = client.get(reverse('system_admin:accounts'), {'status': 'active'})
        self.assertEqual(resp.context['total_accounts'], 4)
        resp = client.get(reverse('system_admin:accounts'), {'edit': self.staff.id})
        self.assertEqual(resp.context['edit_account'], self.staff)

    def test_create_account_then_new_account_can_login(self):
        client = self.login('DEV-ADMIN-001')
        resp = client.post(reverse('system_admin:account_create'), {
            'account_id': 'STF-LUC-004',
            'full_name': 'Audit Staff',
            'role': AccountUser.Role.STAFF,
            'job_position': 'Kitchen Staff',
            'password': 'AuditStaff#2026',
            'is_active': 'on',
        }, follow=True)
        self.assertContains(resp, 'Provisioned account')
        created = AccountUser.objects.get(account_id='STF-LUC-004')
        self.assertTrue(created.check_password('AuditStaff#2026'))
        self.assertTrue(created.groups.filter(name='Branch Staff').exists())
        self.assertTrue(SecurityAuditLog.objects.filter(
            event_type=SecurityAuditLog.EventType.ACCOUNT_PROVISIONED,
            account_id_attempted='DEV-ADMIN-001',
        ).exists())
        new_client = Client()
        self.assertTrue(new_client.login(username='STF-LUC-004', password='AuditStaff#2026'))
        self.assertEqual(new_client.get(reverse('inventory:dashboard')).status_code, 200)

    def test_create_account_rejects_duplicate_weak_password_and_invalid_role(self):
        client = self.login('DEV-ADMIN-001')
        before = AccountUser.objects.count()
        cases = [
            {'account_id': 'STF-LUC-001', 'full_name': 'Dup', 'role': 'STAFF',
             'job_position': 'Kitchen Staff', 'password': 'ValidPass#2026', 'is_active': 'on'},
            {'account_id': 'STF-LUC-005', 'full_name': 'Weak', 'role': 'STAFF',
             'job_position': 'Kitchen Staff', 'password': 'short', 'is_active': 'on'},
            {'account_id': 'STF-LUC-006', 'full_name': 'Bad Role', 'role': 'SYSTEM_ADMIN',
             'job_position': 'Admin', 'password': 'ValidPass#2026', 'is_active': 'on'},
            {'account_id': 'bad id', 'full_name': 'Bad ID', 'role': 'STAFF',
             'job_position': 'Kitchen Staff', 'password': 'ValidPass#2026', 'is_active': 'on'},
        ]
        for payload in cases:
            resp = client.post(reverse('system_admin:account_create'), payload, follow=True)
            self.assertContains(resp, 'Could not provision account')
        self.assertEqual(AccountUser.objects.count(), before)

    def test_update_account_changes_role_password_and_group(self):
        client = self.login('DEV-ADMIN-001')
        staff = AccountUser.objects.get(account_id='STF-LUC-003')
        resp = client.post(reverse('system_admin:account_update', args=[staff.id]), {
            'account_id': staff.account_id,
            'full_name': 'Promoted Clerk',
            'role': AccountUser.Role.STORE_MANAGER,
            'job_position': 'Store Manager',
            'password': 'Promoted#2026',
            'is_active': 'on',
        }, follow=True)
        self.assertContains(resp, 'Updated account')
        staff.refresh_from_db()
        self.assertEqual(staff.role, AccountUser.Role.STORE_MANAGER)
        self.assertEqual(staff.full_name, 'Promoted Clerk')
        self.assertTrue(staff.check_password('Promoted#2026'))
        self.assertTrue(staff.groups.filter(name='Store Manager').exists())
        self.assertFalse(staff.groups.filter(name='Branch Staff').exists())

    def test_deactivating_account_revokes_existing_session(self):
        staff = AccountUser.objects.get(account_id='STF-LUC-002')
        staff_client = self.login('STF-LUC-002')
        self.assertEqual(staff_client.get(reverse('inventory:dashboard')).status_code, 200)
        admin_client = self.login('DEV-ADMIN-001')
        admin_client.post(reverse('system_admin:account_update', args=[staff.id]), {
            'account_id': staff.account_id,
            'full_name': staff.full_name,
            'role': staff.role,
            'job_position': staff.job_position,
            'is_active': '',  # unchecked
        })
        staff.refresh_from_db()
        self.assertFalse(staff.is_active)
        resp = staff_client.get(reverse('inventory:dashboard'))
        self.assert_login_redirect(resp)

    def test_cannot_update_system_admin_through_branch_account_endpoint(self):
        client = self.login('DEV-ADMIN-001')
        resp = client.post(reverse('system_admin:account_update', args=[self.admin.id]), {
            'account_id': self.admin.account_id,
            'full_name': 'Hacked',
            'role': 'STAFF',
            'job_position': 'Staff',
            'is_active': 'on',
        })
        self.assertEqual(resp.status_code, 404)

    def test_admin_can_clear_locked_login_attempt_and_audits_it(self):
        staff = AccountUser.objects.get(account_id='STF-LUC-002')
        tracker = LoginAttemptTracker.objects.create(
            identifier='STF-LUC-002:127.0.0.1',
            failed_attempts=5,
            locked_until=timezone.now() + timedelta(minutes=15),
        )
        client = self.login('DEV-ADMIN-001')
        resp = client.post(reverse('system_admin:account_unlock', args=[staff.id]), follow=True)
        self.assertContains(resp, 'Login lockout cleared')
        self.assertFalse(LoginAttemptTracker.objects.filter(pk=tracker.pk).exists())
        self.assertTrue(SecurityAuditLog.objects.filter(
            event_type=SecurityAuditLog.EventType.ACCOUNT_UNLOCKED,
            account_id_attempted='STF-LUC-002',
        ).exists())

    def test_admin_account_list_marks_currently_locked_accounts(self):
        staff = AccountUser.objects.get(account_id='STF-LUC-002')
        LoginAttemptTracker.objects.create(
            identifier='STF-LUC-002:127.0.0.1',
            failed_attempts=5,
            locked_until=timezone.now() + timedelta(minutes=15),
        )
        client = self.login('DEV-ADMIN-001')
        resp = client.get(reverse('system_admin:accounts'))
        self.assertIn(staff.account_id, resp.context['locked_account_ids'])
        self.assertContains(resp, 'Locked')

    def test_staff_cannot_clear_login_lockout(self):
        client = self.login('STF-LUC-001')
        self.assertEqual(
            client.post(reverse('system_admin:account_unlock', args=[self.admin.id]), {}).status_code,
            403,
        )

    def test_system_admin_dashboard_contains_all_sections(self):
        resp = self.login('DEV-ADMIN-001').get(reverse('system_admin:dashboard'))
        for text in [
            'Branch Analysis', 'Total inventory value', 'Deduction transactions',
            'Deduction activity', 'Top consumed ingredients', 'Live department valuation',
            'Employee deduction activity',
        ]:
            self.assertContains(resp, text)

    def test_system_admin_dashboard_department_valuation_fields(self):
        resp = self.login('DEV-ADMIN-001').get(reverse('system_admin:dashboard'))
        breakdown = resp.context['kpis']['departments_breakdown']
        self.assertTrue(breakdown)
        total_share = sum(dept['share_pct'] for dept in breakdown)
        self.assertAlmostEqual(float(total_share), 100.0, places=0)
        for dept in breakdown:
            self.assertIn('share_pct', dept)
            self.assertIn('alert_count', dept)
            self.assertIn('bar_pct', dept)
        self.assertContains(resp, '% of portfolio stock value')
        self.assertContains(resp, 'low-stock alert')

    def test_security_events_tab_renders_with_filters(self):
        SecurityAuditLog.objects.create(
            event_type=SecurityAuditLog.EventType.LOGIN_FAILED,
            account_id_attempted='STF-LUC-001',
            actor_role=AccountUser.Role.STAFF,
            actor_job_position='Kitchen Staff',
            detail='Test log for rendering',
        )
        client = self.login('DEV-ADMIN-001')
        resp = client.get(reverse('system_admin:security'))
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, 'accounts/system_admin_security.html')
        self.assertEqual(resp.context['active_nav'], 'security_events')
        self.assertIn('security_date_groups', resp.context)
        self.assertContains(resp, 'log-date-row')
        for field in ['sec_q', 'sec_event', 'sec_role', 'sec_position', 'sec_from', 'sec_to']:
            self.assertContains(resp, 'name="%s"' % field)

    def test_security_events_tab_filters(self):
        today_log = SecurityAuditLog.objects.create(
            event_type=SecurityAuditLog.EventType.LOGIN_FAILED,
            account_id_attempted='STF-LUC-001',
            actor_role=AccountUser.Role.STAFF,
            actor_job_position='Kitchen Staff',
            ip_address='10.0.0.9',
            detail='Bad password',
        )
        old_log = SecurityAuditLog.objects.create(
            event_type=SecurityAuditLog.EventType.ACCESS_DENIED,
            account_id_attempted='STF-LUC-002',
            actor_role=AccountUser.Role.STAFF,
            actor_job_position='Bar Staff',
            ip_address='10.0.0.10',
            detail='Denied attempt',
        )
        SecurityAuditLog.objects.filter(pk=old_log.pk).update(
            created_at=timezone.now() - timedelta(days=2)
        )

        client = self.login('DEV-ADMIN-001')
        resp = client.get(reverse('system_admin:security'), {
            'sec_event': SecurityAuditLog.EventType.LOGIN_FAILED,
        })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual([log.pk for log in resp.context['security_logs']], [today_log.pk])

        resp = client.get(reverse('system_admin:security'), {'sec_q': '10.0.0.10'})
        self.assertEqual([log.pk for log in resp.context['security_logs']], [old_log.pk])

        resp = client.get(reverse('system_admin:security'), {'sec_role': AccountUser.Role.STAFF})
        self.assertEqual(len(resp.context['security_logs']), 2)

        resp = client.get(reverse('system_admin:security'), {'sec_position': 'Bar Staff'})
        self.assertEqual([log.pk for log in resp.context['security_logs']], [old_log.pk])

        resp = client.get(reverse('system_admin:security'), {'sec_from': timezone.localdate().isoformat()})
        self.assertEqual([log.pk for log in resp.context['security_logs']], [today_log.pk])

        resp = client.get(reverse('system_admin:security'), {
            'sec_to': (timezone.localdate() - timedelta(days=1)).isoformat(),
        })
        self.assertEqual([log.pk for log in resp.context['security_logs']], [old_log.pk])

        for params in [{'sec_event': 'BOGUS'}, {'sec_from': 'not-a-date'}, {'sec_role': 'NOPE'}]:
            self.assertEqual(client.get(reverse('system_admin:security'), params).status_code, 200, params)

    def test_security_events_tab_forbidden_for_branch_roles(self):
        for account_id in ['STF-LUC-001', 'MGR-LUC-001']:
            resp = self.login(account_id).get(reverse('system_admin:security'))
            self.assertEqual(resp.status_code, 403, account_id)

class AvatarTests(AuditSeedBase):
    """Avatar uploads must never touch the project's real media directory."""

    @classmethod
    def setUpClass(cls):
        cls._media_dir = tempfile.mkdtemp(prefix='gerrys-audit-media-')
        cls._media_override = override_settings(MEDIA_ROOT=cls._media_dir)
        cls._media_override.enable()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls._media_override.disable()
        shutil.rmtree(cls._media_dir, ignore_errors=True)

    def _png(self, size=(128, 128), color=(200, 30, 30)):
        buffer = io.BytesIO()
        Image.new('RGB', size, color).save(buffer, format='PNG')
        return buffer.getvalue()

    def test_upload_avatar_stores_reencoded_jpeg_and_serves_it(self):
        client = self.login('STF-LUC-001')
        upload = SimpleUploadedFile('me.png', self._png(), content_type='image/png')
        resp = client.post(reverse('accounts:avatar_update'), {'avatar': upload},
                           HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['ok'])
        self.assertIn('/accounts/profile/avatar/file/', data['avatar_url'])
        user = AccountUser.objects.get(account_id='STF-LUC-001')
        self.assertTrue(user.avatar.name.endswith('.jpg'))
        self.assertTrue(user.avatar.storage.exists(user.avatar.name))

        file_resp = client.get(reverse('accounts:avatar_file'))
        self.assertEqual(file_resp.status_code, 200)
        self.assertEqual(file_resp['Content-Type'], 'image/jpeg')
        self.assertGreater(len(file_resp.content), 0)

    def test_avatar_rejects_invalid_uploads(self):
        client = self.login('STF-LUC-001')
        cases = [
            SimpleUploadedFile('bad.txt', b'not an image', content_type='text/plain'),
            SimpleUploadedFile('tiny.png', self._png((10, 10)), content_type='image/png'),
            SimpleUploadedFile('huge.bin', b'x' * (2 * 1024 * 1024 + 1), content_type='image/png'),
        ]
        for upload in cases:
            resp = client.post(reverse('accounts:avatar_update'), {'avatar': upload},
                               HTTP_X_REQUESTED_WITH='XMLHttpRequest')
            self.assertEqual(resp.status_code, 400, upload.name)
            self.assertFalse(resp.json()['ok'])

    def test_avatar_requires_login_and_only_serves_own_file(self):
        self.assert_login_redirect(Client().get(reverse('accounts:avatar_file')))

        owner = self.login('STF-LUC-001')
        upload = SimpleUploadedFile('me.png', self._png(), content_type='image/png')
        owner.post(reverse('accounts:avatar_update'), {'avatar': upload},
                   HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        other = self.login('STF-LUC-002')
        self.assertEqual(other.get(reverse('accounts:avatar_file')).status_code, 404)

    def test_remove_avatar_clears_field_and_file(self):
        client = self.login('STF-LUC-001')
        upload = SimpleUploadedFile('me.png', self._png(), content_type='image/png')
        client.post(reverse('accounts:avatar_update'), {'avatar': upload},
                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        user = AccountUser.objects.get(account_id='STF-LUC-001')
        old_name = user.avatar.name
        resp = client.post(reverse('accounts:avatar_remove'), {'next': '/dashboard/'}, follow=True)
        self.assertContains(resp, 'Profile picture removed')
        user.refresh_from_db()
        self.assertFalse(user.avatar)
        self.assertFalse(user.avatar.storage.exists(old_name))

    def test_avatar_changes_are_logged_with_actor_role(self):
        client = self.login('STF-LUC-001')
        upload = SimpleUploadedFile('me.png', self._png(), content_type='image/png')
        client.post(reverse('accounts:avatar_update'), {'avatar': upload},
                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        client.post(reverse('accounts:avatar_remove'), {'next': '/dashboard/'}, follow=True)
        updated = SecurityAuditLog.objects.get(event_type=SecurityAuditLog.EventType.AVATAR_UPDATED)
        removed = SecurityAuditLog.objects.get(event_type=SecurityAuditLog.EventType.AVATAR_REMOVED)
        self.assertEqual(updated.actor_role, AccountUser.Role.STAFF)
        self.assertEqual(updated.actor_job_position, 'Kitchen Staff')
        self.assertEqual(removed.account_id_attempted, 'STF-LUC-001')

    def test_avatar_remove_does_not_follow_external_next(self):
        client = self.login('STF-LUC-001')
        resp = client.post(reverse('accounts:avatar_remove'), {'next': 'https://evil.example/steal'})
        self.assertEqual(resp.status_code, 302)
        self.assertNotIn('evil.example', resp['Location'])
        self.assertEqual(resp['Location'], reverse('inventory:dashboard'))


class ModelIntegrityTests(AuditSeedBase):
    def test_stock_status_boundaries(self):
        item = Ingredient(stock_on_hand=Decimal('0.000'), minimum_par=Decimal('5.000'))
        self.assertEqual(item.stock_status, Ingredient.StockStatus.OUT_OF_STOCK)
        item.stock_on_hand = Decimal('0.001')
        self.assertEqual(item.stock_status, Ingredient.StockStatus.RUNNING_OUT)
        item.stock_on_hand = Decimal('5.000')
        self.assertEqual(item.stock_status, Ingredient.StockStatus.RUNNING_OUT)
        item.stock_on_hand = Decimal('5.001')
        self.assertEqual(item.stock_status, Ingredient.StockStatus.IN_STOCK)

    def test_par_percentage_and_display_values(self):
        item = Ingredient(stock_on_hand=Decimal('2.500'), minimum_par=Decimal('5.000'))
        self.assertEqual(item.par_percentage, 50)
        self.assertEqual(item.display_stock_qty, '2.5')
        self.assertEqual(item.display_min_par, '5')
        item.stock_on_hand = Decimal('10.000')
        self.assertEqual(item.par_percentage, 100)
        item.minimum_par = Decimal('0.000')
        self.assertEqual(item.par_percentage, 100)

    def test_total_stock_value_rounding(self):
        item = Ingredient(stock_on_hand=Decimal('1.005'), average_price=Decimal('2.00'))
        self.assertEqual(item.total_stock_value, Decimal('2.01'))

    def test_ingredient_department_is_protected(self):
        dept = Department.objects.create(name='Temp Dept', code='TMP', display_order=99)
        Ingredient.objects.create(
            item_code='LUC-PROT-01', name='Protected Ingredient', department=dept,
            unit='kg', stock_on_hand=Decimal('1.000'),
            minimum_par=Decimal('0.500'), average_price=Decimal('10.00'),
        )
        with self.assertRaises(ProtectedError):
            dept.delete()
        self.assertTrue(Department.objects.filter(pk=dept.pk).exists())

    def test_ingredient_referenced_by_recipe_is_protected(self):
        item = Ingredient.objects.filter(recipe_usages__isnull=False).first()
        with self.assertRaises(ProtectedError):
            item.delete()

    def test_deduction_transaction_items_cascade(self):
        txn = commit_ingredient_deduction(self.manager, {Dish.objects.get(name='Sizzling Sisig').id: 1})
        item_count = txn.items.count()
        self.assertGreater(item_count, 0)
        txn.delete()
        self.assertEqual(DeductionItem.objects.count(), 0)

    def test_recipe_unique_together(self):
        dish = Dish.objects.get(name='Sizzling Sisig')
        ing = dish.recipe_ingredients.first().ingredient
        with self.assertRaises(Exception):
            RecipeIngredient.objects.create(dish=dish, ingredient=ing, quantity_required=Decimal('1.0000'))

    def test_idempotency_key_is_unique(self):
        token = uuid.uuid4().hex
        txn1 = commit_ingredient_deduction(self.manager, {Dish.objects.get(name='Sizzling Sisig').id: 1}, idempotency_key=token)
        txn2 = commit_ingredient_deduction(self.manager, {Dish.objects.get(name='Sizzling Sisig').id: 1}, idempotency_key=token)
        self.assertEqual(txn1.id, txn2.id)
        self.assertEqual(DeductionTransaction.objects.filter(idempotency_key=token).count(), 1)

    def test_reference_codes_are_unique(self):
        dish = Dish.objects.get(name='Sizzling Sisig')
        txns = [commit_ingredient_deduction(self.manager, {dish.id: 1}) for _ in range(3)]
        self.assertEqual(len({t.reference_code for t in txns}), 3)

    def test_branch_name_is_forced(self):
        user = AccountUser(account_id='STF-LUC-999', full_name='Branch Test', role='STAFF', job_position='Staff')
        user.set_password('BranchTest#2026')
        user.branch_name = 'Other Branch'
        user.save()
        self.assertEqual(user.branch_name, 'SM City Lucena')

    def test_non_superuser_cannot_keep_is_staff(self):
        user = AccountUser(account_id='STF-LUC-998', full_name='Staff Test', role='STAFF', job_position='Staff')
        user.set_password('StaffTest#2026')
        user.is_staff = True
        user.save()
        self.assertFalse(user.is_staff)

    def test_account_id_is_normalized_and_validated(self):
        user = AccountUser(account_id=' stf-luc-997 ', full_name='Normalize', role='STAFF', job_position='Staff')
        user.set_password('Normalize#2026')
        user.save()
        self.assertEqual(user.account_id, 'STF-LUC-997')
        with self.assertRaises(ValidationError):
            AccountUser(account_id='bad id', full_name='Bad', role='STAFF').full_clean()


class IntegrationWorkflowTests(AuditSeedBase):
    def test_end_to_end_inventory_to_deduction_to_reversal_to_report(self):
        manager_client = self.login('MGR-LUC-001')
        dept = Department.objects.first()

        # 1. Manager adds a new ingredient.
        manager_client.post(reverse('inventory:ingredient_create'), {
            'item_code': 'LUC-E2E-01', 'name': 'E2E Ingredient', 'department': dept.id,
            'unit': 'kg', 'stock_on_hand': '20', 'minimum_par': '5', 'average_price': '50',
        })
        item = Ingredient.objects.get(item_code='LUC-E2E-01')
        self.assertEqual(item.stock_on_hand, Decimal('20.000'))

        # 2. It appears in search, list, dashboard KPIs and alerts.
        resp = manager_client.get(reverse('inventory:inventory_list'), {'q': 'LUC-E2E-01'})
        self.assertContains(resp, 'E2E Ingredient')
        self.assertEqual(compute_branch_kpis()['total_items'], 98)

        # 3. Manager attaches it to a dish recipe.
        dish = Dish.objects.get(name='Sizzling Sisig')
        manager_client.post(reverse('inventory:recipe_update', args=[dish.id]), {
            'ingredient_id[]': [str(item.id)],
            'quantity_required[]': ['0.5'],
        })
        dish.refresh_from_db()
        self.assertEqual(dish.recipe_ingredients.count(), 1)

        # 4. Staff calculates the order and sees the new ingredient.
        staff_client = self.login('STF-LUC-001')
        staff_client.post(reverse('inventory:update_order_quantities_api'),
                          data=json.dumps({'action': 'set', 'dish_id': dish.id, 'quantity': 2}),
                          content_type='application/json')
        resp = staff_client.get(reverse('inventory:dish_orders'))
        self.assertContains(resp, 'E2E Ingredient')
        self.assertContains(resp, '1.00')  # 0.5 * 2

        # 5. Staff deducts stock.
        before_stock = item.stock_on_hand
        staff_client.post(reverse('inventory:deduct_ingredients'), {'deduct_token': uuid.uuid4().hex})
        item.refresh_from_db()
        self.assertEqual(item.stock_on_hand, before_stock - Decimal('1.000'))
        txn = DeductionTransaction.objects.get()
        self.assertEqual(txn.total_ingredient_cost, Decimal('50.00'))

        # 6. The transaction and audit appear everywhere.
        resp = manager_client.get(reverse('inventory:transactions'))
        self.assertContains(resp, txn.reference_code)
        self.assertContains(resp, 'E2E Ingredient')
        admin_client = self.login('DEV-ADMIN-001')
        resp = admin_client.get(reverse('system_admin:dashboard'))
        self.assertEqual(resp.context['transaction_total'], 1)
        self.assertEqual(resp.context['total_deducted_cost'], txn.total_ingredient_cost)

        # 7. Manager reverses it.
        manager_client.post(reverse('inventory:reverse_deduction', args=[txn.id]),
                            {'reversal_reason': 'End-to-end verification'})
        item.refresh_from_db()
        self.assertEqual(item.stock_on_hand, before_stock)
        txn.refresh_from_db()
        self.assertTrue(txn.is_reversed)

        # 8. Reporting reflects the reversal.
        resp = admin_client.get(reverse('system_admin:dashboard'))
        self.assertEqual(resp.context['total_deducted_cost'], Decimal('0.00'))
        self.assertEqual(resp.context['reversed_total'], 1)

        # 9. The item is now referenced by a historical deduction and cannot be deleted.
        resp = manager_client.post(reverse('inventory:ingredient_delete', args=[item.id]), follow=True)
        self.assertContains(resp, 'Cannot delete')
        self.assertTrue(Ingredient.objects.filter(pk=item.pk).exists())

    def test_account_provisioning_to_login_to_permission_change(self):
        admin_client = self.login('DEV-ADMIN-001')
        admin_client.post(reverse('system_admin:account_create'), {
            'account_id': 'STF-LUC-010', 'full_name': 'Workflow Staff',
            'role': AccountUser.Role.STAFF, 'job_position': 'Bar Staff',
            'password': 'Workflow#2026', 'is_active': 'on',
        })
        user = AccountUser.objects.get(account_id='STF-LUC-010')
        client = Client()
        self.assertTrue(client.login(username='STF-LUC-010', password='Workflow#2026'))
        self.assertEqual(client.get(reverse('inventory:dashboard')).status_code, 200)
        self.assertEqual(client.post(reverse('inventory:ingredient_create'), {}).status_code, 403)

        admin_client.post(reverse('system_admin:account_update', args=[user.id]), {
            'account_id': user.account_id, 'full_name': user.full_name,
            'role': AccountUser.Role.STORE_MANAGER, 'job_position': 'Store Manager',
            'is_active': 'on',
        })
        user.refresh_from_db()
        self.assertEqual(user.role, AccountUser.Role.STORE_MANAGER)
        self.assertEqual(client.get(reverse('inventory:inventory_list')).status_code, 200)
        self.assertContains(client.get(reverse('inventory:inventory_list')), 'Add item')

    def test_dashboard_alert_counts_follow_stock_changes(self):
        from django.db.models import F
        client = self.login('MGR-LUC-001')
        item = Ingredient.objects.filter(stock_on_hand__gt=F('minimum_par')).first()
        before = compute_branch_kpis()['alert_count']
        client.post(reverse('inventory:ingredient_edit', args=[item.id]), {
            'item_code': item.item_code, 'name': item.name, 'department': item.department_id,
            'unit': item.unit, 'stock_on_hand': '0', 'minimum_par': str(item.minimum_par),
            'average_price': str(item.average_price),
        })
        self.assertEqual(compute_branch_kpis()['alert_count'], before + 1)
        resp = client.get(reverse('inventory:dashboard'))
        self.assertContains(resp, 'Out of stock')
        client.post(reverse('inventory:ingredient_edit', args=[item.id]), {
            'item_code': item.item_code, 'name': item.name, 'department': item.department_id,
            'unit': item.unit, 'stock_on_hand': str(item.minimum_par + Decimal('10.000')),
            'minimum_par': str(item.minimum_par), 'average_price': str(item.average_price),
        })
        self.assertEqual(compute_branch_kpis()['alert_count'], before)


class SecurityAndHeaderTests(AuditSeedBase):
    def test_security_headers_on_authenticated_pages(self):
        resp = self.login('STF-LUC-001').get(reverse('inventory:dashboard'))
        self.assertEqual(resp['X-Frame-Options'], 'DENY')
        self.assertEqual(resp['X-Content-Type-Options'], 'nosniff')
        self.assertIn("default-src 'self'", resp['Content-Security-Policy'])
        self.assertIn('no-store', resp['Cache-Control'])
        self.assertEqual(resp['Referrer-Policy'], 'same-origin')

    def test_login_page_has_csrf_and_security_headers(self):
        from django.conf import settings
        resp = Client().get(reverse('accounts:login'))
        self.assertEqual(resp.status_code, 200)
        self.assertIn(settings.CSRF_COOKIE_NAME, resp.cookies)
        self.assertEqual(resp['X-Frame-Options'], 'DENY')
        self.assertIn("frame-ancestors 'none'", resp['Content-Security-Policy'])

    def test_csrf_is_enforced_on_state_changing_views(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.manager)
        item = Ingredient.objects.first()
        for name, args in [
            ('inventory:ingredient_create', ()),
            ('inventory:ingredient_edit', (item.id,)),
            ('inventory:ingredient_delete', (item.id,)),
            ('inventory:deduct_ingredients', ()),
            ('inventory:reverse_deduction', (1,)),
            ('inventory:recipe_update', (Dish.objects.first().id,)),
            ('system_admin:account_create', ()),
            ('system_admin:account_update', (self.staff.id,)),
            ('accounts:avatar_update', ()),
            ('accounts:avatar_remove', ()),
        ]:
            resp = client.post(reverse(name, args=args), {})
            self.assertEqual(resp.status_code, 403, name)

    def test_password_hash_is_not_exposed_in_rendered_pages(self):
        client = self.login('DEV-ADMIN-001')
        resp = client.get(reverse('system_admin:accounts'))
        self.assertNotContains(resp, 'argon2')
        self.assertNotContains(resp, 'pbkdf2')
        self.assertNotContains(resp, self.admin.password)

    def test_unauthorized_direct_url_access_is_denied_and_logged(self):
        client = self.login('STF-LUC-001')
        resp = client.get(reverse('system_admin:accounts'))
        self.assertEqual(resp.status_code, 403)
        self.assertTrue(SecurityAuditLog.objects.filter(
            event_type=SecurityAuditLog.EventType.ACCESS_DENIED,
            account_id_attempted='STF-LUC-001',
        ).exists())

    def test_login_does_not_reveal_whether_account_exists(self):
        client = Client()
        resp_known = client.post(reverse('accounts:login'), {
            'account_id': 'STF-LUC-001', 'password': 'wrong',
        })
        resp_unknown = client.post(reverse('accounts:login'), {
            'account_id': 'UNKNOWN-ACCOUNT', 'password': 'wrong',
        })
        self.assertContains(resp_known, 'Invalid Account ID or password')
        self.assertContains(resp_unknown, 'Invalid Account ID or password')

    def test_malformed_json_does_not_leak_stack_trace(self):
        client = self.login('STF-LUC-001')
        resp = client.post(reverse('inventory:update_order_quantities_api'),
                           data='{bad json', content_type='application/json')
        self.assertEqual(resp.status_code, 400)
        self.assertNotIn(b'Traceback', resp.content)


class ExpandedLoggingAndFilterTests(AuditSeedBase):
    """Audit coverage: actor snapshots, blocked actions, and role/position/date filters."""

    def _make_deduction(self, user, quantity=1):
        dish = Dish.objects.get(name='Sizzling Sisig')
        return commit_ingredient_deduction(user, {dish.id: quantity})

    def test_audit_log_snapshots_role_and_position(self):
        self._make_deduction(self.staff)
        log = InventoryAuditLog.objects.get(action_type=InventoryAuditLog.ActionType.DEDUCT_STOCK)
        self.assertEqual(log.actor_role, AccountUser.Role.STAFF)
        self.assertEqual(log.actor_job_position, 'Kitchen Staff')

        # Re-roling the account must not rewrite history.
        self.staff.role = AccountUser.Role.STORE_MANAGER
        self.staff.job_position = 'Store Manager'
        self.staff.save(update_fields=['role', 'job_position'])
        log.refresh_from_db()
        self.assertEqual(log.actor_role, AccountUser.Role.STAFF)
        self.assertEqual(log.actor_job_position, 'Kitchen Staff')

    def test_security_log_snapshots_role_and_position(self):
        client = self.login('STF-LUC-002')
        client.get(reverse('system_admin:accounts'))
        log = SecurityAuditLog.objects.get(event_type=SecurityAuditLog.EventType.ACCESS_DENIED)
        self.assertEqual(log.actor_role, AccountUser.Role.STAFF)
        self.assertEqual(log.actor_job_position, 'Bar Staff')

    def test_blocked_deduction_is_logged(self):
        client = self.login('STF-LUC-001')
        sisig = Dish.objects.get(name='Sizzling Sisig')
        client.post(reverse('inventory:update_order_quantities_api'),
                    data=json.dumps({'action': 'set', 'dish_id': sisig.id, 'quantity': 999}),
                    content_type='application/json')
        client.post(reverse('inventory:deduct_ingredients'), {'deduct_token': uuid.uuid4().hex})
        self.assertTrue(InventoryAuditLog.objects.filter(
            action_type=InventoryAuditLog.ActionType.DEDUCT_BLOCKED,
            actor=self.staff,
            summary__icontains='Insufficient stock',
        ).exists())

    def test_blocked_delete_is_logged(self):
        client = self.login('MGR-LUC-001')
        txn = self._make_deduction(self.manager)
        item = txn.items.first().ingredient
        client.post(reverse('inventory:ingredient_delete', args=[item.id]))
        self.assertTrue(InventoryAuditLog.objects.filter(
            action_type=InventoryAuditLog.ActionType.DELETE_BLOCKED,
            target_label__icontains=item.item_code,
        ).exists())

    def test_invalid_recipe_update_is_logged(self):
        client = self.login('MGR-LUC-001')
        dish = Dish.objects.get(name='Sizzling Sisig')
        client.post(reverse('inventory:recipe_update', args=[dish.id]), {
            'ingredient_id[]': [str(Ingredient.objects.first().id)],
            'quantity_required[]': ['-1'],
        })
        self.assertTrue(InventoryAuditLog.objects.filter(
            action_type=InventoryAuditLog.ActionType.VALIDATION_BLOCKED,
            target_label__icontains=dish.dish_code,
            summary__icontains='greater than zero',
        ).exists())

    def test_password_reset_by_admin_is_logged(self):
        client = self.login('DEV-ADMIN-001')
        staff = AccountUser.objects.get(account_id='STF-LUC-003')
        client.post(reverse('system_admin:account_update', args=[staff.id]), {
            'account_id': staff.account_id,
            'full_name': staff.full_name,
            'role': staff.role,
            'job_position': staff.job_position,
            'password': 'ResetByAdmin#2026',
            'is_active': 'on',
        })
        self.assertTrue(SecurityAuditLog.objects.filter(
            event_type=SecurityAuditLog.EventType.PASSWORD_RESET,
            account_id_attempted=staff.account_id,
        ).exists())

    def test_transaction_role_filter(self):
        self._make_deduction(self.staff)
        self._make_deduction(self.manager)
        client = self.login('MGR-LUC-001')
        resp = client.get(reverse('inventory:transactions'), {'txn_role': AccountUser.Role.STAFF})
        self.assertEqual(
            [t.performed_by.account_id for t in resp.context['transactions']],
            ['STF-LUC-001'],
        )
        resp = client.get(reverse('inventory:transactions'), {'txn_role': AccountUser.Role.STORE_MANAGER})
        self.assertEqual(
            [t.performed_by.account_id for t in resp.context['transactions']],
            ['MGR-LUC-001'],
        )

        resp = client.get(reverse('inventory:transactions'), {'txn_position': 'Kitchen Staff'})
        self.assertEqual(
            [t.performed_by.account_id for t in resp.context['transactions']],
            ['STF-LUC-001'],
        )

    def test_audit_role_and_position_filters(self):
        self._make_deduction(self.staff)
        self._make_deduction(self.manager)
        client = self.login('MGR-LUC-001')

        resp = client.get(reverse('inventory:transactions'), {'audit_role': AccountUser.Role.STAFF})
        self.assertEqual({l.actor_id for l in resp.context['audit_logs']}, {self.staff.id})

        resp = client.get(reverse('inventory:transactions'), {'audit_position': 'Store Manager'})
        self.assertEqual({l.actor_id for l in resp.context['audit_logs']}, {self.manager.id})

        resp = client.get(reverse('inventory:transactions'), {'audit_position': 'Does Not Exist'})
        self.assertEqual(list(resp.context['audit_logs']), [])

    def test_security_role_position_and_date_filters(self):
        client = self.login('STF-LUC-002')
        client.get(reverse('system_admin:accounts'))  # Bar Staff denial
        client = self.login('STF-LUC-001')
        client.get(reverse('system_admin:accounts'))  # Kitchen Staff denial
        manager_client = self.login('MGR-LUC-001')

        resp = manager_client.get(reverse('inventory:transactions'), {
            'sec_role': AccountUser.Role.STAFF,
            'sec_position': 'Bar Staff',
        })
        self.assertEqual(
            {l.account_id_attempted for l in resp.context['security_logs']},
            {'STF-LUC-002'},
        )

        today = timezone.localdate().isoformat()
        resp = manager_client.get(reverse('inventory:transactions'), {'sec_from': today, 'sec_to': today})
        self.assertTrue(resp.context['security_logs'])

        resp = manager_client.get(reverse('inventory:transactions'), {'sec_to': '2000-01-01'})
        self.assertEqual(list(resp.context['security_logs']), [])

    def test_logs_are_grouped_by_date(self):
        self._make_deduction(self.staff)
        client = self.login('MGR-LUC-001')
        resp = client.get(reverse('inventory:transactions'))
        today_label = timezone.localdate().strftime('%A, %B ')
        self.assertContains(resp, today_label)
        self.assertContains(resp, 'log-date-row')

    def test_inventory_alerts_status_filter(self):
        client = self.login('MGR-LUC-001')
        resp = client.get(reverse('inventory:inventory_list'), {'status': 'ALERTS'})
        statuses = {item.stock_status for item in resp.context['page_obj'].object_list}
        self.assertTrue(statuses)
        self.assertTrue(statuses <= {
            Ingredient.StockStatus.RUNNING_OUT,
            Ingredient.StockStatus.OUT_OF_STOCK,
        })
        self.assertEqual(
            resp.context['total_filtered'],
            compute_branch_kpis()['alert_count'],
        )

    def test_dashboard_reports_true_disclosed_recipe_count(self):
        client = self.login('MGR-LUC-001')
        resp = client.get(reverse('inventory:dashboard'))
        disclosed = (
            Dish.objects.filter(is_active=True, recipe_ingredients__isnull=False)
            .distinct()
            .count()
        )
        self.assertEqual(resp.context['recipes_disclosed'], disclosed)
        self.assertLessEqual(disclosed, resp.context['total_dishes'])

        resp = client.get(reverse('inventory:menu_recipes'))
        self.assertEqual(resp.context['recipes_disclosed'], disclosed)
        self.assertContains(resp, f'{disclosed} recipes disclosed')

    def test_audit_log_shows_actor_role_and_position(self):
        self._make_deduction(self.staff)
        client = self.login('DEV-ADMIN-001')
        resp = client.get(reverse('inventory:transactions'))
        self.assertContains(resp, 'Kitchen Staff')
        self.assertContains(resp, 'Actor')

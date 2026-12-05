import json
from decimal import Decimal
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import AccountUser, SecurityAuditLog
from inventory.models import DeductionTransaction, Dish, Ingredient, InventoryAuditLog
from inventory.services import (
    InventoryOperationError,
    calculate_dish_order_requirements,
    commit_ingredient_deduction,
    compute_branch_kpis,
    reverse_deduction_transaction,
)


class GerrysLucenaAcceptanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('seed_lucena_data')

    def test_seeded_branch_kpis_match_design_specs(self):
        kpis = compute_branch_kpis()
        self.assertEqual(kpis['total_items'], 97)
        self.assertEqual(kpis['total_value'], Decimal('375691.50'))
        self.assertEqual(kpis['healthy_count'], 85)
        self.assertEqual(kpis['running_out_count'], 10)
        self.assertEqual(kpis['out_of_stock_count'], 2)

    def test_four_sizzling_sisig_calculation_matches_418_56(self):
        sisig = Dish.objects.get(name='Sizzling Sisig')
        calc = calculate_dish_order_requirements({sisig.id: 4})
        self.assertEqual(calc['total_dish_orders'], 4)
        self.assertEqual(calc['total_ingredient_cost'], Decimal('418.56'))
        self.assertTrue(calc['all_sufficient'])

    def test_duplicate_confirm_submit_deducts_stock_only_once(self):
        staff = AccountUser.objects.get(account_id='STF-LUC-001')
        sisig = Dish.objects.get(name='Sizzling Sisig')
        pork_mask = Ingredient.objects.get(item_code='LUC-MT-02')
        initial_stock = pork_mask.stock_on_hand
        token = 'f' * 32

        first = commit_ingredient_deduction(staff, {sisig.id: 1}, idempotency_key=token)
        second = commit_ingredient_deduction(staff, {sisig.id: 1}, idempotency_key=token)

        self.assertEqual(first.id, second.id)
        self.assertEqual(DeductionTransaction.objects.count(), 1)
        pork_mask.refresh_from_db()
        self.assertEqual(pork_mask.stock_on_hand, initial_stock - Decimal('0.300'))

        # Another account cannot replay a token to read or reuse someone else's transaction.
        bar_staff = AccountUser.objects.get(account_id='STF-LUC-002')
        with self.assertRaises(InventoryOperationError):
            commit_ingredient_deduction(bar_staff, {sisig.id: 1}, idempotency_key=token)

    def test_confirm_form_token_survives_double_post(self):
        client = Client()
        client.force_login(AccountUser.objects.get(account_id='STF-LUC-001'))
        sisig = Dish.objects.get(name='Sizzling Sisig')
        token = 'a' * 32

        client.post(
            reverse('inventory:update_order_quantities_api'),
            data=json.dumps({'action': 'set', 'dish_id': sisig.id, 'quantity': 1}),
            content_type='application/json',
        )
        client.post(reverse('inventory:deduct_ingredients'), {'deduct_token': token})
        client.post(reverse('inventory:deduct_ingredients'), {'deduct_token': token})

        self.assertEqual(DeductionTransaction.objects.count(), 1)

    def test_atomic_deduction_and_one_time_reversal(self):
        staff = AccountUser.objects.get(account_id='STF-LUC-001')
        sisig = Dish.objects.get(name='Sizzling Sisig')
        pork_mask = Ingredient.objects.get(item_code='LUC-MT-02')
        initial_stock = pork_mask.stock_on_hand  # 31.000 kg

        # Deduct 4 orders of Sizzling Sisig (1.200 kg Pork Mask)
        txn = commit_ingredient_deduction(staff, {sisig.id: 4})
        pork_mask.refresh_from_db()
        self.assertEqual(pork_mask.stock_on_hand, initial_stock - Decimal('1.200'))

        # Reversal without a valid reason must be blocked
        with self.assertRaises(InventoryOperationError):
            reverse_deduction_transaction(staff, txn.id, reason='no')

        # First reversal restores exact stock
        reverse_deduction_transaction(staff, txn.id, reason='Test accidental entry')
        pork_mask.refresh_from_db()
        self.assertEqual(pork_mask.stock_on_hand, initial_stock)

        # Second reversal of same transaction must be blocked (Business Rule 12)
        with self.assertRaises(InventoryOperationError):
            reverse_deduction_transaction(staff, txn.id, reason='Duplicate attempt')

    def test_rbac_blocks_staff_from_manager_endpoints_and_logs_403(self):
        client = Client()
        kitchen_staff = AccountUser.objects.get(account_id='STF-LUC-001')
        bar_staff = AccountUser.objects.get(account_id='STF-LUC-002')

        # Business Rule 3: Kitchen Staff and Bar Staff share identical capabilities and group permissions
        self.assertEqual(kitchen_staff.allowed_capabilities, bar_staff.allowed_capabilities)
        self.assertTrue(kitchen_staff.groups.filter(name='Branch Staff').exists())
        self.assertTrue(bar_staff.groups.filter(name='Branch Staff').exists())

        client.force_login(kitchen_staff)

        # Staff cannot create inventory items
        resp_add = client.post(reverse('inventory:ingredient_create'), {
            'item_code': 'LUC-TEST-99',
            'name': 'Unauthorized Item',
            'department': 1,
            'unit': 'kg',
            'stock_on_hand': '10',
            'minimum_par': '5',
            'average_price': '100',
        })
        self.assertEqual(resp_add.status_code, 403)

        # Staff cannot edit or delete existing inventory items
        item = Ingredient.objects.first()
        resp_edit = client.post(reverse('inventory:ingredient_edit', args=[item.id]), {
            'item_code': item.item_code,
            'name': item.name,
            'department': item.department_id,
            'unit': item.unit,
            'stock_on_hand': '999',
            'minimum_par': str(item.minimum_par),
            'average_price': str(item.average_price),
        })
        self.assertEqual(resp_edit.status_code, 403)

        resp_del = client.post(reverse('inventory:ingredient_delete', args=[item.id]))
        self.assertEqual(resp_del.status_code, 403)

        # Staff cannot edit disclosed recipes
        sisig = Dish.objects.get(name='Sizzling Sisig')
        resp_recipe = client.post(reverse('inventory:recipe_update', args=[sisig.id]), {
            'ingredient_id[]': ['1'],
            'quantity_required[]': ['0.5'],
        })
        self.assertEqual(resp_recipe.status_code, 403)

        # Verify SecurityAuditLog recorded the 403 violations
        self.assertGreaterEqual(
            SecurityAuditLog.objects.filter(
                event_type=SecurityAuditLog.EventType.ACCESS_DENIED,
                account_id_attempted='STF-LUC-001',
            ).count(),
            4,
        )

    def test_business_rule_2_admin_portal_isolation_and_public_registration_block(self):
        client = Client()

        # Public registration routes are blocked with 403 and audited
        resp_reg = client.get(reverse('accounts:register'))
        self.assertEqual(resp_reg.status_code, 403)
        self.assertTrue(
            SecurityAuditLog.objects.filter(event_type=SecurityAuditLog.EventType.REGISTRATION_BLOCKED).exists()
        )

        # Store Manager has Store Manager group permissions, NOT developer admin portal access
        manager = AccountUser.objects.get(account_id='MGR-LUC-001')
        self.assertTrue(manager.groups.filter(name='Store Manager').exists())
        self.assertFalse(manager.is_staff)
        self.assertFalse(manager.is_superuser)

        client.force_login(manager)
        resp_mgr_admin = client.get('/secure-branch-admin/')
        self.assertEqual(resp_mgr_admin.status_code, 403)

        # System Developer Admin can access /secure-branch-admin/
        dev_admin = AccountUser.objects.get(account_id='DEV-ADMIN-001')
        client.force_login(dev_admin)
        resp_dev_admin = client.get('/secure-branch-admin/')
        self.assertEqual(resp_dev_admin.status_code, 200)

    def test_mid_session_deactivated_user_is_revoked(self):
        client = Client()
        staff = AccountUser.objects.get(account_id='STF-LUC-002')
        client.force_login(staff)

        # Active user can load dashboard
        self.assertEqual(client.get(reverse('inventory:dashboard')).status_code, 200)

        # Deactivate user mid-session
        staff.is_active = False
        staff.save(update_fields=['is_active'])

        resp = client.get(reverse('inventory:dashboard'))
        self.assertEqual(resp.status_code, 302)
        self.assertIn('/accounts/login/', resp['Location'])

    def test_system_admin_area_is_restricted_to_system_admin(self):
        client = Client()
        client.force_login(AccountUser.objects.get(account_id='MGR-LUC-001'))

        self.assertEqual(client.get(reverse('system_admin:dashboard')).status_code, 403)
        self.assertEqual(client.get(reverse('system_admin:accounts')).status_code, 403)

        admin = AccountUser.objects.get(account_id='DEV-ADMIN-001')
        self.assertTrue(admin.is_system_admin)
        client.force_login(admin)
        resp = client.get(reverse('system_admin:dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['transaction_total'], 0)

    def test_system_admin_provisions_account_and_new_staff_can_sign_in(self):
        client = Client()
        client.force_login(AccountUser.objects.get(account_id='DEV-ADMIN-001'))

        resp = client.post(reverse('system_admin:account_create'), {
            'account_id': 'STF-LUC-004',
            'full_name': 'Verification Staff',
            'role': AccountUser.Role.STAFF,
            'job_position': 'Kitchen Staff',
            'password': 'Verifier#Lucena2026',
            'is_active': 'on',
        })
        self.assertEqual(resp.status_code, 302)

        created = AccountUser.objects.get(account_id='STF-LUC-004')
        self.assertEqual(created.role, AccountUser.Role.STAFF)
        self.assertTrue(created.check_password('Verifier#Lucena2026'))
        self.assertTrue(
            SecurityAuditLog.objects.filter(
                event_type=SecurityAuditLog.EventType.ACCOUNT_PROVISIONED,
                account_id_attempted='DEV-ADMIN-001',
            ).exists()
        )

        staff_client = Client()
        self.assertTrue(staff_client.login(username='STF-LUC-004', password='Verifier#Lucena2026'))
        self.assertEqual(staff_client.get(reverse('inventory:dashboard')).status_code, 200)

    def test_insufficient_stock_blocks_the_whole_deduction(self):
        staff = AccountUser.objects.get(account_id='STF-LUC-001')
        sisig = Dish.objects.get(name='Sizzling Sisig')
        before = {i.item_code: i.stock_on_hand for i in Ingredient.objects.all()}

        with self.assertRaises(InventoryOperationError):
            commit_ingredient_deduction(staff, {sisig.id: 999})

        self.assertEqual(DeductionTransaction.objects.count(), 0)
        self.assertEqual({i.item_code: i.stock_on_hand for i in Ingredient.objects.all()}, before)

    def test_manager_can_add_edit_and_delete_ingredient_with_audit(self):
        manager = AccountUser.objects.get(account_id='MGR-LUC-001')
        client = Client()
        client.force_login(manager)

        client.post(reverse('inventory:ingredient_create'), {
            'item_code': 'luc-tst-01',
            'name': 'Test Calamansi',
            'department': Ingredient.objects.first().department_id,
            'unit': 'KG',
            'stock_on_hand': '5',
            'minimum_par': '2',
            'average_price': '30',
        })
        item = Ingredient.objects.get(item_code='LUC-TST-01')
        self.assertEqual(item.unit, 'kg')
        self.assertTrue(InventoryAuditLog.objects.filter(action_type=InventoryAuditLog.ActionType.ADD_ITEM, target_label__contains='LUC-TST-01').exists())

        client.post(reverse('inventory:ingredient_edit', args=[item.id]), {
            'item_code': 'LUC-TST-01',
            'name': 'Test Calamansi',
            'department': item.department_id,
            'unit': 'kg',
            'stock_on_hand': '9.5',
            'minimum_par': '2',
            'average_price': '32',
        })
        item.refresh_from_db()
        self.assertEqual(item.stock_on_hand, Decimal('9.500'))
        self.assertTrue(InventoryAuditLog.objects.filter(action_type=InventoryAuditLog.ActionType.EDIT_ITEM, target_label__contains='LUC-TST-01').exists())

        client.post(reverse('inventory:ingredient_delete', args=[item.id]))
        self.assertFalse(Ingredient.objects.filter(item_code='LUC-TST-01').exists())
        self.assertTrue(InventoryAuditLog.objects.filter(action_type=InventoryAuditLog.ActionType.DELETE_ITEM, target_label__contains='LUC-TST-01').exists())

    def test_deduction_flow_shows_success_toast_and_clears_the_order_queue(self):
        client = Client()
        client.force_login(AccountUser.objects.get(account_id='STF-LUC-001'))
        sisig = Dish.objects.get(name='Sizzling Sisig')

        client.post(
            reverse('inventory:update_order_quantities_api'),
            data=json.dumps({'action': 'set', 'dish_id': sisig.id, 'quantity': 2}),
            content_type='application/json',
        )
        resp = client.post(reverse('inventory:deduct_ingredients'), {'deduct_token': 'b' * 32}, follow=True)

        self.assertContains(resp, 'Stock deducted successfully')
        self.assertEqual(client.session.get('queued_dish_orders'), {})
        self.assertEqual(DeductionTransaction.objects.count(), 1)

    def test_system_admin_login_lands_on_the_analytics_dashboard(self):
        client = Client()
        resp = client.post(reverse('accounts:login'), {
            'account_id': 'DEV-ADMIN-001',
            'password': 'DevAdminLucena#2026',
        })
        self.assertRedirects(resp, reverse('system_admin:dashboard'))

    def test_transaction_filters_by_status_and_total_cost_range(self):
        manager = AccountUser.objects.get(account_id='MGR-LUC-001')
        sisig = Dish.objects.get(name='Sizzling Sisig')

        completed = commit_ingredient_deduction(manager, {sisig.id: 1})
        reversed_txn = commit_ingredient_deduction(manager, {sisig.id: 2})
        reverse_deduction_transaction(manager, reversed_txn.id, reason='Filter coverage test')

        client = Client()
        client.force_login(manager)

        resp = client.get(reverse('inventory:transactions'), {'txn_status': 'REVERSED'})
        self.assertEqual(list(resp.context['transactions']), [reversed_txn])

        resp = client.get(reverse('inventory:transactions'), {'txn_q': completed.reference_code})
        self.assertEqual(list(resp.context['transactions']), [completed])

        resp = client.get(reverse('inventory:transactions'), {'total_min': '1.00', 'total_max': '105.00'})
        self.assertEqual(list(resp.context['transactions']), [completed])

        resp = client.get(reverse('inventory:transactions'), {'total_min': '900.00'})
        self.assertEqual(list(resp.context['transactions']), [])

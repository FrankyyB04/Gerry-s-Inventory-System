from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
import uuid
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_GET, require_POST

from accounts.decorators import capability_required, manager_required
from accounts.models import AccountUser, SecurityAuditLog
from accounts.permissions import RBAC_POLICY_SUMMARY
from .forms import IngredientForm
from .models import (
    DeductionTransaction,
    Department,
    Dish,
    Ingredient,
    InventoryAuditLog,
    MenuCategory,
    RecipeIngredient,
)
from .exports import (
    EXPORT_MAX_AUDIT_LOGS,
    EXPORT_MAX_TRANSACTIONS,
    build_transactions_workbook,
    excel_response,
    _pdf_response,
)
from .services import (
    InventoryOperationError,
    calculate_dish_order_requirements,
    commit_ingredient_deduction,
    compute_branch_kpis,
    reverse_deduction_transaction,
)


def group_logs_by_date(rows):
    """Group date-ordered log rows into [{date, logs}] for date-separated tables."""
    groups = []
    for row in rows:
        day = timezone.localtime(row.created_at).date()
        if not groups or groups[-1]['date'] != day:
            groups.append({'date': day, 'logs': []})
        groups[-1]['logs'].append(row)
    return groups


def _queued_order_map(raw) -> dict[int, int]:
    """Normalises the session order queue, ignoring any malformed entry."""
    order_map = {}
    if not isinstance(raw, dict):
        return order_map
    for dish_key, quantity in raw.items():
        try:
            dish_id = int(dish_key)
            qty = int(quantity)
        except (TypeError, ValueError):
            continue
        if qty > 0:
            order_map[dish_id] = qty
    return order_map


def _audit_blocked(request, action_type, target_label, summary):
    """
    Records a rejected inventory operation so failed attempts are traceable.
    Never let audit bookkeeping break the user-facing flow.
    """
    try:
        InventoryAuditLog.objects.create(
            action_type=action_type,
            actor=request.user,
            target_label=str(target_label)[:180],
            summary=str(summary),
        )
    except Exception:
        pass


def _group_logs_by_date(rows):
    return group_logs_by_date(rows)


def root_redirect_view(request):
    if request.user.is_authenticated:
        if request.user.is_system_admin:
            return redirect('system_admin:dashboard')
        return redirect('inventory:dashboard')
    return redirect('accounts:login')


@capability_required('view_dashboard')
@require_GET
def dashboard_view(request):
    """
    Role-adaptive Dashboard (M1 Store Manager / S1 Kitchen & Bar Staff):
    - Displays live SM City Lucena inventory valuation, stock health, department breakdown, and alerts.
    - Filters Live Stock Health panel by department group.
    """
    kpis = compute_branch_kpis()
    request._branch_kpis = kpis
    total_dishes = Dish.objects.filter(is_active=True).count()
    recipes_disclosed = (
        Dish.objects.filter(is_active=True, recipe_ingredients__isnull=False)
        .distinct()
        .count()
    )
    total_categories = MenuCategory.objects.count()

    live_filter = request.GET.get('live_dept', 'meat_seafood').strip()
    live_qs = Ingredient.objects.select_related('department').all()

    if live_filter == 'meat_seafood':
        live_qs = live_qs.filter(department__code__in=['MT', 'SF'])
        live_filter_label = 'All live stock (meat, poultry & seafood)'
        live_sync_note = 'Synced with Meat, Poultry & Seafood stock'
    elif live_filter == 'all':
        live_filter_label = 'All branch departments'
        live_sync_note = 'Synced with SM City Lucena full branch stock'
    else:
        dept = Department.objects.filter(code=live_filter).first()
        if dept:
            live_qs = live_qs.filter(department=dept)
            live_filter_label = dept.name
            live_sync_note = f'Synced with {dept.name} stock'
        else:
            live_qs = live_qs.filter(department__code__in=['MT', 'SF'])
            live_filter_label = 'All live stock (meat, poultry & seafood)'
            live_sync_note = 'Synced with Meat, Poultry & Seafood stock'

    live_items_all = list(live_qs)
    live_items_sorted = sorted(
        live_items_all,
        key=lambda x: (
            0 if x.stock_status == Ingredient.StockStatus.OUT_OF_STOCK else (
                1 if x.stock_status == Ingredient.StockStatus.RUNNING_OUT else 2
            ),
            x.par_percentage,
            x.item_code,
        )
    )[:4]

    departments = Department.objects.all()

    context = {
        'active_nav': 'dashboard',
        'breadcrumb_label': 'Dashboard',
        'kpis': kpis,
        'total_dishes': total_dishes,
        'recipes_disclosed': recipes_disclosed,
        'total_categories': total_categories,
        'live_items': live_items_sorted,
        'live_filter': live_filter,
        'live_filter_label': live_filter_label,
        'live_sync_note': live_sync_note,
        'departments': departments,
    }
    return render(request, 'inventory/dashboard.html', context)


@capability_required('view_inventory')
@require_GET
def inventory_list_view(request):
    """
    Raw Ingredients & Branch Inventory (M2 Manager / S2 Staff):
    - Search by ingredient name, bar item, or item code.
    - Filter by department and stock status.
    - Store Manager sees Add/Edit/Delete controls; Staff gets read-only monitoring.
    """
    kpis = compute_branch_kpis()
    request._branch_kpis = kpis
    search_q = request.GET.get('q', '').strip()
    dept_filter = request.GET.get('department', '').strip()
    status_filter = request.GET.get('status', '').strip()

    qs = Ingredient.objects.select_related('department').all()

    if search_q:
        qs = qs.filter(Q(name__icontains=search_q) | Q(item_code__icontains=search_q))

    if dept_filter:
        qs = qs.filter(department__code=dept_filter)

    items = list(qs)
    if status_filter == 'ALERTS':
        # Combined alert view used by the dashboard KPIs and notification popover.
        items = [
            i for i in items
            if i.stock_status in (
                Ingredient.StockStatus.RUNNING_OUT,
                Ingredient.StockStatus.OUT_OF_STOCK,
            )
        ]
    elif status_filter in (
        Ingredient.StockStatus.IN_STOCK,
        Ingredient.StockStatus.RUNNING_OUT,
        Ingredient.StockStatus.OUT_OF_STOCK,
    ):
        items = [i for i in items if i.stock_status == status_filter]

    paginator = Paginator(items, 8)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)

    context = {
        'active_nav': 'inventory',
        'breadcrumb_label': 'Inventory',
        'kpis': kpis,
        'page_obj': page_obj,
        'total_filtered': len(items),
        'departments': Department.objects.all(),
        'search_q': search_q,
        'dept_filter': dept_filter,
        'status_filter': status_filter,
        'add_form': IngredientForm(),
    }
    return render(request, 'inventory/inventory_list.html', context)


@manager_required
@capability_required('add_ingredient', manager_only=True)
@require_POST
def ingredient_create_view(request):
    """Store Manager exclusive (Business Rule 14): Add new ingredient record."""
    form = IngredientForm(request.POST)
    if form.is_valid():
        item = form.save()
        InventoryAuditLog.objects.create(
            action_type=InventoryAuditLog.ActionType.ADD_ITEM,
            actor=request.user,
            target_label=f"{item.name} ({item.item_code})",
            summary=f"Added ingredient with {item.display_stock_qty} {item.unit} on hand, min par {item.display_min_par} {item.unit}, avg price ₱{item.average_price:,.2f}.",
        )
        messages.success(request, f"Added '{item.name}' ({item.item_code}) to SM City Lucena inventory.")
    else:
        error_text = "; ".join(
            f"{field}: {', '.join(errs)}" for field, errs in form.errors.items()
        )
        _audit_blocked(
            request,
            InventoryAuditLog.ActionType.VALIDATION_BLOCKED,
            request.POST.get('item_code') or 'New ingredient form',
            f"Rejected new ingredient: {error_text}",
        )
        messages.error(request, f"Could not add ingredient — {error_text}")
    return redirect('inventory:inventory_list')


@manager_required
@capability_required('change_ingredient', manager_only=True)
@require_POST
def ingredient_edit_view(request, pk: int):
    """Store Manager exclusive (Business Rule 14): Edit existing ingredient record & replenish stock."""
    item = get_object_or_404(Ingredient, pk=pk)
    old_qty = item.display_stock_qty
    old_price = item.average_price
    form = IngredientForm(request.POST, instance=item)
    if form.is_valid():
        updated = form.save()
        InventoryAuditLog.objects.create(
            action_type=InventoryAuditLog.ActionType.EDIT_ITEM,
            actor=request.user,
            target_label=f"{updated.name} ({updated.item_code})",
            summary=(
                f"Updated stock from {old_qty} to {updated.display_stock_qty} {updated.unit}; "
                f"min par {updated.display_min_par} {updated.unit}; avg price ₱{old_price:,.2f} -> ₱{updated.average_price:,.2f}."
            ),
        )
        messages.success(request, f"Updated '{updated.name}' ({updated.item_code}).")
    else:
        error_text = "; ".join(
            f"{field}: {', '.join(errs)}" for field, errs in form.errors.items()
        )
        _audit_blocked(
            request,
            InventoryAuditLog.ActionType.VALIDATION_BLOCKED,
            f"{item.name} ({item.item_code})",
            f"Rejected ingredient update: {error_text}",
        )
        messages.error(request, f"Could not update ingredient — {error_text}")
    return redirect('inventory:inventory_list')


@manager_required
@capability_required('delete_ingredient', manager_only=True)
@require_POST
def ingredient_delete_view(request, pk: int):
    """Store Manager exclusive (Business Rule 14): Delete ingredient record if not locked in active recipes/transactions."""
    item = get_object_or_404(Ingredient, pk=pk)
    label = f"{item.name} ({item.item_code})"
    try:
        item.delete()
        InventoryAuditLog.objects.create(
            action_type=InventoryAuditLog.ActionType.DELETE_ITEM,
            actor=request.user,
            target_label=label,
            summary=f"Deleted ingredient record {label} from SM City Lucena inventory.",
        )
        messages.success(request, f"Deleted '{label}' from inventory.")
    except IntegrityError:
        _audit_blocked(
            request,
            InventoryAuditLog.ActionType.DELETE_BLOCKED,
            label,
            f"Deletion blocked because {label} is referenced by disclosed recipes or historical deduction logs.",
        )
        messages.error(
            request,
            f"Cannot delete '{label}' because it is referenced in disclosed dish recipes or historical deduction logs."
        )
    return redirect('inventory:inventory_list')


@capability_required('calculate_orders')
@require_GET
def dish_orders_view(request):
    """
    Dish Orders & Required Ingredients Calculator (M3 Manager / S3 Staff):
    - Search and filter dishes by category.
    - Set dish order quantities and view calculated ingredient requirements & costs without modifying stock.
    - Review & confirm deduction, or undo/reverse completed transactions.
    """
    search_q = request.GET.get('q', '').strip()
    cat_filter = request.GET.get('category', '').strip()

    order_map = _queued_order_map(request.session.get('queued_dish_orders', {}))

    dishes_qs = Dish.objects.filter(is_active=True).select_related('category').prefetch_related(
        'recipe_ingredients__ingredient'
    )
    if search_q:
        dishes_qs = dishes_qs.filter(Q(name__icontains=search_q) | Q(dish_code__icontains=search_q))
    if cat_filter:
        if cat_filter.isdigit() and MenuCategory.objects.filter(pk=cat_filter).exists():
            dishes_qs = dishes_qs.filter(category_id=cat_filter)
        else:
            cat_filter = ''

    dishes_list = list(dishes_qs)
    for d in dishes_list:
        d.current_order_qty = order_map.get(d.id, 0)

    dishes_list.sort(key=lambda d: (0 if d.current_order_qty > 0 else 1, d.category.display_order, d.name))

    calc = calculate_dish_order_requirements(order_map)
    recent_transactions = DeductionTransaction.objects.select_related('performed_by', 'reversed_by').prefetch_related('items')[:8]

    context = {
        'active_nav': 'dish_orders',
        'breadcrumb_label': 'Dish orders & ingredients',
        'dishes': dishes_list,
        'categories': MenuCategory.objects.all(),
        'search_q': search_q,
        'cat_filter': cat_filter,
        'calc': calc,
        'recent_transactions': recent_transactions,
        # Fresh token per page render: a repeated submit of this page's form is idempotent.
        'deduct_token': uuid.uuid4().hex,
    }
    return render(request, 'inventory/dish_orders.html', context)


@capability_required('calculate_orders')
@require_POST
def update_order_quantities_api(request):
    """
    AJAX endpoint to update dish order quantities in session and recalculate required ingredients
    WITHOUT altering stock on hand (Process & Calculation Contract step 4).
    """
    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'Invalid JSON payload.'}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({'ok': False, 'error': 'Invalid JSON payload.'}, status=400)

    action = payload.get('action', 'set')
    queued = {str(k): v for k, v in _queued_order_map(request.session.get('queued_dish_orders', {})).items()}

    if action == 'clear':
        queued = {}
    else:
        dish_id = str(payload.get('dish_id', '')).strip()
        # The id becomes a session key and later an int() lookup; reject anything that
        # is not a positive numeric id (including huge values SQLite cannot bind).
        if not dish_id.isdigit() or len(dish_id) > 18 or int(dish_id) <= 0:
            return JsonResponse({'ok': False, 'error': 'Invalid dish selection.'}, status=400)
        try:
            qty = max(0, min(999, int(payload.get('quantity', 0))))
        except (ValueError, TypeError):
            return JsonResponse({'ok': False, 'error': 'Invalid dish quantity.'}, status=400)

        if qty > 0:
            queued[dish_id] = qty
        else:
            queued.pop(dish_id, None)

    request.session['queued_dish_orders'] = queued
    request.session.modified = True

    order_map = {int(k): int(v) for k, v in queued.items()}
    calc = calculate_dish_order_requirements(order_map)

    return JsonResponse({
        'ok': True,
        'total_dish_orders': calc['total_dish_orders'],
        'total_ingredient_cost': f"{calc['total_ingredient_cost']:,.2f}",
        'all_sufficient': calc['all_sufficient'],
        'has_orders': calc['has_orders'],
        'selected_dishes': calc['selected_dishes'],
        'requirements': [
            {
                'ingredient_id': r['ingredient_id'],
                'item_code': r['item_code'],
                'name': r['name'],
                'unit': r['unit'],
                'quantity_needed_display': r['quantity_needed_display'],
                'on_hand_display': r['on_hand_display'],
                'avg_price': f"{r['avg_price']:,.2f}",
                'line_cost': f"{r['line_cost']:,.2f}",
                'is_sufficient': r['is_sufficient'],
            }
            for r in calc['requirements']
        ],
    })


@capability_required('deduct_stock')
@require_POST
def deduct_ingredients_view(request):
    """
    Process Flow P4 -> P5:
    Commits confirmed ingredient deduction atomically after re-checking stock sufficiency.
    """
    order_map = _queued_order_map(request.session.get('queued_dish_orders', {}))
    deduct_token = (request.POST.get('deduct_token') or '').strip()
    if len(deduct_token) != 32 or any(ch not in '0123456789abcdef' for ch in deduct_token):
        deduct_token = None

    try:
        txn = commit_ingredient_deduction(request.user, order_map, idempotency_key=deduct_token)
        request.session['queued_dish_orders'] = {}
        request.session.modified = True
        messages.success(
            request,
            f"Stock deducted successfully ({txn.reference_code}). Total issued ingredient cost: ₱{txn.total_ingredient_cost:,.2f}."
        )
    except InventoryOperationError as exc:
        _audit_blocked(
            request,
            InventoryAuditLog.ActionType.DEDUCT_BLOCKED,
            'Deduction attempt',
            f"Stock deduction was blocked: {exc}",
        )
        messages.error(request, str(exc))

    return redirect('inventory:dish_orders')


@capability_required('reverse_deduction')
@require_POST
def reverse_deduction_view(request, txn_id: int):
    """
    Process Flow 10 & Business Rules 11–12:
    Reverses a completed deduction transaction once after user confirmation and audit reason.
    """
    reason = request.POST.get('reversal_reason', '').strip()
    next_url = request.POST.get('next', '').strip()
    try:
        txn = reverse_deduction_transaction(request.user, txn_id, reason=reason)
        messages.success(
            request,
            f"Transaction {txn.reference_code} has been reversed and exact ingredient quantities were restored to stock."
        )
    except InventoryOperationError as exc:
        _audit_blocked(
            request,
            InventoryAuditLog.ActionType.REVERSE_BLOCKED,
            f"Transaction #{txn_id}",
            f"Reversal was blocked: {exc}",
        )
        messages.error(request, str(exc))

    if next_url == 'transactions':
        return redirect('inventory:transactions')
    return redirect('inventory:dish_orders')


@capability_required('view_recipes')
@require_GET
def menu_recipes_view(request):
    """
    Menu & Disclosed Recipes (M4 Store Manager / S4 Staff):
    - Search dishes and filter by menu category.
    - Store Manager can edit disclosed recipe ingredients; Staff view is strictly read-only ('Manager controlled').
    """
    search_q = request.GET.get('q', '').strip()
    cat_filter = request.GET.get('category', '').strip()

    dishes_qs = Dish.objects.filter(is_active=True).select_related('category').prefetch_related(
        'recipe_ingredients__ingredient'
    )
    if search_q:
        dishes_qs = dishes_qs.filter(Q(name__icontains=search_q) | Q(dish_code__icontains=search_q))
    if cat_filter:
        if cat_filter.isdigit() and MenuCategory.objects.filter(pk=cat_filter).exists():
            dishes_qs = dishes_qs.filter(category_id=cat_filter)
        else:
            cat_filter = ''

    total_dishes_count = Dish.objects.filter(is_active=True).count()
    total_categories_count = MenuCategory.objects.count()
    recipes_disclosed = (
        Dish.objects.filter(is_active=True, recipe_ingredients__isnull=False)
        .distinct()
        .count()
    )

    paginator = Paginator(dishes_qs, 8)
    page_obj = paginator.get_page(request.GET.get('page', 1))

    all_ingredients = Ingredient.objects.select_related('department').order_by('name')

    context = {
        'active_nav': 'menu_recipes',
        'breadcrumb_label': 'Menu & recipes',
        'page_obj': page_obj,
        'total_dishes_count': total_dishes_count,
        'recipes_disclosed': recipes_disclosed,
        'total_categories_count': total_categories_count,
        'categories': MenuCategory.objects.all(),
        'all_ingredients': all_ingredients,
        'search_q': search_q,
        'cat_filter': cat_filter,
    }
    return render(request, 'inventory/menu_recipes.html', context)


@manager_required
@capability_required('change_recipe', manager_only=True)
@require_POST
def recipe_update_view(request, dish_id: int):
    """
    Store Manager exclusive (Business Rule 13):
    Updates disclosed recipe ingredients & quantities for a dish atomically.
    """
    dish = get_object_or_404(Dish, pk=dish_id)
    ingredient_ids = request.POST.getlist('ingredient_id[]')
    quantities = request.POST.getlist('quantity_required[]')

    def reject(message):
        _audit_blocked(
            request,
            InventoryAuditLog.ActionType.VALIDATION_BLOCKED,
            f"{dish.name} ({dish.dish_code})",
            f"Rejected recipe update: {message}",
        )
        messages.error(request, message)
        return redirect('inventory:menu_recipes')

    parsed_lines = {}
    for ing_id_raw, qty_raw in zip(ingredient_ids, quantities):
        ing_id_raw = ing_id_raw.strip()
        qty_raw = qty_raw.strip()
        if not ing_id_raw or not qty_raw:
            continue
        try:
            ing_id = int(ing_id_raw)
            qty = Decimal(qty_raw)
        except (ValueError, InvalidOperation):
            return reject("Invalid ingredient or quantity value in recipe form.")

        # Reject NaN/Infinity before comparing: Decimal('NaN') comparisons raise
        # InvalidOperation, and an infinite quantity cannot be stored in the field.
        if not qty.is_finite() or qty > Decimal('99999999.9999'):
            return reject("Invalid ingredient or quantity value in recipe form.")

        qty = qty.quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
        if qty <= Decimal('0'):
            return reject("Recipe ingredient quantities must be greater than zero.")

        parsed_lines[ing_id] = parsed_lines.get(ing_id, Decimal('0')) + qty
        if parsed_lines[ing_id] > Decimal('99999999.9999'):
            return reject("Invalid ingredient or quantity value in recipe form.")

    if not parsed_lines:
        return reject("A disclosed dish recipe must include at least one raw ingredient.")

    valid_ingredients = {
        ing.id: ing for ing in Ingredient.objects.filter(id__in=parsed_lines.keys())
    }
    if len(valid_ingredients) != len(parsed_lines):
        messages.error(request, "One or more selected ingredients could not be found.")
        return redirect('inventory:menu_recipes')

    with transaction.atomic():
        dish.recipe_ingredients.all().delete()
        for ing_id, qty in parsed_lines.items():
            RecipeIngredient.objects.create(
                dish=dish,
                ingredient=valid_ingredients[ing_id],
                quantity_required=qty,
            )

        InventoryAuditLog.objects.create(
            action_type=InventoryAuditLog.ActionType.EDIT_RECIPE,
            actor=request.user,
            target_label=f"{dish.name} ({dish.dish_code})",
            summary=f"Updated disclosed recipe ({len(parsed_lines)} ingredient(s); est. cost ₱{dish.estimated_recipe_cost:,.2f}).",
        )

    messages.success(request, f"Updated disclosed recipe for '{dish.name}'.")
    return redirect('inventory:menu_recipes')


def _parse_date_param(value):
    return parse_date(value) if value else None


def _role_choices():
    return [('', 'All roles')] + list(AccountUser.Role.choices)


def _position_choices():
    """Job positions currently assigned plus any recorded historically in logs."""
    positions = set(
        AccountUser.objects.exclude(job_position='')
        .values_list('job_position', flat=True)
        .distinct()
    )
    positions.update(
        InventoryAuditLog.objects.exclude(actor_job_position='')
        .values_list('actor_job_position', flat=True)
        .distinct()
    )
    positions.update(
        SecurityAuditLog.objects.exclude(actor_job_position='')
        .values_list('actor_job_position', flat=True)
        .distinct()
    )
    return [('', 'All positions')] + [(p, p) for p in sorted(positions)]


def _parse_decimal_param(value):
    if not value:
        return None
    try:
        parsed = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        return None
    # NaN/Infinity are accepted by Decimal() but rejected by the DecimalField
    # lookup, so treat them as absent filters instead of raising a 500.
    if not parsed.is_finite():
        return None
    return parsed


def _build_transactions_context(request, *, txn_limit: int = 50, audit_limit: int = 60):
    txn_q = request.GET.get('txn_q', '').strip()
    txn_status = request.GET.get('txn_status', '').strip()
    txn_role = request.GET.get('txn_role', '').strip()
    txn_position = request.GET.get('txn_position', '').strip()
    txn_from = request.GET.get('txn_from', '').strip()
    txn_to = request.GET.get('txn_to', '').strip()
    total_min = request.GET.get('total_min', '').strip()
    total_max = request.GET.get('total_max', '').strip()

    transactions = DeductionTransaction.objects.select_related(
        'performed_by', 'reversed_by'
    ).prefetch_related('items')

    if txn_q:
        transactions = transactions.filter(
            Q(reference_code__icontains=txn_q)
            | Q(performed_by__full_name__icontains=txn_q)
            | Q(performed_by__account_id__icontains=txn_q)
        )
    if txn_status == 'COMPLETED':
        transactions = transactions.filter(is_reversed=False)
    elif txn_status == 'REVERSED':
        transactions = transactions.filter(is_reversed=True)

    valid_roles = {choice for choice, _label in AccountUser.Role.choices}
    if txn_role in valid_roles:
        transactions = transactions.filter(performed_by__role=txn_role)
    else:
        txn_role = ''
    if txn_position:
        transactions = transactions.filter(performed_by__job_position=txn_position)

    parsed_from = _parse_date_param(txn_from)
    parsed_to = _parse_date_param(txn_to)
    if parsed_from:
        transactions = transactions.filter(created_at__date__gte=parsed_from)
    if parsed_to:
        transactions = transactions.filter(created_at__date__lte=parsed_to)

    parsed_min = _parse_decimal_param(total_min)
    parsed_max = _parse_decimal_param(total_max)
    if parsed_min is not None:
        transactions = transactions.filter(total_ingredient_cost__gte=parsed_min)
    if parsed_max is not None:
        transactions = transactions.filter(total_ingredient_cost__lte=parsed_max)

    transactions = list(transactions[:txn_limit])

    audit_action = request.GET.get('audit_action', '').strip()
    audit_q = request.GET.get('audit_q', '').strip()
    audit_role = request.GET.get('audit_role', '').strip()
    audit_position = request.GET.get('audit_position', '').strip()
    audit_from = request.GET.get('audit_from', '').strip()
    audit_to = request.GET.get('audit_to', '').strip()

    audit_logs = InventoryAuditLog.objects.select_related('actor')
    if audit_action in {choice for choice, _label in InventoryAuditLog.ActionType.choices}:
        audit_logs = audit_logs.filter(action_type=audit_action)
    else:
        audit_action = ''
    if audit_q:
        audit_logs = audit_logs.filter(
            Q(target_label__icontains=audit_q)
            | Q(summary__icontains=audit_q)
            | Q(actor__full_name__icontains=audit_q)
            | Q(actor__account_id__icontains=audit_q)
        )
    if audit_role in valid_roles:
        audit_logs = audit_logs.filter(Q(actor_role=audit_role) | Q(actor__role=audit_role))
    else:
        audit_role = ''
    if audit_position:
        audit_logs = audit_logs.filter(Q(actor_job_position=audit_position) | Q(actor__job_position=audit_position))
    parsed_audit_from = _parse_date_param(audit_from)
    parsed_audit_to = _parse_date_param(audit_to)
    if parsed_audit_from:
        audit_logs = audit_logs.filter(created_at__date__gte=parsed_audit_from)
    if parsed_audit_to:
        audit_logs = audit_logs.filter(created_at__date__lte=parsed_audit_to)
    audit_logs = list(audit_logs[:audit_limit])

    can_view_security = request.user.has_capability('view_security_audit')
    security_logs = []
    sec_event = sec_q = sec_role = sec_position = sec_from = sec_to = ''
    if can_view_security:
        sec_event = request.GET.get('sec_event', '').strip()
        sec_q = request.GET.get('sec_q', '').strip()
        sec_role = request.GET.get('sec_role', '').strip()
        sec_position = request.GET.get('sec_position', '').strip()
        sec_from = request.GET.get('sec_from', '').strip()
        sec_to = request.GET.get('sec_to', '').strip()

        security_logs = SecurityAuditLog.objects.select_related('user')
        if sec_event in {choice for choice, _label in SecurityAuditLog.EventType.choices}:
            security_logs = security_logs.filter(event_type=sec_event)
        else:
            sec_event = ''
        if sec_q:
            security_logs = security_logs.filter(
                Q(account_id_attempted__icontains=sec_q)
                | Q(detail__icontains=sec_q)
                | Q(ip_address__icontains=sec_q)
            )
        if sec_role in valid_roles:
            security_logs = security_logs.filter(Q(actor_role=sec_role) | Q(user__role=sec_role))
        else:
            sec_role = ''
        if sec_position:
            security_logs = security_logs.filter(Q(actor_job_position=sec_position) | Q(user__job_position=sec_position))
        parsed_sec_from = _parse_date_param(sec_from)
        parsed_sec_to = _parse_date_param(sec_to)
        if parsed_sec_from:
            security_logs = security_logs.filter(created_at__date__gte=parsed_sec_from)
        if parsed_sec_to:
            security_logs = security_logs.filter(created_at__date__lte=parsed_sec_to)
        security_logs = list(security_logs[:60])

    return {
        'transactions': transactions,
        'txn_date_groups': _group_logs_by_date(transactions),
        'audit_logs': audit_logs,
        'audit_date_groups': _group_logs_by_date(audit_logs),
        'can_view_security': can_view_security,
        'security_logs': security_logs,
        'security_date_groups': _group_logs_by_date(security_logs),
        'rbac_policy_summary': RBAC_POLICY_SUMMARY if can_view_security else [],
        'audit_action_choices': InventoryAuditLog.ActionType.choices,
        'security_event_choices': SecurityAuditLog.EventType.choices,
        'role_choices': _role_choices(),
        'position_choices': _position_choices(),
        'filters': {
            'txn_q': txn_q, 'txn_status': txn_status, 'txn_role': txn_role, 'txn_position': txn_position,
            'txn_from': txn_from, 'txn_to': txn_to, 'total_min': total_min, 'total_max': total_max,
            'audit_action': audit_action, 'audit_q': audit_q, 'audit_role': audit_role, 'audit_position': audit_position,
            'audit_from': audit_from, 'audit_to': audit_to,
            'sec_event': sec_event, 'sec_q': sec_q, 'sec_role': sec_role, 'sec_position': sec_position,
            'sec_from': sec_from, 'sec_to': sec_to,
        },
    }


@capability_required('view_transactions')
@require_GET
def transactions_history_view(request):
    ctx = _build_transactions_context(request)
    return render(request, 'inventory/transactions.html', {
        'active_nav': 'transactions',
        'breadcrumb_label': 'Transactions & audit log',
        **ctx,
    })


@capability_required('view_transactions')
@require_GET
def transactions_export_view(request):
    fmt = request.GET.get('format', '').lower().strip()
    if fmt not in {'pdf', 'excel'}:
        return HttpResponseBadRequest('Unsupported export format.')
    ctx = _build_transactions_context(
        request,
        txn_limit=EXPORT_MAX_TRANSACTIONS,
        audit_limit=EXPORT_MAX_AUDIT_LOGS,
    )
    generated_at = timezone.localtime()
    stamp = generated_at.strftime('%Y%m%d-%H%M')
    filters = ctx['filters']
    active_filters = [f"{k}={v}" for k, v in filters.items() if v]
    filters_label = 'Filters: ' + (', '.join(active_filters) if active_filters else 'All records (current export scope)')
    if len(ctx['transactions']) >= EXPORT_MAX_TRANSACTIONS or len(ctx['audit_logs']) >= EXPORT_MAX_AUDIT_LOGS:
        filters_label += f" [Capped at {EXPORT_MAX_TRANSACTIONS} rows/section]"

    if fmt == 'excel':
        buf = build_transactions_workbook(
            transactions=ctx['transactions'],
            audit_logs=ctx['audit_logs'],
            generated_at=generated_at,
            filters_label=filters_label,
        )
        return excel_response(buf, f'gerrys-transactions-records-{stamp}.xlsx')

    from .exports import _money
    txn_rows = []
    for t in ctx['transactions']:
        dishes = ', '.join(
            f"{d.get('name', 'Dish')} x{d.get('orders') if d.get('orders') is not None else d.get('qty', 0)}"
            for d in (t.dish_orders_snapshot or [])
        )
        txn_rows.append([
            t.reference_code,
            timezone.localtime(t.created_at).strftime('%Y-%m-%d %I:%M %p'),
            t.performed_by.full_name,
            dishes[:60],
            f"PHP {_money(t.total_ingredient_cost):,.2f}",
            'Reversed' if t.is_reversed else 'Completed',
        ])
    audit_rows = [[
        timezone.localtime(l.created_at).strftime('%Y-%m-%d %I:%M %p'),
        l.get_action_type_display(),
        l.actor.full_name,
        l.target_label[:40],
    ] for l in ctx['audit_logs']]
    sections = [
        {'heading': 'Deduction Ledger', 'headers': ['Ref', 'Date/Time', 'Performed By', 'Dishes', 'Total', 'Status'], 'rows': txn_rows},
        {'heading': 'Inventory Audit Trail', 'headers': ['Date/Time', 'Action', 'Actor', 'Target'], 'rows': audit_rows},
    ]
    return _pdf_response(f'gerrys-transactions-records-{stamp}.pdf', "Gerry's Grill SM City Lucena - Transaction Records & Audit", filters_label, sections)

@capability_required('view_transactions')
@require_GET
def export_transactions_pdf_view(request):
    from .exports import build_styled_transparency_pdf
    return build_styled_transparency_pdf(request)


@capability_required('view_transactions')
@require_GET
def export_transactions_excel_view(request):
    from .exports import build_styled_transparency_excel
    return build_styled_transparency_excel(request)

def error_403_view(request, exception=None):
    reason = str(exception) if exception else (
        "Your account does not have authorization for this operation. "
        "This attempt has been logged in the SM City Lucena security audit trail."
    )
    return render(request, 'errors/403.html', {'error_detail': reason}, status=403)


def error_404_view(request, exception=None):
    return render(request, 'errors/404.html', status=404)


def error_500_view(request):
    return render(request, 'errors/500.html', status=500)

"""
Transactional business logic for SM City Lucena inventory calculations,
atomic stock deductions, and one-time transaction reversals.
"""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
import uuid
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import (
    DeductionItem,
    DeductionTransaction,
    Dish,
    Ingredient,
    InventoryAuditLog,
)


class InventoryOperationError(Exception):
    """Raised when stock sufficiency, concurrency, or one-time reversal rules are violated."""


def compute_branch_kpis():
    """Computes live SM City Lucena inventory valuation, health counts, and department breakdown."""
    ingredients = list(Ingredient.objects.select_related('department').all())
    total_items = len(ingredients)
    total_value = Decimal('0.00')
    price_sum = Decimal('0.00')
    healthy_count = 0
    running_out_count = 0
    out_of_stock_count = 0

    dept_totals = defaultdict(lambda: {'name': '', 'code': '', 'order': 99, 'value': Decimal('0.00'), 'count': 0, 'alerts': 0})
    alert_items = []

    for item in ingredients:
        val = item.total_stock_value
        total_value += val
        price_sum += item.average_price
        status = item.stock_status
        if status == Ingredient.StockStatus.IN_STOCK:
            healthy_count += 1
        elif status == Ingredient.StockStatus.RUNNING_OUT:
            running_out_count += 1
            alert_items.append(item)
        else:
            out_of_stock_count += 1
            alert_items.append(item)

        d = dept_totals[item.department_id]
        d['name'] = item.department.name
        d['code'] = item.department.code
        d['order'] = item.department.display_order
        d['value'] += val
        d['count'] += 1
        if status != Ingredient.StockStatus.IN_STOCK:
            d['alerts'] += 1

    avg_price = (price_sum / Decimal(total_items)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) if total_items else Decimal('0.00')

    healthy_pct = round((healthy_count / total_items) * 100) if total_items else 0
    running_out_pct = round((running_out_count / total_items) * 100) if total_items else 0
    out_of_stock_pct = round((out_of_stock_count / total_items) * 100) if total_items else 0

    departments_sorted = sorted(dept_totals.values(), key=lambda x: x['value'], reverse=True)
    max_dept_val = departments_sorted[0]['value'] if departments_sorted and departments_sorted[0]['value'] > 0 else Decimal('1.00')
    for d in departments_sorted:
        d['bar_pct'] = int(((d['value'] / max_dept_val) * Decimal('100')).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
        d['share_pct'] = ((d['value'] / total_value) * Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) if total_value else Decimal('0.00')
        d['alert_count'] = d['alerts']

    top_value_items = sorted(ingredients, key=lambda x: x.total_stock_value, reverse=True)[:4]

    alert_items_sorted = sorted(
        alert_items,
        key=lambda x: (0 if x.stock_status == Ingredient.StockStatus.OUT_OF_STOCK else 1, x.par_percentage, x.name)
    )

    return {
        'total_items': total_items,
        'total_value': total_value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
        'avg_price': avg_price,
        'healthy_count': healthy_count,
        'running_out_count': running_out_count,
        'out_of_stock_count': out_of_stock_count,
        'alert_count': running_out_count + out_of_stock_count,
        'healthy_pct': healthy_pct,
        'running_out_pct': running_out_pct,
        'out_of_stock_pct': out_of_stock_pct,
        'departments_breakdown': departments_sorted,
        'top_value_items': top_value_items,
        'alert_items': alert_items_sorted,
    }


def calculate_dish_order_requirements(order_map: dict[int, int]):
    """
    Process & Calculation Contract:
    - Aggregates required ingredients across selected dishes without altering stock.
    - Returns line quantities, average unit cost, line cost, sufficiency check, and total ingredient cost.
    """
    clean_orders = {int(dish_id): int(qty) for dish_id, qty in order_map.items() if int(qty) > 0}
    if not clean_orders:
        return {
            'selected_dishes': [],
            'total_dish_orders': 0,
            'requirements': [],
            'total_ingredient_cost': Decimal('0.00'),
            'all_sufficient': True,
            'has_orders': False,
        }

    dishes = Dish.objects.filter(id__in=clean_orders.keys(), is_active=True).select_related('category').prefetch_related(
        'recipe_ingredients__ingredient'
    )
    dish_by_id = {d.id: d for d in dishes}

    selected_dishes = []
    total_dish_orders = 0
    aggregated = {}

    for dish_id, qty in clean_orders.items():
        dish = dish_by_id.get(dish_id)
        if not dish:
            continue
        total_dish_orders += qty
        selected_dishes.append({
            'dish_id': dish.id,
            'dish_code': dish.dish_code,
            'name': dish.name,
            'category': dish.category.name,
            'orders': qty,
            'menu_price': str(dish.menu_price),
        })
        for ri in dish.recipe_ingredients.all():
            ing = ri.ingredient
            needed = (ri.quantity_required * Decimal(qty)).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
            if ing.id not in aggregated:
                aggregated[ing.id] = {
                    'ingredient': ing,
                    'ingredient_id': ing.id,
                    'item_code': ing.item_code,
                    'name': ing.name,
                    'unit': ing.unit,
                    'on_hand': ing.stock_on_hand,
                    'avg_price': ing.average_price,
                    'quantity_needed': Decimal('0.0000'),
                }
            aggregated[ing.id]['quantity_needed'] += needed

    requirements = []
    total_ingredient_cost = Decimal('0.00')
    all_sufficient = True

    for row in aggregated.values():
        qty_needed = row['quantity_needed'].quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
        line_cost = (qty_needed * row['avg_price']).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        total_ingredient_cost += line_cost
        is_sufficient = row['on_hand'] >= qty_needed
        if not is_sufficient:
            all_sufficient = False

        qty_str = f"{qty_needed:.4f}".rstrip('0').rstrip('.')
        if '.' not in qty_str:
            qty_str += '.00'
        elif len(qty_str.split('.')[1]) == 1:
            qty_str += '0'

        on_hand_str = f"{row['on_hand']:.3f}".rstrip('0').rstrip('.')

        requirements.append({
            'ingredient_id': row['ingredient_id'],
            'item_code': row['item_code'],
            'name': row['name'],
            'unit': row['unit'],
            'quantity_needed': qty_needed,
            'quantity_needed_display': qty_str,
            'on_hand': row['on_hand'],
            'on_hand_display': on_hand_str,
            'avg_price': row['avg_price'],
            'line_cost': line_cost,
            'is_sufficient': is_sufficient,
            'shortfall': (qty_needed - row['on_hand']).quantize(Decimal('0.0001')) if not is_sufficient else Decimal('0'),
        })

    return {
        'selected_dishes': selected_dishes,
        'total_dish_orders': total_dish_orders,
        'requirements': requirements,
        'total_ingredient_cost': total_ingredient_cost.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP),
        'all_sufficient': all_sufficient,
        'has_orders': total_dish_orders > 0,
    }


@transaction.atomic
def commit_ingredient_deduction(user, order_map: dict[int, int], idempotency_key: str | None = None) -> DeductionTransaction:
    """
    Business Rules 8, 9, 10 & Acceptance Checklist:
    - Revalidates latest stock under database row locks (select_for_update).
    - Atomic transaction: blocks entire deduction if any ingredient has insufficient stock.
    - Creates immutable DeductionTransaction & DeductionItem records + InventoryAuditLog.
    - An idempotency key makes a repeated confirm submit return the original transaction
      instead of deducting the same stock a second time.
    """
    key = (idempotency_key or '').strip()[:64] or None
    if key:
        replay = DeductionTransaction.objects.filter(idempotency_key=key).first()
        if replay is not None:
            if replay.performed_by_id != user.id:
                raise InventoryOperationError("This deduction request has already been processed.")
            return replay

    calc = calculate_dish_order_requirements(order_map)
    if not calc['has_orders'] or not calc['requirements']:
        raise InventoryOperationError("No dish orders selected. Enter at least 1 dish order before deducting stock.")

    ingredient_ids = [r['ingredient_id'] for r in calc['requirements']]
    locked_ingredients = {
        ing.id: ing
        for ing in Ingredient.objects.select_for_update().filter(id__in=ingredient_ids)
    }

    insufficient_names = []
    for req in calc['requirements']:
        ing = locked_ingredients.get(req['ingredient_id'])
        if not ing or ing.stock_on_hand < req['quantity_needed']:
            avail = ing.display_stock_qty if ing else '0'
            insufficient_names.append(f"{req['name']} (needed {req['quantity_needed_display']} {req['unit']}, on hand {avail} {req['unit']})")

    if insufficient_names:
        raise InventoryOperationError(
            "Insufficient stock for deduction: " + "; ".join(insufficient_names)
        )

    ref_code = f"TXN-{timezone.localtime().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4].upper()}"
    try:
        # Savepoint so a concurrent duplicate submit rolls back only this insert.
        with transaction.atomic():
            txn = DeductionTransaction.objects.create(
                reference_code=ref_code,
                idempotency_key=key,
                performed_by=user,
                total_dishes_count=calc['total_dish_orders'],
                total_ingredient_cost=calc['total_ingredient_cost'],
                dish_orders_snapshot=calc['selected_dishes'],
                status=DeductionTransaction.Status.COMPLETED,
                is_reversed=False,
            )
    except IntegrityError:
        replay = DeductionTransaction.objects.filter(idempotency_key=key).first() if key else None
        if replay is not None and replay.performed_by_id == user.id:
            return replay
        raise InventoryOperationError("This deduction request has already been processed.")

    for req in calc['requirements']:
        ing = locked_ingredients[req['ingredient_id']]
        stock_before = ing.stock_on_hand
        stock_after = (stock_before - req['quantity_needed']).quantize(Decimal('0.001'), rounding=ROUND_HALF_UP)
        if stock_after < Decimal('0.000'):
            raise InventoryOperationError(f"Stock cannot become negative for {ing.name}.")

        ing.stock_on_hand = stock_after
        ing.save(update_fields=['stock_on_hand', 'updated_at'])

        DeductionItem.objects.create(
            transaction=txn,
            ingredient=ing,
            ingredient_name_snapshot=ing.name,
            unit_snapshot=ing.unit,
            quantity_deducted=req['quantity_needed'],
            unit_price_snapshot=req['avg_price'],
            line_cost_snapshot=req['line_cost'],
            stock_before=stock_before,
            stock_after=stock_after,
        )

    dish_summary = ", ".join(f"{d['orders']}x {d['name']}" for d in calc['selected_dishes'])
    InventoryAuditLog.objects.create(
        action_type=InventoryAuditLog.ActionType.DEDUCT_STOCK,
        actor=user,
        target_label=txn.reference_code,
        summary=f"Deducted ingredients for {dish_summary} (Total est. cost: ₱{txn.total_ingredient_cost:,.2f}).",
    )
    return txn


@transaction.atomic
def reverse_deduction_transaction(user, transaction_id: int, reason: str = '') -> DeductionTransaction:
    """
    Business Rules 11 & 12:
    - Requires a clear audit reason (minimum 5 characters).
    - Restores exact quantities deducted by the original transaction.
    - Links reversal record to original transaction.
    - Prevents the same transaction from being reversed more than once (enforced under row lock).
    """
    cleaned_reason = (reason or '').strip()
    if len(cleaned_reason) < 5:
        raise InventoryOperationError(
            "A clear reversal reason (at least 5 characters) is required for audit accountability."
        )

    txn = DeductionTransaction.objects.select_for_update().filter(id=transaction_id).first()
    if not txn:
        raise InventoryOperationError("Transaction record not found.")

    if txn.is_reversed or txn.status == DeductionTransaction.Status.REVERSED:
        raise InventoryOperationError(
            f"Transaction {txn.reference_code} has already been reversed and cannot be reversed a second time."
        )

    items = list(txn.items.all())
    ingredient_ids = [item.ingredient_id for item in items]
    locked_ingredients = {
        ing.id: ing
        for ing in Ingredient.objects.select_for_update().filter(id__in=ingredient_ids)
    }

    for item in items:
        ing = locked_ingredients[item.ingredient_id]
        # Restore exactly what the original deduction removed at the stored 3-decimal
        # stock precision. Using the unrounded recipe quantity can inflate stock when
        # a sub-milligram requirement rounded to zero during deduction.
        restored_qty = (item.stock_before - item.stock_after).quantize(
            Decimal('0.001'), rounding=ROUND_HALF_UP
        )
        ing.stock_on_hand = (ing.stock_on_hand + restored_qty).quantize(
            Decimal('0.001'), rounding=ROUND_HALF_UP
        )
        ing.save(update_fields=['stock_on_hand', 'updated_at'])

    txn.is_reversed = True
    txn.status = DeductionTransaction.Status.REVERSED
    txn.reversed_at = timezone.now()
    txn.reversed_by = user
    txn.reversal_note = cleaned_reason[:255]
    txn.save(update_fields=['is_reversed', 'status', 'reversed_at', 'reversed_by', 'reversal_note'])

    InventoryAuditLog.objects.create(
        action_type=InventoryAuditLog.ActionType.REVERSE_DEDUCTION,
        actor=user,
        target_label=txn.reference_code,
        summary=f"Reversed deduction {txn.reference_code}; restored {len(items)} ingredient line(s). Note: {txn.reversal_note}",
    )
    return txn

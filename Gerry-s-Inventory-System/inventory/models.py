from decimal import Decimal, ROUND_HALF_UP
from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class Department(models.Model):
    name = models.CharField(max_length=80, unique=True)
    code = models.CharField(max_length=16, unique=True)
    display_order = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ['display_order', 'name']

    def __str__(self):
        return self.name


class Ingredient(models.Model):
    class StockStatus(models.TextChoices):
        IN_STOCK = 'IN_STOCK', 'In stock'
        RUNNING_OUT = 'RUNNING_OUT', 'Running out'
        OUT_OF_STOCK = 'OUT_OF_STOCK', 'Out of stock'

    item_code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=160)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name='ingredients')
    unit = models.CharField(max_length=24, default='kg')
    stock_on_hand = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        default=Decimal('0.000'),
        validators=[MinValueValidator(Decimal('0.000'))],
    )
    minimum_par = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        default=Decimal('1.000'),
        validators=[MinValueValidator(Decimal('0.000'))],
    )
    average_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    branch_name = models.CharField(max_length=100, default='SM City Lucena', editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['department__display_order', 'item_code']

    def __str__(self):
        return f"{self.name} ({self.item_code})"

    @property
    def total_stock_value(self) -> Decimal:
        return (self.stock_on_hand * self.average_price).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

    @property
    def stock_status(self) -> str:
        """
        Business Rule 5 - Stock Status Classification:
        - quantity == 0 -> Out of stock
        - 0 < quantity <= minimum_par -> Running out
        - quantity > minimum_par -> In stock (Healthy stock)
        """
        if self.stock_on_hand <= Decimal('0'):
            return self.StockStatus.OUT_OF_STOCK
        if self.stock_on_hand <= self.minimum_par:
            return self.StockStatus.RUNNING_OUT
        return self.StockStatus.IN_STOCK

    @property
    def stock_status_label(self) -> str:
        return self.StockStatus(self.stock_status).label

    @property
    def par_percentage(self) -> int:
        if self.minimum_par <= Decimal('0'):
            return 100
        pct = int(((self.stock_on_hand / self.minimum_par) * Decimal('100')).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
        return max(0, min(100, pct))

    @property
    def display_stock_qty(self) -> str:
        val = self.stock_on_hand.normalize()
        s = format(val, 'f')
        return s.rstrip('0').rstrip('.') if '.' in s else s

    @property
    def display_min_par(self) -> str:
        val = self.minimum_par.normalize()
        s = format(val, 'f')
        return s.rstrip('0').rstrip('.') if '.' in s else s


class MenuCategory(models.Model):
    name = models.CharField(max_length=80, unique=True)
    display_order = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ['display_order', 'name']
        verbose_name_plural = 'Menu Categories'

    def __str__(self):
        return self.name


class Dish(models.Model):
    dish_code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=160)
    category = models.ForeignKey(MenuCategory, on_delete=models.PROTECT, related_name='dishes')
    menu_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    is_active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['category__display_order', 'name']
        verbose_name_plural = 'Dishes'

    def __str__(self):
        return f"{self.name} ({self.category.name})"

    @property
    def estimated_recipe_cost(self) -> Decimal:
        total = Decimal('0.00')
        for ri in self.recipe_ingredients.all():
            total += ri.line_cost
        return total.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


class RecipeIngredient(models.Model):
    dish = models.ForeignKey(Dish, on_delete=models.CASCADE, related_name='recipe_ingredients')
    ingredient = models.ForeignKey(Ingredient, on_delete=models.PROTECT, related_name='recipe_usages')
    quantity_required = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        validators=[MinValueValidator(Decimal('0.0001'))],
    )

    class Meta:
        unique_together = ('dish', 'ingredient')
        ordering = ['id']

    def __str__(self):
        return f"{self.dish.name}: {self.ingredient.name} ({self.quantity_required} {self.ingredient.unit})"

    @property
    def line_cost(self) -> Decimal:
        return (self.quantity_required * self.ingredient.average_price).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

    @property
    def display_qty(self) -> str:
        s = f"{self.quantity_required:.4f}".rstrip('0').rstrip('.')
        if '.' not in s:
            s += '.00'
        elif len(s.split('.')[1]) == 1:
            s += '0'
        return s


class DeductionTransaction(models.Model):
    class Status(models.TextChoices):
        COMPLETED = 'COMPLETED', 'Completed'
        REVERSED = 'REVERSED', 'Reversed'

    reference_code = models.CharField(max_length=40, unique=True)
    idempotency_key = models.CharField(
        max_length=64,
        unique=True,
        null=True,
        blank=True,
        help_text='Token from the confirm form so a double submit cannot deduct stock twice.',
    )
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='deduction_transactions'
    )
    total_dishes_count = models.PositiveIntegerField(default=0)
    total_ingredient_cost = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    dish_orders_snapshot = models.JSONField(default=list)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.COMPLETED)
    is_reversed = models.BooleanField(default=False)
    reversed_at = models.DateTimeField(null=True, blank=True)
    reversed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='reversed_deductions',
    )
    reversal_note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.reference_code} ({self.get_status_display()})"


class DeductionItem(models.Model):
    transaction = models.ForeignKey(DeductionTransaction, on_delete=models.CASCADE, related_name='items')
    ingredient = models.ForeignKey(Ingredient, on_delete=models.PROTECT, related_name='deduction_items')
    ingredient_name_snapshot = models.CharField(max_length=160)
    unit_snapshot = models.CharField(max_length=24)
    quantity_deducted = models.DecimalField(max_digits=12, decimal_places=4)
    unit_price_snapshot = models.DecimalField(max_digits=12, decimal_places=2)
    line_cost_snapshot = models.DecimalField(max_digits=12, decimal_places=2)
    stock_before = models.DecimalField(max_digits=12, decimal_places=3)
    stock_after = models.DecimalField(max_digits=12, decimal_places=3)

    class Meta:
        ordering = ['id']


class InventoryAuditLog(models.Model):
    class ActionType(models.TextChoices):
        ADD_ITEM = 'ADD_ITEM', 'Added Inventory Item'
        EDIT_ITEM = 'EDIT_ITEM', 'Updated Inventory Item'
        DELETE_ITEM = 'DELETE_ITEM', 'Deleted Inventory Item'
        DEDUCT_STOCK = 'DEDUCT_STOCK', 'Deducted Dish Ingredients'
        REVERSE_DEDUCTION = 'REVERSE_DEDUCTION', 'Reversed Stock Deduction'
        EDIT_RECIPE = 'EDIT_RECIPE', 'Edited Disclosed Recipe'
        DEDUCT_BLOCKED = 'DEDUCT_BLOCKED', 'Blocked Stock Deduction'
        REVERSE_BLOCKED = 'REVERSE_BLOCKED', 'Blocked Deduction Reversal'
        DELETE_BLOCKED = 'DELETE_BLOCKED', 'Blocked Item Deletion'
        VALIDATION_BLOCKED = 'VALIDATION_BLOCKED', 'Blocked Invalid Inventory Change'

    action_type = models.CharField(max_length=30, choices=ActionType.choices)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='inventory_audit_logs')
    target_label = models.CharField(max_length=180)
    summary = models.TextField()
    # Snapshots captured at write time so role/position filters remain historically accurate.
    actor_role = models.CharField(max_length=20, blank=True)
    actor_job_position = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if self._state.adding and self.actor_id:
            if not self.actor_role:
                self.actor_role = self.actor.role
            if not self.actor_job_position:
                self.actor_job_position = self.actor.job_position
        super().save(*args, **kwargs)

    def __str__(self):
        return f"[{self.created_at:%Y-%m-%d %H:%M}] {self.get_action_type_display()}: {self.target_label}"

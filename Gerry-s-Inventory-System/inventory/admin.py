from django.contrib import admin
from .models import (
    DeductionTransaction,
    Department,
    Dish,
    Ingredient,
    InventoryAuditLog,
    MenuCategory,
    RecipeIngredient,
)


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ('display_order', 'code', 'name')


@admin.register(Ingredient)
class IngredientAdmin(admin.ModelAdmin):
    list_display = ('item_code', 'name', 'department', 'unit', 'stock_on_hand', 'minimum_par', 'average_price', 'stock_status')
    list_filter = ('department',)
    search_fields = ('item_code', 'name')


class RecipeIngredientInline(admin.TabularInline):
    model = RecipeIngredient
    extra = 1


@admin.register(MenuCategory)
class MenuCategoryAdmin(admin.ModelAdmin):
    list_display = ('display_order', 'name')


@admin.register(Dish)
class DishAdmin(admin.ModelAdmin):
    list_display = ('dish_code', 'name', 'category', 'menu_price', 'is_active')
    list_filter = ('category', 'is_active')
    search_fields = ('dish_code', 'name')
    inlines = [RecipeIngredientInline]


@admin.register(DeductionTransaction)
class DeductionTransactionAdmin(admin.ModelAdmin):
    list_display = ('reference_code', 'performed_by', 'total_dishes_count', 'total_ingredient_cost', 'status', 'created_at')
    list_filter = ('status', 'created_at')
    readonly_fields = (
        'reference_code', 'idempotency_key', 'performed_by', 'total_dishes_count',
        'total_ingredient_cost', 'dish_orders_snapshot', 'status', 'is_reversed',
        'reversed_at', 'reversed_by', 'reversal_note', 'created_at',
    )


@admin.register(InventoryAuditLog)
class InventoryAuditLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'action_type', 'actor', 'target_label')
    list_filter = ('action_type', 'created_at')
    readonly_fields = ('created_at', 'action_type', 'actor', 'target_label', 'summary')

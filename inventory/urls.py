from django.urls import path
from django.views.generic import RedirectView
from . import views

app_name = 'inventory'

urlpatterns = [
    path('', views.root_redirect_view, name='root'),
    path("create/", views.ingredient_create_view, name="ingredient_create"),
    path('dashboard/', views.dashboard_view, name='dashboard'),
    path('ingredient-desk/', RedirectView.as_view(pattern_name='inventory:inventory_list', permanent=False)),
    path('inventory/', views.inventory_list_view, name='inventory_list'),
    path('inventory/<int:pk>/edit/', views.ingredient_edit_view, name='ingredient_edit'),
    path('inventory/<int:pk>/delete/', views.ingredient_delete_view, name='ingredient_delete'),
    path('dish-orders/', views.dish_orders_view, name='dish_orders'),
    path('dish-orders/api/update-quantities/', views.update_order_quantities_api, name='update_order_quantities_api'),
    path('dish-orders/deduct/', views.deduct_ingredients_view, name='deduct_ingredients'),
    path('dish-orders/reverse/<int:txn_id>/', views.reverse_deduction_view, name='reverse_deduction'),
    path('menu-recipes/', views.menu_recipes_view, name='menu_recipes'),
    path('menu-recipes/<int:dish_id>/update/', views.recipe_update_view, name='recipe_update'),
    path('transactions/', views.transactions_history_view, name='transactions'),
    path('transactions/export/', views.transactions_export_view, name='transactions_export'),
    path('transactions/export-pdf/', views.export_transactions_pdf_view, name='export_transactions_pdf'),
    path('transactions/export-excel/', views.export_transactions_excel_view, name='export_transactions_excel'),
]

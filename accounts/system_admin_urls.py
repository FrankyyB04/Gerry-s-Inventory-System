from django.urls import path

from . import views

app_name = 'system_admin'

urlpatterns = [
    path('', views.system_admin_dashboard_view, name='dashboard'),
    path('export/', views.system_admin_dashboard_export_view, name='dashboard_export'),
    path('security/', views.system_admin_security_view, name='security'),
    path('accounts/', views.system_admin_accounts_view, name='accounts'),
    path('accounts/create/', views.system_admin_account_create_view, name='account_create'),
    path('accounts/<int:pk>/update/', views.system_admin_account_update_view, name='account_update'),
    path('accounts/<int:pk>/unlock/', views.system_admin_unlock_account_view, name='account_unlock'),
]

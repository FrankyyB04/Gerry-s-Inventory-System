from django.urls import path
from . import views

app_name = 'accounts'

urlpatterns = [
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('register/', views.blocked_registration_view, name='register'),
    path('signup/', views.blocked_registration_view, name='signup'),
    path('profile/avatar/', views.avatar_update_view, name='avatar_update'),
    path('profile/avatar/remove/', views.avatar_remove_view, name='avatar_remove'),
    path('profile/avatar/file/', views.avatar_file_view, name='avatar_file'),
]

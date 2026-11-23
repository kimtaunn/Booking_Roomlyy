from django.urls import path

from users.admin_views import manage_user_roles


urlpatterns = [
    path("", manage_user_roles, name="admin_user_roles"),
]

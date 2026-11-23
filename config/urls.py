from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path
from django.views.generic import TemplateView
from ai_assistant import views as ai_views
from users.firebase_views import (
    firebase_profile,
    firebase_registration,
    firebase_session_login,
    mark_notifications_read,
)


urlpatterns = [
    path("admin/", admin.site.urls),
    path("manage/", include("rooms.admin_urls")),
    path("manage/bookings/", include("bookings.admin_urls")),
    path("manage/users/roles/", include("users.admin_urls")),
    path(
        "accounts/login/",
        TemplateView.as_view(template_name="registration/login.html"),
        name="login",
    ),
    path(
        "accounts/register/",
        TemplateView.as_view(template_name="registration/register.html"),
        name="register",
    ),
    path("accounts/profile/", firebase_profile, name="profile"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path(
        "api/auth/firebase/register/",
        firebase_registration,
        name="firebase_registration",
    ),
    path(
        "api/notifications/read/",
        mark_notifications_read,
        name="mark_notifications_read",
    ),
    path(
        "api/auth/firebase/session/",
        firebase_session_login,
        name="firebase_session_login",
    ),
    path("assistant/", ai_views.assistant_page, name="ai_assistant_page"),
    path("api/ai/", include("ai_assistant.urls")),
    path("", include("rooms.urls")),
    path("bookings/", include("bookings.urls")),
]

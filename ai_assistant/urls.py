from django.urls import path

from ai_assistant import views


urlpatterns = [
    path("ask/", views.api_ask, name="api_ask"),
    path("suggest-room/", views.api_suggest_room, name="api_suggest_room"),
    path(
        "bookings/<str:booking_id>/decision-reason/",
        views.api_decision_reason,
        name="api_decision_reason",
    ),
    path(
        "waitlist/<str:waitlist_id>/decision-reason/",
        views.api_waitlist_decision_reason,
        name="api_waitlist_decision_reason",
    ),
    path("weekly-usage/", views.api_weekly_usage_summary, name="api_weekly_usage"),
]

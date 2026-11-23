from django.urls import path

from bookings import views


urlpatterns = [
    path("", views.admin_bookings, name="admin_bookings"),
    path(
        "<str:booking_id>/decision/",
        views.admin_decide_booking,
        name="admin_booking_decision",
    ),
    path(
        "<str:booking_id>/cancel/",
        views.admin_cancel_booking,
        name="admin_booking_cancel",
    ),
    path(
        "waitlist/<str:waitlist_id>/decision/",
        views.admin_decide_waitlist,
        name="admin_waitlist_decision",
    ),
]

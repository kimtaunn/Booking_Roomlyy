from django.urls import path

from bookings import views


urlpatterns = [
    path("new/<str:room_id>/", views.create_booking, name="create_booking"),
    path(
        "new/<str:room_id>/waitlist/",
        views.join_waitlist,
        name="join_waitlist",
    ),
    path("mine/", views.my_bookings, name="my_bookings"),
    path("calendar/", views.calendar_page, name="booking_calendar"),
    path("api/events/", views.api_booking_events, name="api_booking_events"),
    path("api/check-in/", views.api_check_in, name="api_check_in"),
    path(
        "api/bookings/<str:booking_id>/qr/",
        views.booking_qr,
        name="booking_qr",
    ),
    path(
        "api/rooms/<str:room_id>/bookings/",
        views.api_create_booking,
        name="api_create_booking",
    ),
    path(
        "api/rooms/<str:room_id>/waitlist/",
        views.api_join_waitlist,
        name="api_join_waitlist",
    ),
    path(
        "api/bookings/<str:booking_id>/decision/",
        views.api_decide_booking,
        name="api_decide_booking",
    ),
]

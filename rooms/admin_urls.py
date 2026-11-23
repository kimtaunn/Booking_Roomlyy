from django.urls import path

from rooms import views


urlpatterns = [
    path("", views.admin_dashboard, name="admin_dashboard"),
    path("rooms/", views.manage_rooms, name="admin_rooms"),
    path("rooms/<str:room_id>/edit/", views.edit_room, name="admin_room_edit"),
    path(
        "rooms/<str:room_id>/status/",
        views.set_room_status,
        name="admin_room_status",
    ),
    path(
        "rooms/<str:room_id>/delete/",
        views.delete_room_view,
        name="admin_room_delete",
    ),
]

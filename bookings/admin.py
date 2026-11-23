from django.contrib import admin

from bookings.models import Booking, Waitlist


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = (
        "room",
        "user",
        "start_time",
        "end_time",
        "attendee_count",
        "status",
    )
    list_filter = ("status", "room__room_type")
    search_fields = ("room__name", "user__username", "purpose")
    readonly_fields = ("qr_code_token", "created_at", "updated_at")


@admin.register(Waitlist)
class WaitlistAdmin(admin.ModelAdmin):
    list_display = ("room", "user", "start_time", "end_time", "status")
    list_filter = ("status", "room__room_type")
    search_fields = ("room__name", "user__username")

import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from rooms.models import Room


class Booking(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Chờ duyệt"
        APPROVED = "APPROVED", "Đã duyệt"
        REJECTED = "REJECTED", "Từ chối"
        CANCELLED = "CANCELLED", "Đã hủy"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="bookings",
    )
    room = models.ForeignKey(
        Room,
        on_delete=models.PROTECT,
        related_name="bookings",
    )
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    purpose = models.TextField()
    attendee_count = models.PositiveIntegerField()
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    qr_code_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["start_time"]
        indexes = [
            models.Index(fields=["room", "start_time", "end_time"]),
            models.Index(fields=["user", "start_time"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_time__gt=F("start_time")),
                name="booking_end_after_start",
            ),
            models.CheckConstraint(
                condition=Q(attendee_count__gt=0),
                name="booking_attendee_count_positive",
            ),
        ]

    def __str__(self):
        return f"{self.room} - {self.start_time:%Y-%m-%d %H:%M}"


class Waitlist(models.Model):
    class Status(models.TextChoices):
        WAITING = "WAITING", "Đang chờ"
        NOTIFIED = "NOTIFIED", "Đã thông báo"
        CANCELLED = "CANCELLED", "Đã hủy"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="waitlist_entries",
    )
    room = models.ForeignKey(
        Room,
        on_delete=models.PROTECT,
        related_name="waitlist_entries",
    )
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    purpose = models.TextField()
    attendee_count = models.PositiveIntegerField()
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.WAITING,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_time__gt=F("start_time")),
                name="waitlist_end_after_start",
            ),
            models.CheckConstraint(
                condition=Q(attendee_count__gt=0),
                name="waitlist_attendee_count_positive",
            ),
        ]

    def __str__(self):
        return f"Waitlist: {self.room} - {self.start_time:%Y-%m-%d %H:%M}"

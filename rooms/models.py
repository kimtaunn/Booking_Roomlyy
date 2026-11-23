from django.db import models


class Room(models.Model):
    class RoomType(models.TextChoices):
        CLASSROOM = "CLASSROOM", "Phòng học"
        LAB = "LAB", "Phòng Lab"

    name = models.CharField(max_length=150, unique=True)
    capacity = models.PositiveIntegerField()
    room_type = models.CharField(max_length=12, choices=RoomType.choices)
    equipment = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(capacity__gt=0),
                name="room_capacity_positive",
            ),
        ]

    def __str__(self):
        return self.name

from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    class Role(models.TextChoices):
        USER = "USER", "Người đặt"
        APPROVER = "APPROVER", "Người duyệt"
        ADMIN = "ADMIN", "Quản trị viên"

    role = models.CharField(
        max_length=10,
        choices=Role.choices,
        default=Role.USER,
        db_index=True,
    )
    firebase_uid = models.CharField(
        max_length=128,
        unique=True,
        null=True,
        blank=True,
    )

    def __str__(self):
        return self.get_full_name() or self.username

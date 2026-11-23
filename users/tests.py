import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase


class BootstrapAdminCommandTests(TestCase):
    @patch.dict(
        os.environ,
        {
            "DJANGO_SUPERUSER_USERNAME": "render-admin",
            "DJANGO_SUPERUSER_EMAIL": "admin@example.com",
            "DJANGO_SUPERUSER_PASSWORD": "safe-test-password",
        },
    )
    def test_bootstraps_admin_account_from_environment(self):
        call_command("bootstrap_admin", verbosity=0)

        admin = get_user_model().objects.get(username="render-admin")
        self.assertTrue(admin.is_staff)
        self.assertTrue(admin.is_superuser)
        self.assertEqual(admin.role, get_user_model().Role.ADMIN)
        self.assertTrue(admin.check_password("safe-test-password"))

    @patch.dict(
        os.environ,
        {
            "DJANGO_SUPERUSER_USERNAME": "render-admin",
            "DJANGO_SUPERUSER_EMAIL": "updated@example.com",
            "DJANGO_SUPERUSER_PASSWORD": "updated-test-password",
        },
    )
    def test_updates_existing_admin_password_without_duplicate(self):
        user_model = get_user_model()
        user_model.objects.create_user(
            username="render-admin",
            password="old-test-password",
        )

        call_command("bootstrap_admin", verbosity=0)

        admin = user_model.objects.get(username="render-admin")
        self.assertEqual(user_model.objects.count(), 1)
        self.assertEqual(admin.email, "updated@example.com")
        self.assertTrue(admin.is_superuser)
        self.assertTrue(admin.check_password("updated-test-password"))

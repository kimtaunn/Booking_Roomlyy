from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from users.firebase_auth import FirebaseRoleLookupError


class AdminRoleManagementViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="role-admin",
            firebase_uid="role-admin-uid",
        )
        self.client.force_login(self.user)

    @patch("users.permissions.get_firebase_role", return_value="ADMIN")
    @patch("users.admin_views.get_firestore_client", return_value=object())
    @patch("users.admin_views.assign_user_role")
    @patch("users.admin_views.auth.get_user_by_email")
    def test_admin_can_assign_role_to_another_firebase_account(
        self, get_user_by_email, assign_role, _db, _get_role
    ):
        target_user = get_user_model().objects.create_user(
            username="role-target",
            firebase_uid="target-uid",
        )
        get_user_by_email.return_value = Mock(uid="target-uid")

        response = self.client.post(
            reverse("admin_user_roles"),
            {"email": "target@example.com", "role": "APPROVER"},
        )

        self.assertRedirects(
            response,
            reverse("admin_user_roles"),
            fetch_redirect_response=False,
        )
        assign_role.assert_called_once()
        self.assertEqual(assign_role.call_args.kwargs["user_id"], "target-uid")
        self.assertEqual(assign_role.call_args.kwargs["role"], "APPROVER")
        target_user.refresh_from_db()
        self.assertEqual(target_user.role, get_user_model().Role.APPROVER)

    @patch("users.permissions.get_firebase_role", return_value="ADMIN")
    @patch("users.admin_views.auth.get_user_by_email")
    @patch("users.admin_views.assign_user_role")
    def test_admin_cannot_change_own_role(
        self, assign_role, get_user_by_email, _get_role
    ):
        get_user_by_email.return_value = Mock(uid="role-admin-uid")

        response = self.client.post(
            reverse("admin_user_roles"),
            {"email": "admin@example.com", "role": "USER"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Không thể tự thay đổi vai trò")
        assign_role.assert_not_called()

    @patch("users.permissions.get_firebase_role", return_value="USER")
    def test_regular_user_cannot_open_role_management(self, _get_role):
        response = self.client.get(reverse("admin_user_roles"))

        self.assertEqual(response.status_code, 403)

    @patch(
        "users.permissions.get_firebase_role",
        side_effect=FirebaseRoleLookupError("Firestore unavailable"),
    )
    def test_role_management_fails_closed_when_role_cannot_be_checked(
        self, _get_role
    ):
        response = self.client.get(reverse("admin_user_roles"))

        self.assertEqual(response.status_code, 503)

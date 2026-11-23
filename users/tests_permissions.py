from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from google.api_core.exceptions import GoogleAPICallError

from users.firebase_auth import FirebaseRoleLookupError, get_firebase_role
from users.permissions import can_approve_bookings


class FirebaseRoleLookupTests(SimpleTestCase):
    @patch("firebase_admin.firestore.client")
    @patch("users.firebase_auth._firebase_app", return_value=object())
    def test_reads_role_from_firestore_profile(self, _get_app, firestore_client):
        profile = Mock(exists=True)
        profile.to_dict.return_value = {"role": "APPROVER"}
        firestore_client.return_value.collection.return_value.document.return_value.get.return_value = (
            profile
        )

        role = get_firebase_role("firebase-approver")

        self.assertEqual(role, get_user_model().Role.APPROVER)

    @patch("firebase_admin.firestore.client")
    @patch("users.firebase_auth._firebase_app", return_value=object())
    def test_missing_or_invalid_role_fails_closed_to_user(self, _get_app, client):
        profile = Mock(exists=True)
        profile.to_dict.return_value = {}
        client.return_value.collection.return_value.document.return_value.get.return_value = (
            profile
        )

        self.assertEqual(get_firebase_role("firebase-user"), get_user_model().Role.USER)

        profile.to_dict.return_value = {"role": "ROOT"}
        self.assertEqual(get_firebase_role("invalid-role"), get_user_model().Role.USER)

        profile.exists = False
        self.assertEqual(get_firebase_role("new-firebase-user"), get_user_model().Role.USER)

    @patch("firebase_admin.firestore.client")
    @patch("users.firebase_auth._firebase_app", return_value=object())
    def test_firestore_outage_is_reported_instead_of_granting_a_role(
        self, _get_app, client
    ):
        client.return_value.collection.return_value.document.return_value.get.side_effect = (
            GoogleAPICallError("Firestore unavailable")
        )

        with self.assertRaises(FirebaseRoleLookupError):
            get_firebase_role("firebase-user")

    @patch("users.permissions.get_firebase_role", return_value="APPROVER")
    def test_firebase_approver_uses_firestore_role(self, get_role):
        user = get_user_model()(firebase_uid="firebase-approver", role="USER")

        self.assertTrue(can_approve_bookings(user))
        get_role.assert_called_once_with("firebase-approver")

    @patch("users.permissions.get_firebase_role")
    def test_local_database_role_cannot_grant_firebase_approval(self, get_role):
        user = get_user_model()(username="local-admin", role="ADMIN", is_superuser=True)

        self.assertFalse(can_approve_bookings(user))
        get_role.assert_not_called()

    @patch("users.permissions.get_firebase_role", side_effect=FirebaseRoleLookupError)
    def test_role_service_failure_is_not_treated_as_an_authorized_role(self, _get_role):
        user = get_user_model()(firebase_uid="firebase-approver")

        with self.assertRaises(FirebaseRoleLookupError):
            can_approve_bookings(user)

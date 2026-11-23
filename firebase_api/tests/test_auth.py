import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException
from google.api_core.exceptions import GoogleAPICallError

from firebase_api.auth import get_user_role, require_admin, require_approver
from firebase_api.services import assign_user_role


class FirebaseAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.profile = Mock()
        self.db.collection.return_value.document.return_value.get.return_value = (
            self.profile
        )
        self.profile.to_dict.return_value = {}

    def set_role(self, role, exists=True):
        self.profile.exists = exists
        self.profile.to_dict.return_value = {"role": role}

    def test_role_lookup_defaults_missing_profiles_to_user(self):
        self.set_role(None, exists=False)

        self.assertEqual(get_user_role(self.db, "firebase-user"), "USER")

    def test_role_lookup_fails_closed_for_invalid_role_types(self):
        self.set_role(["ADMIN"])

        self.assertEqual(get_user_role(self.db, "firebase-user"), "USER")

    def test_only_approver_or_admin_can_decide_bookings(self):
        self.set_role("USER")
        with self.assertRaises(HTTPException) as denied:
            require_approver({"uid": "firebase-user"}, self.db)
        self.assertEqual(denied.exception.status_code, 403)

        self.set_role("APPROVER")
        self.assertEqual(
            require_approver({"uid": "firebase-approver"}, self.db)["uid"],
            "firebase-approver",
        )

    def test_only_admin_can_manage_roles(self):
        self.set_role("APPROVER")
        with self.assertRaises(HTTPException) as denied:
            require_admin({"uid": "firebase-approver"}, self.db)
        self.assertEqual(denied.exception.status_code, 403)

        self.set_role("ADMIN")
        self.assertEqual(
            require_admin({"uid": "firebase-admin"}, self.db)["uid"],
            "firebase-admin",
        )

    def test_firestore_role_service_failure_returns_unavailable(self):
        self.db.collection.return_value.document.return_value.get.side_effect = (
            GoogleAPICallError("Firestore unavailable")
        )

        with self.assertRaises(HTTPException) as unavailable:
            get_user_role(self.db, "firebase-user")
        self.assertEqual(unavailable.exception.status_code, 503)

    @patch("firebase_api.services.auth.get_user")
    def test_role_assignment_verifies_target_and_writes_firestore(self, get_user):
        result = assign_user_role(
            self.db,
            user_id="target-user",
            role="APPROVER",
        )

        get_user.assert_called_once_with("target-user")
        self.db.collection.return_value.document.return_value.set.assert_called_once_with(
            {"role": "APPROVER"},
            merge=True,
        )
        self.assertEqual(result, {"uid": "target-user", "role": "APPROVER"})


if __name__ == "__main__":
    unittest.main()

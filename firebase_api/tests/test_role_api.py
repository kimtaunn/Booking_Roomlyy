import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from firebase_api.auth import get_current_user, get_firestore
from firebase_api.main import app


class FirebaseRoleApiTests(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.admin_profile = Mock(exists=True)
        self.admin_profile.to_dict.return_value = {"role": "ADMIN"}
        self.admin_ref = Mock()
        self.admin_ref.get.return_value = self.admin_profile
        self.target_ref = Mock()
        self.db.collection.return_value.document.side_effect = lambda uid: {
            "admin-uid": self.admin_ref,
            "target-uid": self.target_ref,
        }[uid]
        self.original_overrides = app.dependency_overrides.copy()
        app.dependency_overrides[get_current_user] = lambda: {"uid": "admin-uid"}
        app.dependency_overrides[get_firestore] = lambda: self.db
        self.addCleanup(self.restore_overrides)
        self.initialize_patch = patch(
            "firebase_api.main.initialize_firestore",
            return_value=self.db,
        )
        self.initialize_patch.start()
        self.addCleanup(self.initialize_patch.stop)
        self.client_context = TestClient(app)
        self.client = self.client_context.__enter__()
        self.addCleanup(self.client_context.__exit__, None, None, None)

    def restore_overrides(self):
        app.dependency_overrides.clear()
        app.dependency_overrides.update(self.original_overrides)

    @patch("firebase_api.main.auth.get_user")
    def test_admin_can_assign_role_to_existing_firebase_user(self, get_user):
        response = self.client.patch(
            "/users/target-uid/role",
            json={"role": "APPROVER"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"uid": "target-uid", "role": "APPROVER"})
        get_user.assert_called_once_with("target-uid")
        self.target_ref.set.assert_called_once_with({"role": "APPROVER"}, merge=True)

    def test_admin_cannot_change_own_role(self):
        response = self.client.patch(
            "/users/admin-uid/role",
            json={"role": "USER"},
        )

        self.assertEqual(response.status_code, 409)

    def test_role_api_rejects_non_admin(self):
        self.admin_profile.to_dict.return_value = {"role": "USER"}

        response = self.client.patch(
            "/users/target-uid/role",
            json={"role": "ADMIN"},
        )

        self.assertEqual(response.status_code, 403)

    @patch(
        "firebase_api.main.create_waitlist_entry",
        return_value={"id": "waitlist-1", "status": "WAITING"},
    )
    def test_user_can_join_firestore_waitlist(self, create_waitlist):
        response = self.client.post(
            "/rooms/lab-101/waitlist",
            json={
                "start_time": "2026-06-01T10:00:00Z",
                "end_time": "2026-06-01T11:00:00Z",
                "attendee_count": 4,
                "purpose": "Lab work",
            },
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["status"], "WAITING")
        create_waitlist.assert_called_once()
        self.assertEqual(create_waitlist.call_args.kwargs["user_id"], "admin-uid")

from datetime import datetime, timezone
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import Client, override_settings
from django.http import HttpResponse
from django.test import RequestFactory, TestCase
from django.urls import reverse

from users.firebase_auth import (
    FirebaseAuthenticationError,
    FirebaseRoleLookupError,
    FirebaseAuthenticationMiddleware,
)


class FirebaseAuthenticationMiddlewareTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.middleware = FirebaseAuthenticationMiddleware(
            lambda request: HttpResponse(status=200)
        )

    @patch(
        "users.firebase_auth.verify_firebase_id_token",
        return_value={
            "uid": "firebase-user-123",
            "email": "user@example.com",
            "role": "ADMIN",
        },
    )
    def test_bearer_token_maps_to_django_user(self, verify_token):
        request = self.factory.get(
            "/bookings/api/events/",
            HTTP_AUTHORIZATION="Bearer valid-id-token",
        )

        response = self.middleware(request)

        user = get_user_model().objects.get(firebase_uid="firebase-user-123")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(request.user.pk, user.pk)
        self.assertEqual(user.email, "user@example.com")
        self.assertEqual(user.role, get_user_model().Role.USER)
        verify_token.assert_called_once_with("valid-id-token")

    @patch(
        "users.firebase_auth.verify_firebase_id_token",
        side_effect=FirebaseAuthenticationError("invalid"),
    )
    def test_invalid_token_becomes_anonymous(self, verify_token):
        request = self.factory.get(
            "/bookings/api/events/",
            HTTP_AUTHORIZATION="Bearer invalid-token",
        )

        self.middleware(request)

        self.assertIsInstance(request.user, AnonymousUser)
        verify_token.assert_called_once_with("invalid-token")

    def test_request_without_bearer_token_keeps_session_auth(self):
        request = self.factory.get("/bookings/api/events/")
        request.user = get_user_model()(username="session-user")

        self.middleware(request)

        self.assertEqual(request.user.username, "session-user")

    @override_settings(
        CORS_ALLOWED_ORIGINS=["https://roomly-test.web.app"],
    )
    @patch(
        "users.firebase_auth.verify_firebase_id_token",
        return_value={"uid": "cors-firebase-user"},
    )
    @patch("ai_assistant.views.get_firestore_client", return_value=object())
    @patch("ai_assistant.views.list_active_rooms", return_value=[])
    def test_valid_bearer_token_supports_cross_origin_post_without_csrf(
        self,
        _list_rooms,
        _firestore_client,
        verify_token,
    ):
        client = Client(enforce_csrf_checks=True)

        response = client.post(
            reverse("api_suggest_room"),
            data='{"requirement":"phòng lab"}',
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer valid-id-token",
            HTTP_ORIGIN="https://roomly-test.web.app",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Access-Control-Allow-Origin"],
            "https://roomly-test.web.app",
        )
        verify_token.assert_called_once_with("valid-id-token")

    @override_settings(
        CORS_ALLOWED_ORIGINS=["https://roomly-test.web.app"],
    )
    def test_cors_preflight_allows_configured_firebase_origin(self):
        response = Client().options(
            reverse("api_ask"),
            HTTP_ORIGIN="https://roomly-test.web.app",
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS="authorization,content-type",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Access-Control-Allow-Origin"],
            "https://roomly-test.web.app",
        )

    @patch("users.firebase_views.get_firebase_role", return_value="APPROVER")
    @patch(
        "users.firebase_auth.verify_firebase_id_token",
        return_value={"uid": "session-bridge-user", "email": "bridge@example.com"},
    )
    def test_valid_firebase_token_creates_session_and_syncs_firestore_role(
        self, verify_token, get_role
    ):
        client = Client(enforce_csrf_checks=True)

        response = client.post(
            reverse("firebase_session_login"),
            data="{}",
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer valid-id-token",
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(client.session.get("_auth_user_id"))
        self.assertEqual(
            get_user_model().objects.get(firebase_uid="session-bridge-user").email,
            "bridge@example.com",
        )
        self.assertEqual(
            get_user_model().objects.get(firebase_uid="session-bridge-user").role,
            get_user_model().Role.APPROVER,
        )
        verify_token.assert_called_once_with("valid-id-token")
        get_role.assert_called_once_with("session-bridge-user")

    @patch("users.firebase_views.get_firebase_role", return_value="USER")
    @patch(
        "users.firebase_auth.verify_firebase_id_token",
        return_value={"uid": "session-bridge-user"},
    )
    def test_firebase_session_bridge_uses_safe_next_url(self, verify_token, get_role):
        client = Client()

        response = client.post(
            reverse("firebase_session_login"),
            data='{"next":"/bookings/mine/"}',
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer valid-id-token",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["redirect_url"], "/bookings/mine/")
        verify_token.assert_called_once_with("valid-id-token")
        get_role.assert_called_once_with("session-bridge-user")

    @patch("users.firebase_views.get_firebase_role", return_value="ADMIN")
    @patch(
        "users.firebase_auth.verify_firebase_id_token",
        return_value={"uid": "session-admin"},
    )
    def test_admin_login_redirects_to_admin_workspace(self, _verify_token, _get_role):
        response = Client().post(
            reverse("firebase_session_login"),
            data="{}",
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer valid-id-token",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["role"], "ADMIN")
        self.assertEqual(
            response.json()["redirect_url"],
            reverse("admin_dashboard"),
        )

    @patch("users.firebase_views.get_firebase_role", return_value="APPROVER")
    @patch(
        "users.firebase_auth.verify_firebase_id_token",
        return_value={"uid": "session-approver"},
    )
    def test_approver_login_redirects_to_booking_queue(self, _verify_token, _get_role):
        response = Client().post(
            reverse("firebase_session_login"),
            data="{}",
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer valid-id-token",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["role"], "APPROVER")
        self.assertEqual(response.json()["redirect_url"], reverse("admin_bookings"))

    @patch("users.firebase_views.get_firebase_role", return_value="USER")
    @patch(
        "users.firebase_auth.verify_firebase_id_token",
        return_value={"uid": "session-user"},
    )
    def test_user_login_cannot_be_redirected_into_admin_workspace(
        self, _verify_token, _get_role
    ):
        response = Client().post(
            reverse("firebase_session_login"),
            data='{"next":"/manage/rooms/"}',
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer valid-id-token",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["role"], "USER")
        self.assertEqual(response.json()["redirect_url"], reverse("room_list"))

    @patch("users.firebase_views.get_firebase_role", return_value="USER")
    @patch(
        "users.firebase_auth.verify_firebase_id_token",
        return_value={"uid": "session-bridge-user"},
    )
    def test_firebase_session_bridge_rejects_external_next_url(
        self, verify_token, get_role
    ):
        client = Client()

        response = client.post(
            reverse("firebase_session_login"),
            data='{"next":"https://attacker.example/"}',
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer valid-id-token",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["redirect_url"], "/")
        verify_token.assert_called_once_with("valid-id-token")
        get_role.assert_called_once_with("session-bridge-user")

    @patch(
        "users.firebase_views.get_firebase_role",
        side_effect=FirebaseRoleLookupError("Firestore unavailable"),
    )
    @patch(
        "users.firebase_auth.verify_firebase_id_token",
        return_value={"uid": "session-bridge-user"},
    )
    def test_firebase_session_bridge_fails_when_role_cannot_be_verified(
        self, verify_token, _get_role
    ):
        client = Client()

        response = client.post(
            reverse("firebase_session_login"),
            data="{}",
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer valid-id-token",
        )

        self.assertEqual(response.status_code, 503)
        self.assertFalse(client.session.get("_auth_user_id"))
        verify_token.assert_called_once_with("valid-id-token")

    @override_settings(
        STORAGES={
            "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
            "staticfiles": {
                "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
            },
        },
        FIREBASE_WEB_API_KEY="public-web-key",
        FIREBASE_AUTH_DOMAIN="bookingroomly.firebaseapp.com",
        FIREBASE_PROJECT_ID="bookingroomly",
        FIREBASE_WEB_APP_ID="1:123:web:app",
    )
    def test_login_page_shows_firebase_form_when_web_configured(self):
        response = Client().get(reverse("login"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "firebase-login-form")
        self.assertContains(response, "public-web-key")
        self.assertNotContains(response, "Firebase")
        self.assertNotContains(response, "Firestore")
        self.assertNotContains(response, 'name="username"')

    @override_settings(
        FIREBASE_WEB_API_KEY="",
        FIREBASE_AUTH_DOMAIN="",
        FIREBASE_PROJECT_ID="",
        FIREBASE_WEB_APP_ID="",
    )
    def test_login_page_has_setup_notice_when_firebase_web_config_is_missing(self):
        response = Client().get(reverse("login"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Tính năng đăng nhập hiện chưa sẵn sàng")
        self.assertNotContains(response, "firebase-login-form")

    def test_login_page_uses_bookingroomly_firebase_web_config_by_default(self):
        response = Client().get(reverse("login"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "firebase-login-form")
        self.assertContains(response, "bookingroomly.firebaseapp.com")
        self.assertContains(response, "1:305784096117:web:b6036530c1f7b7fe5c3f3c")
        self.assertNotContains(response, "Tính năng đăng nhập hiện chưa sẵn sàng")

    @override_settings(
        FIREBASE_WEB_API_KEY="public-web-key",
        FIREBASE_AUTH_DOMAIN="bookingroomly.firebaseapp.com",
        FIREBASE_PROJECT_ID="bookingroomly",
        FIREBASE_WEB_APP_ID="1:123:web:app",
    )
    def test_register_page_shows_firebase_registration_form(self):
        response = Client().get(reverse("register"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "firebase-register-form")
        self.assertContains(response, 'name="full_name"')
        self.assertContains(response, 'name="confirm_password"')

    @patch("users.firebase_views.list_user_bookings", return_value=[])
    def test_profile_page_requires_login_and_shows_user_stats(self, _list_bookings):
        client = Client()

        login_response = client.get(reverse("profile"))
        self.assertEqual(login_response.status_code, 302)
        self.assertIn(reverse("login"), login_response.url)

        user = get_user_model().objects.create_user(
            username="profile-user",
            email="profile@example.com",
            first_name="Minh",
            firebase_uid="profile-firebase-user",
        )
        client.force_login(user)

        class ProfileDocument:
            exists = False

            def get(self):
                return self

        class ProfileCollection:
            def document(self, _uid):
                return ProfileDocument()

        class Firestore:
            def collection(self, _name):
                return ProfileCollection()

        with patch(
            "users.firebase_views.get_firestore_client",
            return_value=Firestore(),
        ):
            response = client.get(reverse("profile"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Hồ sơ cá nhân")
        self.assertContains(response, "Chỉnh sửa hồ sơ")
        self.assertEqual(response.context["booking_count"], 0)
        self.assertEqual(response.context["approved_count"], 0)
        self.assertEqual(response.context["booking_hours"], 0.0)
        self.assertEqual(response.context["booking_days"], 0.0)
        self.assertEqual(response.context["pending_count"], 0)

    def test_booking_request_read_action_only_marks_request_notifications(self):
        user = get_user_model().objects.create_user(
            username="notification-user",
            firebase_uid="notification-firebase-user",
        )
        client = Client()
        client.force_login(user)

        request_notification = Mock()
        request_notification.to_dict.return_value = {"type": "BOOKING_REQUEST"}
        status_notification = Mock()
        status_notification.to_dict.return_value = {"type": "BOOKING_STATUS"}

        class NotificationQuery:
            def stream(self):
                return [request_notification, status_notification]

        class Notifications:
            def where(self, **_kwargs):
                return NotificationQuery()

        class UserDocument:
            def collection(self, _name):
                return Notifications()

        class Users:
            def document(self, _uid):
                return UserDocument()

        class Firestore:
            def collection(self, _name):
                return Users()

            def batch(self):
                return batch

        batch = Mock()
        with patch(
            "users.firebase_views.get_firestore_client",
            return_value=Firestore(),
        ):
            response = client.post(
                reverse("mark_notifications_read"),
                data='{"type":"BOOKING_REQUEST"}',
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        batch.update.assert_called_once_with(
            request_notification.reference,
            {"read": True},
        )

    @patch("users.firebase_views.list_user_bookings")
    @patch("users.firebase_views.get_firestore_client")
    def test_profile_stats_use_the_signed_in_users_firestore_bookings(
        self, get_firestore, list_bookings
    ):
        class ProfileDocument:
            exists = False

            def get(self):
                return self

        class ProfileCollection:
            def document(self, _uid):
                return ProfileDocument()

        class Firestore:
            def collection(self, _name):
                return ProfileCollection()

        get_firestore.return_value = Firestore()
        list_bookings.return_value = [
            {
                "status": "APPROVED",
                "start_time": datetime(2026, 12, 8, 10, tzinfo=timezone.utc),
                "end_time": datetime(2026, 12, 8, 11, 30, tzinfo=timezone.utc),
            },
            {
                "status": "APPROVED",
                "start_time": datetime(2026, 12, 8, 12, tzinfo=timezone.utc),
                "end_time": datetime(2026, 12, 8, 14, tzinfo=timezone.utc),
            },
            {
                "status": "CHECKED_IN",
                "start_time": datetime(2026, 12, 8, 14, tzinfo=timezone.utc),
                "end_time": datetime(2026, 12, 8, 15, tzinfo=timezone.utc),
            },
            {"status": "PENDING"},
            {"status": "REJECTED"},
        ]
        user = get_user_model().objects.create_user(
            username="profile-stats-user",
            firebase_uid="profile-stats-firebase-uid",
        )
        client = Client()
        client.force_login(user)

        response = client.get(reverse("profile"))

        self.assertEqual(response.status_code, 200)
        list_bookings.assert_called_once_with(
            get_firestore.return_value,
            "profile-stats-firebase-uid",
        )
        self.assertEqual(response.context["booking_count"], 5)
        self.assertEqual(response.context["approved_count"], 3)
        self.assertEqual(response.context["booking_hours"], 4.5)
        self.assertEqual(response.context["booking_days"], 0.2)
        self.assertEqual(response.context["pending_count"], 1)

    @patch("users.firebase_views.list_user_bookings", return_value=[])
    @patch("users.firebase_views.get_firestore_client")
    def test_profile_edit_updates_django_and_firestore_profile(
        self, get_firestore, _list_bookings
    ):
        class FakeDocument:
            exists = False

            def get(self):
                return self

            def to_dict(self):
                return {}

            def set(self, data, merge=False):
                self.saved = (data, merge)

        class FakeCollection:
            def __init__(self):
                self.document_ref = FakeDocument()

            def document(self, uid):
                return self.document_ref

        class FakeFirestore:
            def collection(self, name):
                return FakeCollection()

        get_firestore.return_value = FakeFirestore()
        user = get_user_model().objects.create_user(
            username="profile-editor",
            firebase_uid="profile-editor-firebase",
        )
        client = Client()
        client.force_login(user)

        response = client.post(
            reverse("profile"),
            {
                "full_name": "Nguyen Minh Anh",
                "phone": "0987654321",
                "department": "Khoa Cong nghe thong tin",
            },
        )

        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertEqual(user.first_name, "Nguyen")
        self.assertEqual(user.last_name, "Minh Anh")
        self.assertContains(response, "Đã cập nhật hồ sơ.")

    @patch(
        "users.firebase_auth.verify_firebase_id_token",
        return_value={
            "uid": "new-firebase-user",
            "email": "new@example.com",
        },
    )
    @patch("users.firebase_views.get_firestore_client")
    def test_registration_creates_django_session_and_user_profile(
        self,
        get_firestore_client,
        verify_token,
    ):
        saved_profiles = []

        class FakeDocument:
            exists = False

            def get(self):
                return self

            def to_dict(self):
                return {}

            def set(self, data, merge=False):
                saved_profiles.append((data, merge))

        class FakeCollection:
            def __init__(self):
                self.document_ref = FakeDocument()

            def document(self, uid):
                self.document_ref.uid = uid
                return self.document_ref

        class FakeFirestore:
            def collection(self, name):
                self.collection_name = name
                return FakeCollection()

        firestore = FakeFirestore()
        get_firestore_client.return_value = firestore
        client = Client()

        response = client.post(
            reverse("firebase_registration"),
            data='{"full_name":"Nguyen Van An","email":"new@example.com"}',
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer valid-id-token",
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["registered"])
        self.assertEqual(response.json()["role"], "USER")
        self.assertTrue(client.session.get("_auth_user_id"))
        user = get_user_model().objects.get(firebase_uid="new-firebase-user")
        self.assertEqual(user.email, "new@example.com")
        self.assertEqual(user.first_name, "Nguyen")
        self.assertEqual(user.last_name, "Van An")
        self.assertEqual(user.role, get_user_model().Role.USER)
        self.assertEqual(
            saved_profiles,
            [(
                {
                    "email": "new@example.com",
                    "display_name": "Nguyen Van An",
                    "role": "USER",
                },
                True,
            )],
        )
        verify_token.assert_called_once_with("valid-id-token")

    @patch(
        "users.firebase_auth.verify_firebase_id_token",
        return_value={
            "uid": "mismatched-firebase-user",
            "email": "actual@example.com",
        },
    )
    def test_registration_rejects_email_mismatch(self, verify_token):
        response = Client().post(
            reverse("firebase_registration"),
            data='{"full_name":"Nguyen Van An","email":"other@example.com"}',
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer valid-id-token",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "email_mismatch")
        verify_token.assert_called_once_with("valid-id-token")

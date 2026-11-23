import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from bookings.services import BookingConflictError, CheckInWindowClosedError


class FirestoreBookingViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="firebase-booker",
            password="test-password",
            firebase_uid="firebase-booker",
        )
        self.start_time = datetime.now(timezone.utc) + timedelta(days=1)
        self.end_time = self.start_time + timedelta(hours=1)
        self.room = {
            "id": "lab-101",
            "pk": "lab-101",
            "name": "Lab 101",
            "capacity": 20,
            "room_type": "LAB",
            "room_type_label": "Phòng Lab",
            "equipment": ["Projector"],
            "is_active": True,
        }

    def _login(self):
        self.client.force_login(self.user)

    def test_room_list_reads_firestore_rooms(self):
        room = {
            **self.room,
            "equipment": ["Projector", "Whiteboard", "Microscope", "Computer"],
        }
        with patch("rooms.views.get_firestore_client"), patch(
            "rooms.views.list_active_rooms",
            return_value=[room],
        ):
            response = self.client.get(reverse("room_list"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Lab 101")
        self.assertContains(response, "20 chỗ")
        self.assertContains(response, "Microscope")
        self.assertContains(response, 'id="room-search"')
        self.assertContains(response, 'id="room-type-filter"')
        self.assertContains(response, 'id="room-capacity-filter"')
        self.assertContains(response, reverse("create_booking", args=["lab-101"]))
        self.assertRegex(
            response.content.decode(),
            r"/static/js/room-catalog\.[a-z0-9]+\.js",
        )

    def test_local_username_password_login_is_disabled(self):
        response = self.client.post(
            reverse("login"),
            {"username": self.user.username, "password": "test-password"},
        )

        self.assertEqual(response.status_code, 405)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_booking_requires_firebase_linked_session(self):
        response = self.client.get(
            reverse("create_booking", args=["lab-101"]),
        )

        self.assertRedirects(
            response,
            f"{reverse('login')}?next={reverse('create_booking', args=['lab-101'])}",
        )

    def test_booking_form_creates_firestore_booking(self):
        self._login()
        db = object()
        with patch("bookings.views.get_firestore_client", return_value=db), patch(
            "bookings.views.get_room",
            return_value=self.room,
        ), patch(
            "bookings.views.create_booking_with_lock",
            return_value={"id": "booking-1", "status": "PENDING"},
        ) as create_booking:
            response = self.client.post(
                reverse("create_booking", args=["lab-101"]),
                {
                    "start_time": self.start_time.strftime("%Y-%m-%dT%H:%M"),
                    "end_time": self.end_time.strftime("%Y-%m-%dT%H:%M"),
                    "attendee_count": 8,
                    "purpose": "Buổi thực hành",
                },
            )

        self.assertRedirects(
            response,
            reverse("my_bookings"),
            fetch_redirect_response=False,
        )
        create_booking.assert_called_once()
        self.assertEqual(create_booking.call_args.kwargs["room_id"], "lab-101")

    def test_booking_form_shows_room_specs_from_firestore(self):
        self._login()
        with patch("bookings.views.get_firestore_client"), patch(
            "bookings.views.get_room",
            return_value=self.room,
        ):
            response = self.client.get(reverse("create_booking", args=["lab-101"]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Lab 101")
        self.assertContains(response, "Tối đa 20 người")
        self.assertContains(response, "Projector")

    def test_booking_form_offers_waitlist_after_firestore_conflict(self):
        self._login()
        with patch("bookings.views.get_firestore_client"), patch(
            "bookings.views.get_room",
            return_value=self.room,
        ), patch(
            "bookings.views.create_booking_with_lock",
            side_effect=BookingConflictError("Room is already booked."),
        ):
            response = self.client.post(
                reverse("create_booking", args=["lab-101"]),
                {
                    "start_time": self.start_time.strftime("%Y-%m-%dT%H:%M"),
                    "end_time": self.end_time.strftime("%Y-%m-%dT%H:%M"),
                    "attendee_count": 8,
                    "purpose": "Buổi thực hành",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("join_waitlist", args=["lab-101"]))
        self.assertContains(response, "Đăng ký chờ khung giờ này")

    def test_waitlist_form_creates_firestore_entry(self):
        self._login()
        with patch("bookings.views.get_firestore_client"), patch(
            "bookings.views.get_room",
            return_value=self.room,
        ), patch(
            "bookings.views.create_waitlist_entry",
            return_value={"id": "waitlist-1", "status": "WAITING"},
        ) as create_waitlist:
            response = self.client.post(
                reverse("join_waitlist", args=["lab-101"]),
                {
                    "start_time": self.start_time.strftime("%Y-%m-%dT%H:%M"),
                    "end_time": self.end_time.strftime("%Y-%m-%dT%H:%M"),
                    "attendee_count": 8,
                    "purpose": "Buổi thực hành",
                },
            )

        self.assertRedirects(
            response,
            reverse("my_bookings"),
            fetch_redirect_response=False,
        )
        create_waitlist.assert_called_once()
        self.assertEqual(create_waitlist.call_args.kwargs["room_id"], "lab-101")

    def test_my_bookings_reads_only_the_signed_in_firebase_user(self):
        self._login()
        with patch("bookings.views.get_firestore_client"), patch(
            "bookings.views.list_user_bookings",
            return_value=[],
        ) as list_bookings, patch(
            "bookings.views.list_user_waitlist_entries",
            return_value=[],
        ):
            response = self.client.get(reverse("my_bookings"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            f'href="{reverse("room_list")}#rooms"',
        )
        list_bookings.assert_called_once()
        self.assertEqual(list_bookings.call_args.args[1], "firebase-booker")

    def test_my_bookings_shows_the_end_date_for_multiday_bookings(self):
        self._login()
        booking = {
            "room": self.room,
            "start_time": datetime(2026, 12, 8, 11, 48, tzinfo=timezone.utc),
            "end_time": datetime(2026, 12, 16, 11, 53, tzinfo=timezone.utc),
            "attendee_count": 8,
            "purpose": "Buổi thực hành",
            "status": "APPROVED",
            "status_label": "Đã duyệt",
        }
        with patch("bookings.views.get_firestore_client"), patch(
            "bookings.views.list_user_bookings",
            return_value=[booking],
        ), patch("bookings.views.list_user_waitlist_entries", return_value=[]):
            response = self.client.get(reverse("my_bookings"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "08/12/2026 18:48 – 16/12/2026 18:53")

    def test_my_bookings_offers_qr_for_owned_approved_booking(self):
        self._login()
        booking = {
            "id": "booking-qr",
            "room": self.room,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "attendee_count": 8,
            "purpose": "Buổi thực hành",
            "status": "APPROVED",
            "status_label": "Đã duyệt",
            "qr_code_token": "1b26e72d-32b2-48e0-a8b5-c24d87cc6707",
        }
        with patch("bookings.views.get_firestore_client"), patch(
            "bookings.views.list_user_bookings",
            return_value=[booking],
        ), patch("bookings.views.list_user_waitlist_entries", return_value=[]):
            response = self.client.get(reverse("my_bookings"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Hiển thị mã QR check-in")
        self.assertContains(response, reverse("booking_qr", args=["booking-qr"]))

    def test_booking_qr_returns_svg_only_to_its_owner(self):
        self._login()
        booking = {
            "id": "booking-qr",
            "user_id": "firebase-booker",
            "status": "APPROVED",
            "qr_code_token": "1b26e72d-32b2-48e0-a8b5-c24d87cc6707",
        }
        with patch("bookings.views.get_firestore_client"), patch(
            "bookings.views.get_booking", return_value=booking
        ):
            response = self.client.get(reverse("booking_qr", args=["booking-qr"]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/svg+xml")
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertIn(b"<svg", response.content)

    def test_booking_qr_is_hidden_from_a_different_user(self):
        self._login()
        booking = {
            "id": "booking-qr",
            "user_id": "someone-else",
            "status": "APPROVED",
            "qr_code_token": "1b26e72d-32b2-48e0-a8b5-c24d87cc6707",
        }
        with patch("bookings.views.get_firestore_client"), patch(
            "bookings.views.get_booking", return_value=booking
        ):
            response = self.client.get(reverse("booking_qr", args=["booking-qr"]))

        self.assertEqual(response.status_code, 404)

    def test_my_bookings_displays_firestore_waitlist_entries(self):
        self._login()
        entry = {
            "room": self.room,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "attendee_count": 8,
            "purpose": "Buổi thực hành",
            "status_label": "Đang chờ",
        }
        with patch("bookings.views.get_firestore_client"), patch(
            "bookings.views.list_user_bookings",
            return_value=[],
        ), patch(
            "bookings.views.list_user_waitlist_entries",
            return_value=[entry],
        ):
            response = self.client.get(reverse("my_bookings"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Danh sách chờ")
        self.assertContains(response, "Lab 101")

    def test_realtime_calendar_page_reads_active_firestore_rooms(self):
        self._login()
        with patch("bookings.views.get_firestore_client"), patch(
            "bookings.views.list_active_rooms",
            return_value=[self.room],
        ) as list_rooms:
            response = self.client.get(reverse("booking_calendar"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Lịch sử dụng phòng")
        self.assertContains(response, "LỊCH ĐƯỢC CẬP NHẬT TRỰC TIẾP")
        self.assertNotContains(response, "Firestore")
        self.assertNotContains(response, "Firebase")
        list_rooms.assert_called_once()

    def test_calendar_api_reads_approved_firestore_events(self):
        self._login()
        event = {
            "id": "booking-1",
            "booking_id": "booking-1",
            "room_id": "lab-101",
            "room_name": "Lab 101",
            "start_time": self.start_time,
            "end_time": self.end_time,
            "status": "APPROVED",
            "attendee_count": 8,
        }
        with patch("bookings.views.get_firestore_client"), patch(
            "bookings.views.list_calendar_events",
            return_value=[event],
        ):
            response = self.client.get(
                reverse("api_booking_events"),
                {
                    "start": self.start_time.isoformat(),
                    "end": self.end_time.isoformat(),
                },
            )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertEqual(payload[0]["id"], "booking-1")
        self.assertEqual(payload[0]["title"], "Lab 101")

    def test_create_booking_api_maps_firestore_conflict_to_409(self):
        self._login()
        with patch(
            "bookings.views.create_booking_with_lock",
            side_effect=BookingConflictError("Room is already booked."),
        ):
            response = self.client.post(
                reverse("api_create_booking", args=["lab-101"]),
                data=json.dumps(
                    {
                        "start_time": self.start_time.isoformat(),
                        "end_time": self.end_time.isoformat(),
                        "attendee_count": 8,
                        "purpose": "Buổi thực hành",
                    }
                ),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "booking_conflict")

    def test_waitlist_api_creates_firestore_entry_for_firebase_user(self):
        self._login()
        result = {"id": "waitlist-1", "status": "WAITING"}
        with patch(
            "bookings.views.create_waitlist_entry",
            return_value=result,
        ) as create_waitlist:
            response = self.client.post(
                reverse("api_join_waitlist", args=["lab-101"]),
                data=json.dumps(
                    {
                        "start_time": self.start_time.isoformat(),
                        "end_time": self.end_time.isoformat(),
                        "attendee_count": 8,
                        "purpose": "Buổi thực hành",
                    }
                ),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json(), result)
        self.assertEqual(create_waitlist.call_args.kwargs["user"].firebase_uid, "firebase-booker")

    def test_only_firestore_approver_can_decide_booking(self):
        self._login()
        with patch("bookings.views.can_approve_bookings", return_value=False):
            denied = self.client.post(
                reverse("api_decide_booking", args=["booking-1"]),
                data='{"decision":"APPROVED"}',
                content_type="application/json",
            )
        self.assertEqual(denied.status_code, 403)

        result = {"id": "booking-1", "status": "APPROVED", "qr_code_token": "token"}
        with patch("bookings.views.can_approve_bookings", return_value=True), patch(
            "bookings.views.decide_booking_with_lock",
            return_value=result,
        ) as decide:
            approved = self.client.post(
                reverse("api_decide_booking", args=["booking-1"]),
                data='{"decision":"APPROVED"}',
                content_type="application/json",
            )

        self.assertEqual(approved.status_code, 200)
        self.assertEqual(approved.json()["qr_code_token"], "token")
        self.assertEqual(decide.call_args.kwargs["approver_id"], "firebase-booker")

    def test_check_in_api_accepts_a_valid_qr_without_user_session(self):
        token = "1b26e72d-32b2-48e0-a8b5-c24d87cc6707"
        result = {
            "booking_id": "booking-1",
            "status": "CHECKED_IN",
            "checked_in_at": self.start_time.isoformat(),
        }
        with patch(
            "bookings.views.check_in_booking_with_lock",
            return_value=result,
        ) as check_in:
            response = self.client.post(
                reverse("api_check_in"),
                data=json.dumps({"qr_code_token": token}),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), result)
        check_in.assert_called_once_with(token=token)

    def test_check_in_api_rejects_malformed_qr_token(self):
        with patch("bookings.views.check_in_booking_with_lock") as check_in:
            response = self.client.post(
                reverse("api_check_in"),
                data=json.dumps({"qr_code_token": "not-a-uuid"}),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 400)
        check_in.assert_not_called()

    def test_check_in_api_reports_closed_checkin_window(self):
        with patch(
            "bookings.views.check_in_booking_with_lock",
            side_effect=CheckInWindowClosedError("Outside window."),
        ):
            response = self.client.post(
                reverse("api_check_in"),
                data=json.dumps(
                    {"qr_code_token": "1b26e72d-32b2-48e0-a8b5-c24d87cc6707"}
                ),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "check_in_window_closed")


class AdminBookingViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="booking-admin",
            firebase_uid="booking-admin-uid",
        )
        self.client.force_login(self.user)
        self.booking = {
            "id": "booking-1",
            "room": {"name": "Lab 101"},
            "start_time": datetime.now(timezone.utc) + timedelta(days=1),
            "end_time": datetime.now(timezone.utc) + timedelta(days=1, hours=1),
            "attendee_count": 8,
            "purpose": "Buổi thực hành",
            "user_id": "firebase-booker",
            "status": "PENDING",
            "status_label": "Chờ duyệt",
        }

    @patch("users.permissions.get_firebase_role", return_value="USER")
    def test_regular_user_cannot_open_booking_queue(self, _get_role):
        response = self.client.get(reverse("admin_bookings"))

        self.assertEqual(response.status_code, 403)

    @patch("users.permissions.get_firebase_role", return_value="APPROVER")
    def test_approver_booking_queue_redirects_to_booking_section(self, _get_role):
        response = self.client.get(reverse("admin_bookings"))

        self.assertRedirects(
            response,
            f"{reverse('admin_rooms')}?section=bookings#room-bookings",
            fetch_redirect_response=False,
        )

    @patch("users.permissions.get_firebase_role", return_value="ADMIN")
    def test_admin_booking_queue_redirects_to_booking_section(self, _get_role):
        response = self.client.get(reverse("admin_bookings"))

        self.assertRedirects(
            response,
            f"{reverse('admin_rooms')}?section=bookings#room-bookings",
            fetch_redirect_response=False,
        )

    @patch("users.permissions.get_firebase_role", return_value="ADMIN")
    @patch("bookings.views.decide_booking_with_lock")
    def test_admin_can_approve_pending_booking_with_a_reason(
        self, decide, _get_role
    ):
        response = self.client.post(
            reverse("admin_booking_decision", args=["booking-1"]),
            {"decision": "APPROVED", "reason": "Đã kiểm tra lịch"},
        )

        self.assertRedirects(
            response,
            f"{reverse('admin_rooms')}?section=bookings#room-bookings",
            fetch_redirect_response=False,
        )
        self.assertEqual(decide.call_args.kwargs["booking_id"], "booking-1")
        self.assertEqual(decide.call_args.kwargs["approver_id"], "booking-admin-uid")
        self.assertTrue(decide.call_args.kwargs["is_approved"])

    @patch("users.permissions.get_firebase_role", return_value="APPROVER")
    @patch("bookings.views.decide_waitlist_with_lock")
    def test_approver_can_approve_waitlist_entry_when_available(
        self, decide, _get_role
    ):
        response = self.client.post(
            reverse("admin_waitlist_decision", args=["waitlist-1"]),
            {"decision": "APPROVED"},
        )

        self.assertRedirects(
            response,
            f"{reverse('admin_rooms')}?section=bookings#room-bookings",
            fetch_redirect_response=False,
        )
        self.assertEqual(
            decide.call_args.kwargs,
            {
                "waitlist_id": "waitlist-1",
                "approver_id": "booking-admin-uid",
                "decision": "APPROVED",
                "reason": "",
            },
        )

    @patch("users.permissions.get_firebase_role", return_value="APPROVER")
    @patch("bookings.views.decide_waitlist_with_lock")
    def test_approver_can_cancel_waitlist_entry_with_reason(
        self, decide, _get_role
    ):
        response = self.client.post(
            reverse("admin_waitlist_decision", args=["waitlist-1"]),
            {"decision": "CANCELLED", "reason": "Không còn nhu cầu."},
        )

        self.assertRedirects(
            response,
            f"{reverse('admin_rooms')}?section=bookings#room-bookings",
            fetch_redirect_response=False,
        )
        self.assertEqual(decide.call_args.kwargs["decision"], "CANCELLED")
        self.assertEqual(decide.call_args.kwargs["reason"], "Không còn nhu cầu.")

    @patch("users.permissions.get_firebase_role", return_value="ADMIN")
    @patch("bookings.views.decide_waitlist_with_lock")
    def test_waitlist_cancellation_requires_a_reason(self, decide, _get_role):
        response = self.client.post(
            reverse("admin_waitlist_decision", args=["waitlist-1"]),
            {"decision": "CANCELLED", "reason": "  "},
        )

        self.assertRedirects(
            response,
            f"{reverse('admin_rooms')}?section=bookings#room-bookings",
            fetch_redirect_response=False,
        )
        decide.assert_not_called()
        messages = list(response.wsgi_request._messages)
        self.assertEqual(
            str(messages[0]), "Vui lòng nhập lý do hủy khỏi danh sách chờ."
        )

    @patch("users.permissions.get_firebase_role", return_value="APPROVER")
    def test_approver_cannot_cancel_approved_booking(self, _get_role):
        response = self.client.post(
            reverse("admin_booking_cancel", args=["booking-1"]),
            {"reason": "Phòng cần bảo trì"},
        )

        self.assertEqual(response.status_code, 403)

    @patch("users.permissions.get_firebase_role", return_value="ADMIN")
    @patch("bookings.views.cancel_approved_booking_with_lock")
    def test_admin_can_cancel_approved_booking_with_a_reason(
        self, cancel_booking, _get_role
    ):
        response = self.client.post(
            reverse("admin_booking_cancel", args=["booking-1"]),
            {"reason": "Phòng cần bảo trì"},
        )

        self.assertRedirects(
            response,
            f"{reverse('admin_rooms')}?section=bookings#room-bookings",
            fetch_redirect_response=False,
        )
        self.assertEqual(
            cancel_booking.call_args.kwargs,
            {
                "booking_id": "booking-1",
                "approver_id": "booking-admin-uid",
                "reason": "Phòng cần bảo trì",
            },
        )

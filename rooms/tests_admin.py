from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from rooms.forms import RoomForm
from rooms.services import (
    DuplicateRoomNameError,
    RoomCapacityConflictError,
    create_room,
    delete_room,
    RoomInUseError,
    RoomNotFoundError,
    set_room_active,
    update_room,
)


class RoomFormTests(TestCase):
    def test_form_normalizes_equipment_and_requires_positive_capacity(self):
        form = RoomForm(
            {
                "name": "  Phòng học 301  ",
                "capacity": "20",
                "room_type": "CLASSROOM",
                "equipment": "Máy chiếu\n Bảng trắng \nMáy chiếu",
                "is_active": "on",
            }
        )

        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data["name"], "Phòng học 301")
        self.assertEqual(
            form.cleaned_data["equipment"],
            ["Máy chiếu", "Bảng trắng"],
        )

        form = RoomForm(
            {
                "name": "Phòng học 301",
                "capacity": "0",
                "room_type": "CLASSROOM",
            }
        )
        self.assertFalse(form.is_valid())
        self.assertIn("capacity", form.errors)


class RoomManagementServiceTests(TestCase):
    def setUp(self):
        self.data = {
            "name": "Phòng học 301",
            "capacity": 20,
            "room_type": "CLASSROOM",
            "equipment": ["Máy chiếu"],
            "is_active": True,
        }

    def test_create_room_writes_a_new_document_with_audit_fields(self):
        db = Mock()
        collection = db.collection.return_value
        collection.stream.return_value = []
        room_ref = collection.document.return_value
        room_ref.id = "room-301"

        result = create_room(db, data=self.data, actor_id="admin-uid")

        self.assertEqual(result["id"], "room-301")
        payload = room_ref.create.call_args.args[0]
        self.assertEqual(payload["created_by"], "admin-uid")
        self.assertEqual(payload["updated_by"], "admin-uid")
        self.assertEqual(payload["equipment"], ["Máy chiếu"])

    def test_room_name_is_unique_case_insensitively(self):
        db = Mock()
        snapshot = Mock(id="room-existing")
        snapshot.to_dict.return_value = {"name": "Phòng học 301"}
        db.collection.return_value.stream.return_value = [snapshot]

        with self.assertRaises(DuplicateRoomNameError):
            create_room(
                db,
                data={**self.data, "name": "phòng học 301"},
                actor_id="admin-uid",
            )

    def test_update_room_excludes_itself_from_duplicate_check(self):
        db = Mock()
        collection = db.collection.return_value
        room_ref = collection.document.return_value
        room_ref.get.return_value.exists = True
        snapshot = Mock(id="room-301")
        snapshot.to_dict.return_value = {"name": "Phòng học 301"}
        collection.stream.return_value = [snapshot]

        result = update_room(
            db,
            room_id="room-301",
            data=self.data,
            actor_id="admin-uid",
        )

        self.assertEqual(result["id"], "room-301")
        room_ref.update.assert_called_once()

    def test_capacity_cannot_be_lowered_below_a_scheduled_booking(self):
        db = Mock()
        rooms = Mock()
        room_ref = Mock()
        room_snapshot = Mock(exists=True)
        room_snapshot.to_dict.return_value = {"capacity": 30}
        room_ref.get.return_value = room_snapshot
        rooms.document.return_value = room_ref

        bookings = Mock()
        query = Mock()
        query.where.return_value = query
        scheduled = Mock()
        scheduled.to_dict.return_value = {
            "end_time": datetime.now(timezone.utc) + timedelta(days=1),
            "attendee_count": 24,
        }
        query.stream.return_value = [scheduled]
        bookings.where.return_value = query
        db.collection.side_effect = {"rooms": rooms, "bookings": bookings}.__getitem__

        with self.assertRaises(RoomCapacityConflictError):
            update_room(
                db,
                room_id="room-301",
                data={**self.data, "capacity": 20},
                actor_id="admin-uid",
            )

        room_ref.update.assert_not_called()

    def test_status_change_is_soft_delete_and_preserves_room_document(self):
        db = Mock()
        room_ref = db.collection.return_value.document.return_value
        room_ref.get.return_value.exists = True

        set_room_active(
            db,
            room_id="room-301",
            is_active=False,
            actor_id="admin-uid",
        )

        self.assertFalse(room_ref.delete.called)
        self.assertFalse(room_ref.update.call_args.args[0]["is_active"])

    def test_delete_room_removes_document_when_no_future_booking_exists(self):
        db = Mock()
        rooms = Mock()
        room_ref = Mock()
        room_snapshot = Mock(exists=True)
        room_snapshot.to_dict.return_value = {"name": "Phòng 301"}
        room_ref.get.return_value = room_snapshot
        rooms.document.return_value = room_ref

        bookings = Mock()
        bookings.where.return_value.where.return_value.stream.return_value = []
        db.collection.side_effect = {"rooms": rooms, "bookings": bookings}.__getitem__

        result = delete_room(db, room_id="room-301")

        self.assertEqual(result["id"], "room-301")
        room_ref.delete.assert_called_once()

    def test_delete_room_is_rejected_when_future_booking_exists(self):
        db = Mock()
        rooms = Mock()
        room_ref = Mock()
        room_snapshot = Mock(exists=True)
        room_snapshot.to_dict.return_value = {"name": "Phòng 301"}
        room_ref.get.return_value = room_snapshot
        rooms.document.return_value = room_ref

        bookings = Mock()
        query = Mock()
        query.where.return_value = query
        scheduled = Mock()
        scheduled.to_dict.return_value = {
            "end_time": datetime.now(timezone.utc) + timedelta(days=1),
        }
        query.stream.return_value = [scheduled]
        db.collection.side_effect = {"rooms": rooms, "bookings": bookings}.__getitem__
        bookings.where.return_value = query

        with self.assertRaises(RoomInUseError):
            delete_room(db, room_id="room-301")

        room_ref.delete.assert_not_called()


class AdminRoomViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="room-admin",
            firebase_uid="room-admin-uid",
        )
        self.client.force_login(self.user)

    @patch("users.permissions.get_firebase_role", return_value="ADMIN")
    @patch("rooms.views.get_firestore_client")
    @patch("rooms.views.list_rooms")
    @patch("rooms.views.list_bookings_by_status")
    @patch("rooms.views.list_waitlist_entries", return_value=[])
    def test_booking_schedule_shows_admin_cancel_and_realtime_indicator(
        self, _list_waitlist, list_bookings, list_rooms, get_firestore, _get_role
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
        list_rooms.return_value = [
            {
                "id": "room-301",
                "name": "Phòng học 301",
                "room_type_label": "Phòng học",
                "capacity": 20,
                "is_active": True,
            }
        ]
        list_bookings.return_value = [
            {
                "id": "booking-1",
                "room_id": "room-301",
                "user_id": "booker-uid",
                "start_time": datetime.now(timezone.utc) + timedelta(days=1),
                "end_time": datetime.now(timezone.utc) + timedelta(days=1, hours=1),
                "attendee_count": 8,
                "purpose": "Buổi thực hành",
                "status": "APPROVED",
                "status_label": "Đã duyệt",
            },
            {
                "id": "booking-pending",
                "room_id": "room-301",
                "user_id": "requester-uid",
                "start_time": datetime.now(timezone.utc) + timedelta(days=2),
                "end_time": datetime.now(timezone.utc) + timedelta(days=2, hours=1),
                "attendee_count": 5,
                "purpose": "Buổi ôn tập",
                "status": "PENDING",
                "status_label": "Chờ duyệt",
            },
            {
                "id": "booking-checked-in",
                "room_id": "room-301",
                "user_id": "checked-in-user",
                "start_time": datetime.now(timezone.utc) + timedelta(days=3),
                "end_time": datetime.now(timezone.utc) + timedelta(days=3, hours=1),
                "attendee_count": 4,
                "purpose": "Buổi thực hành",
                "status": "CHECKED_IN",
                "status_label": "Đã check-in",
            },
        ]

        response = self.client.get(
            reverse("admin_rooms"),
            {"section": "bookings"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Hủy lịch")
        self.assertContains(response, reverse("admin_booking_cancel", args=["booking-1"]))
        self.assertContains(response, "Duyệt")
        self.assertContains(response, 'data-decision="APPROVED"')
        self.assertContains(response, 'data-decision="REJECTED"')
        self.assertContains(response, "Đã check-in")
        self.assertContains(response, 'id="booking-request-indicator"')
        self.assertContains(
            response, "Khi bấm Duyệt, Từ chối hoặc Hủy khỏi hàng chờ"
        )
        self.assertContains(response, 'data-decision-status')
        self.assertContains(
            response, reverse("api_decision_reason", args=["booking-pending"])
        )

    @patch("users.permissions.get_firebase_role", return_value="APPROVER")
    @patch("rooms.views.get_firestore_client")
    @patch("rooms.views.list_rooms")
    @patch("rooms.views.list_bookings_by_status", return_value=[])
    @patch("rooms.views.list_waitlist_entries")
    def test_booking_schedule_lists_waitlist_requests_and_requester(
        self, list_waitlist, _list_bookings, list_rooms, get_firestore, _get_role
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

        requester = get_user_model().objects.create_user(
            username="waitlist-user",
            first_name="Nguyen",
            last_name="Dat",
            firebase_uid="waitlist-user-uid",
        )
        get_firestore.return_value = Firestore()
        list_rooms.return_value = [
            {
                "id": "room-301",
                "name": "Phòng G503",
                "room_type_label": "Phòng học",
                "capacity": 40,
                "is_active": True,
            }
        ]
        list_waitlist.return_value = [
            {
                "id": "waitlist-1",
                "room_id": "room-301",
                "user_id": requester.firebase_uid,
                "start_time": datetime(2026, 11, 30, 0, tzinfo=timezone.utc),
                "end_time": datetime(2026, 11, 30, 4, tzinfo=timezone.utc),
                "attendee_count": 14,
                "purpose": "Buổi học bù",
                "status": "WAITING",
                "status_label": "Chờ phòng trống",
            }
        ]

        response = self.client.get(
            reverse("admin_rooms"),
            {"section": "bookings", "booking_status": "WAITING"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Danh sách chờ")
        self.assertContains(response, "Phòng G503")
        self.assertContains(response, "30/11/2026 07:00")
        self.assertContains(response, "14 người")
        self.assertContains(response, "Chờ phòng trống")
        self.assertContains(response, "khung giờ đã trống")
        self.assertContains(response, "Duyệt")
        self.assertContains(response, "Hủy khỏi hàng chờ")
        self.assertContains(response, "management-waitlist-decision-form")
        self.assertContains(
            response,
            reverse("api_waitlist_decision_reason", args=["waitlist-1"]),
        )
        self.assertContains(response, "Ghi chú cho AI (không bắt buộc)")
        self.assertContains(
            response, reverse("admin_waitlist_decision", args=["waitlist-1"])
        )
        self.assertContains(response, "Nguyen Dat")
        list_waitlist.assert_called_once()

    @patch("users.permissions.get_firebase_role", return_value="USER")
    def test_regular_user_cannot_open_admin_dashboard(self, _get_role):
        response = self.client.get(reverse("admin_dashboard"))

        self.assertEqual(response.status_code, 403)

    @patch("users.permissions.get_firebase_role", return_value="APPROVER")
    @patch("rooms.views.get_firestore_client", return_value=object())
    @patch("rooms.views.list_rooms", return_value=[])
    @patch("rooms.views.list_bookings_by_status", return_value=[])
    def test_approver_can_open_booking_management_section(
        self, _list_bookings, _list_rooms, _db, _get_role
    ):
        response = self.client.get(reverse("admin_rooms"))

        self.assertEqual(response.status_code, 200)

    @patch("users.permissions.get_firebase_role", return_value="ADMIN")
    @patch("rooms.views.get_firestore_client", return_value=object())
    @patch("rooms.views.list_rooms", return_value=[])
    @patch("rooms.views.list_bookings_by_status", return_value=[])
    def test_admin_dashboard_shows_management_sections(
        self, _pending, _rooms, _db, _get_role
    ):
        response = self.client.get(reverse("admin_dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Tổng quan hoạt động")
        self.assertContains(response, "Quản lý phòng")
        self.assertContains(response, "Duyệt lịch")
        self.assertNotContains(response, ">Quản trị</a>")

    @patch("users.permissions.get_firebase_role", return_value="ADMIN")
    @patch("rooms.views.get_firestore_client", return_value=object())
    @patch("rooms.views.create_room")
    def test_admin_can_create_room_from_management_form(
        self, create_room_mock, _db, _get_role
    ):
        response = self.client.post(
            reverse("admin_rooms"),
            {
                "name": "Phòng học 301",
                "capacity": "20",
                "room_type": "CLASSROOM",
                "equipment": "Máy chiếu\nBảng trắng",
                "is_active": "on",
            },
        )

        self.assertRedirects(
            response,
            f"{reverse('admin_rooms')}?section=rooms",
            fetch_redirect_response=False,
        )
        create_room_mock.assert_called_once()
        self.assertEqual(create_room_mock.call_args.kwargs["actor_id"], "room-admin-uid")

    @patch("users.permissions.get_firebase_role", return_value="ADMIN")
    @patch("rooms.views.get_firestore_client", return_value=object())
    @patch(
        "rooms.views.get_room",
        return_value={
            "id": "room-301",
            "name": "Phòng học 301",
            "capacity": 20,
            "room_type": "CLASSROOM",
            "equipment": ["Máy chiếu"],
            "is_active": True,
        },
    )
    @patch("rooms.views.update_room")
    def test_admin_can_edit_room_details(
        self, update_room_mock, _get_room, _db, _get_role
    ):
        response = self.client.post(
            reverse("admin_room_edit", args=["room-301"]),
            {
                "name": "Phòng học 301",
                "capacity": "24",
                "room_type": "CLASSROOM",
                "equipment": "Máy chiếu\nBảng trắng",
                "is_active": "on",
            },
        )

        self.assertRedirects(
            response,
            f"{reverse('admin_rooms')}?section=rooms",
            fetch_redirect_response=False,
        )
        self.assertEqual(update_room_mock.call_args.kwargs["room_id"], "room-301")
        self.assertEqual(update_room_mock.call_args.kwargs["data"]["capacity"], 24)

    @patch("users.permissions.get_firebase_role", return_value="ADMIN")
    @patch("rooms.views.get_firestore_client", return_value=object())
    @patch("rooms.views.set_room_active")
    def test_admin_can_soft_delete_room_without_removing_history(
        self, set_active, _db, _get_role
    ):
        response = self.client.post(
            reverse("admin_room_status", args=["room-301"]),
            {"is_active": "false"},
        )

        self.assertRedirects(
            response,
            f"{reverse('admin_rooms')}?section=rooms",
            fetch_redirect_response=False,
        )
        self.assertEqual(set_active.call_args.kwargs["room_id"], "room-301")
        self.assertFalse(set_active.call_args.kwargs["is_active"])

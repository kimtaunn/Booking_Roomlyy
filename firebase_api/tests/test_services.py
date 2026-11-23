import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from firebase_api.services import (
    BookingNotFound,
    CapacityExceeded,
    CheckInWindowClosed,
    RoomUnavailable,
    WaitlistNotNeeded,
    _as_utc,
    _check_room_rules,
    _find_overlap,
    cancel_approved_booking,
    check_in_booking,
    create_booking_with_lock,
    create_waitlist_entry,
    decide_waitlist_entry,
    InvalidBookingState,
    InvalidWaitlistState,
    BookingConflict,
)
from firebase_api.schemas import BookingCreate, WaitlistCreate


class Snapshot:
    def __init__(self, snapshot_id, start_time, end_time):
        self.id = snapshot_id
        self._data = {"start_time": start_time, "end_time": end_time}

    def to_dict(self):
        return self._data


class BookingRuleTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 6, 1, 10, tzinfo=timezone.utc)
        self.end = self.start + timedelta(hours=1)

    def _checkin_db(self, status="APPROVED"):
        token = "1b26e72d-32b2-48e0-a8b5-c24d87cc6707"
        booking_data = {
            "status": status,
            "qr_code_token": token,
            "start_time": self.start,
        }
        booking_snapshot = Mock(exists=True)
        booking_snapshot.to_dict.return_value = booking_data
        booking_ref = Mock(id="booking-1")
        booking_ref.get.return_value = booking_snapshot
        booking_collection = Mock()
        booking_collection.document.return_value = booking_ref
        token_query = Mock()
        token_query.stream.return_value = [Mock(id="booking-1")]
        booking_collection.where.return_value = token_query
        db = Mock()
        db.collection.side_effect = {"bookings": booking_collection}.__getitem__
        transaction = Mock()
        db.transaction.return_value = transaction
        return db, transaction, booking_ref, token, token_query

    def test_check_in_records_time_at_both_inclusive_window_boundaries(self):
        for checked_in_at in (
            self.start - timedelta(minutes=15),
            self.start + timedelta(minutes=15),
        ):
            with self.subTest(checked_in_at=checked_in_at):
                db, transaction, booking_ref, token, _ = self._checkin_db()
                with patch(
                    "firebase_api.services.firestore.transactional",
                    side_effect=lambda fn: fn,
                ):
                    result = check_in_booking(
                        db,
                        token=token,
                        checked_in_at=checked_in_at,
                    )

                self.assertEqual(result["status"], "CHECKED_IN")
                self.assertEqual(result["checked_in_at"], checked_in_at.isoformat())
                update = transaction.update.call_args.args[1]
                self.assertEqual(update["status"], "CHECKED_IN")
                self.assertEqual(update["checked_in_at"], checked_in_at)
                self.assertEqual(transaction.update.call_args.args[0], booking_ref)

    def test_check_in_rejects_time_outside_window(self):
        db, transaction, _, token, _ = self._checkin_db()

        with patch(
            "firebase_api.services.firestore.transactional",
            side_effect=lambda fn: fn,
        ), self.assertRaises(CheckInWindowClosed):
            check_in_booking(
                db,
                token=token,
                checked_in_at=self.start + timedelta(minutes=15, seconds=1),
            )

        transaction.update.assert_not_called()

    def test_check_in_rejects_reuse_after_success(self):
        db, transaction, _, token, _ = self._checkin_db(status="CHECKED_IN")

        with patch(
            "firebase_api.services.firestore.transactional",
            side_effect=lambda fn: fn,
        ), self.assertRaises(InvalidBookingState):
            check_in_booking(
                db,
                token=token,
                checked_in_at=self.start,
            )

        transaction.update.assert_not_called()

    def test_check_in_rejects_unknown_token(self):
        db, transaction, _, token, token_query = self._checkin_db()
        token_query.stream.return_value = []

        with self.assertRaises(BookingNotFound):
            check_in_booking(db, token="unknown")

        transaction.update.assert_not_called()

    def test_overlap_detects_intersection_but_allows_back_to_back(self):
        overlapping = Snapshot(
            "overlap",
            self.start + timedelta(minutes=30),
            self.end + timedelta(minutes=30),
        )
        adjacent = Snapshot(
            "adjacent",
            self.end,
            self.end + timedelta(hours=1),
        )

        self.assertEqual(_find_overlap([overlapping], self.start, self.end), overlapping)
        self.assertIsNone(_find_overlap([adjacent], self.start, self.end))

    def test_overlap_can_ignore_booking_being_decided(self):
        current = Snapshot("current", self.start, self.end)

        self.assertIsNone(
            _find_overlap(
                [current],
                self.start,
                self.end,
                exclude_booking_id="current",
            )
        )

    def test_capacity_and_room_activity_rules(self):
        with self.assertRaises(CapacityExceeded):
            _check_room_rules({"capacity": 4, "is_active": True}, 5)
        with self.assertRaises(RoomUnavailable):
            _check_room_rules({"capacity": 10, "is_active": False}, 1)

    def test_datetime_is_normalized_to_utc_and_naive_time_rejected(self):
        local_time = datetime.fromisoformat("2026-06-01T12:00:00+02:00")
        self.assertEqual(_as_utc(local_time), self.start)
        with self.assertRaises(ValueError):
            _as_utc(datetime(2026, 6, 1, 10))

    def test_booking_request_requires_timezone_and_positive_interval(self):
        with self.assertRaises(ValueError):
            BookingCreate(
                room_id="room-1",
                start_time="2026-06-01T10:00:00",
                end_time="2026-06-01T11:00:00Z",
                attendee_count=2,
                purpose="Study group",
            )
        with self.assertRaises(ValueError):
            BookingCreate(
                room_id="room-1",
                start_time="2026-06-01T11:00:00Z",
                end_time="2026-06-01T10:00:00Z",
                attendee_count=2,
                purpose="Study group",
            )

    def _waitlist_db(self, overlapping_bookings):
        db = Mock()
        room_ref = Mock()
        room_ref.get.return_value = Mock(
            exists=True,
            to_dict=lambda: {"capacity": 10, "is_active": True},
        )
        room_collection = Mock()
        room_collection.document.return_value = room_ref

        booking_query = Mock()
        booking_query.where.return_value = booking_query
        booking_query.get.return_value = overlapping_bookings
        booking_collection = Mock()
        booking_collection.where.return_value = booking_query

        waitlist_ref = Mock(id="waitlist-1")
        waitlist_collection = Mock()
        waitlist_collection.document.return_value = waitlist_ref
        approver_profile = Mock(id="approver-1")
        requester_profile = Mock(id="user-1")
        approver_query = Mock()
        approver_query.where.return_value = approver_query
        approver_query.stream.return_value = [approver_profile, requester_profile]
        user_collection = Mock()
        user_collection.where.return_value = approver_query
        approver_notifications = Mock()
        notification_ref = Mock()
        approver_document = Mock()
        approver_document.collection.return_value = approver_notifications
        approver_notifications.document.return_value = notification_ref
        user_collection.document.return_value = approver_document
        db.collection.side_effect = {
            "rooms": room_collection,
            "bookings": booking_collection,
            "waitlist": waitlist_collection,
            "users": user_collection,
        }.__getitem__
        transaction = Mock()
        db.transaction.return_value = transaction
        return db, transaction, room_ref, waitlist_ref

    def _waitlist_decision_db(self, conflicts=None, status="WAITING"):
        db = Mock()
        waitlist_data = {
            "room_id": "room-1",
            "user_id": "user-1",
            "start_time": self.start,
            "end_time": self.end,
            "attendee_count": 4,
            "purpose": "Lab work",
            "status": status,
            "created_at": self.start,
        }
        waitlist_snapshot = Mock(exists=True)
        waitlist_snapshot.to_dict.return_value = waitlist_data
        waitlist_ref = Mock(id="waitlist-1")
        waitlist_ref.get.return_value = waitlist_snapshot
        waitlist_collection = Mock()
        waitlist_collection.document.return_value = waitlist_ref

        room_snapshot = Mock(exists=True)
        room_snapshot.to_dict.return_value = {
            "name": "Lab 101",
            "capacity": 10,
            "is_active": True,
        }
        room_ref = Mock()
        room_ref.get.return_value = room_snapshot
        room_collection = Mock()
        room_collection.document.return_value = room_ref

        booking_ref = Mock(id="booking-new")
        booking_query = Mock()
        booking_query.where.return_value = booking_query
        booking_query.get.return_value = conflicts or []
        booking_collection = Mock()
        booking_collection.document.return_value = booking_ref
        booking_collection.where.return_value = booking_query

        calendar_ref = Mock()
        calendar_collection = Mock()
        calendar_collection.document.return_value = calendar_ref
        notification_ref = Mock()
        notifications = Mock()
        notifications.document.return_value = notification_ref
        user_document = Mock()
        user_document.collection.return_value = notifications
        user_collection = Mock()
        user_collection.document.return_value = user_document

        db.collection.side_effect = {
            "waitlist": waitlist_collection,
            "rooms": room_collection,
            "bookings": booking_collection,
            "calendar_events": calendar_collection,
            "users": user_collection,
        }.__getitem__
        transaction = Mock()
        db.transaction.return_value = transaction
        return db, transaction, waitlist_ref, room_ref

    def test_new_booking_creates_realtime_notifications_for_approvers(self):
        db = Mock()
        room_ref = Mock()
        room_ref.get.return_value = Mock(
            exists=True,
            to_dict=lambda: {"capacity": 10, "is_active": True},
        )
        room_collection = Mock()
        room_collection.document.return_value = room_ref

        booking_ref = Mock(id="booking-1")
        booking_collection = Mock()
        booking_collection.document.return_value = booking_ref
        booking_query = Mock()
        booking_query.where.return_value = booking_query
        booking_query.get.return_value = []
        booking_collection.where.return_value = booking_query

        profiles = [Mock(id="approver-1"), Mock(id="booker-1")]
        profile_query = Mock()
        profile_query.where.return_value = profile_query
        profile_query.stream.return_value = profiles
        user_collection = Mock()
        user_collection.where.return_value = profile_query
        approver_notifications = Mock()
        approver_ref = Mock()
        approver_ref.collection.return_value = approver_notifications
        approver_notifications.document.return_value = Mock()
        user_collection.document.return_value = approver_ref

        db.collection.side_effect = {
            "rooms": room_collection,
            "bookings": booking_collection,
            "users": user_collection,
        }.__getitem__
        transaction = Mock()
        db.transaction.return_value = transaction

        with patch("firebase_api.services.firestore.transactional", side_effect=lambda fn: fn):
            booking = create_booking_with_lock(
                db,
                room_id="room-1",
                start_time=self.start,
                end_time=self.end,
                user_id="booker-1",
                attendee_count=4,
                purpose="Lab work",
            )

        self.assertEqual(booking["status"], "PENDING")
        self.assertEqual(transaction.create.call_count, 2)
        notification_data = transaction.create.call_args_list[1].args[1]
        self.assertEqual(notification_data["type"], "BOOKING_REQUEST")
        self.assertFalse(notification_data["read"])
        approver_notifications.document.assert_called_once_with(
            "booking_request_booking-1"
        )

    def test_admin_can_cancel_approved_booking_and_remove_calendar_event(self):
        db = Mock()
        booking_ref = Mock()
        booking_ref.get.return_value = Mock(
            exists=True,
            to_dict=lambda: {
                "status": "APPROVED",
                "room_id": "room-1",
                "user_id": "booker-1",
            },
        )
        booking_collection = Mock()
        booking_collection.document.return_value = booking_ref

        room_ref = Mock()
        room_ref.get.return_value = Mock(exists=True)
        room_collection = Mock()
        room_collection.document.return_value = room_ref

        user_notifications = Mock()
        user_ref = Mock()
        user_ref.collection.return_value = user_notifications
        user_notifications.document.return_value = Mock()
        user_collection = Mock()
        user_collection.document.return_value = user_ref

        calendar_ref = Mock()
        calendar_collection = Mock()
        calendar_collection.document.return_value = calendar_ref
        db.collection.side_effect = {
            "bookings": booking_collection,
            "rooms": room_collection,
            "users": user_collection,
            "calendar_events": calendar_collection,
        }.__getitem__
        transaction = Mock()
        db.transaction.return_value = transaction

        with patch("firebase_api.services.firestore.transactional", side_effect=lambda fn: fn):
            result = cancel_approved_booking(
                db,
                booking_id="booking-1",
                approver_id="admin-1",
                reason="Phòng cần bảo trì",
            )

        self.assertEqual(result["status"], "CANCELLED")
        booking_update = next(
            call for call in transaction.update.call_args_list
            if call.args[0] == booking_ref
        )
        self.assertEqual(booking_update.args[1]["status"], "CANCELLED")
        self.assertEqual(booking_update.args[1]["decided_by"], "admin-1")
        transaction.delete.assert_called_once_with(calendar_ref)
        self.assertEqual(transaction.create.call_args.args[1]["status"], "CANCELLED")

    def test_only_approved_booking_can_be_cancelled(self):
        db = Mock()
        booking_ref = Mock()
        booking_ref.get.return_value = Mock(
            exists=True,
            to_dict=lambda: {"status": "PENDING"},
        )
        booking_collection = Mock()
        booking_collection.document.return_value = booking_ref
        db.collection.side_effect = {"bookings": booking_collection}.__getitem__
        transaction = Mock()
        db.transaction.return_value = transaction

        with patch("firebase_api.services.firestore.transactional", side_effect=lambda fn: fn):
            with self.assertRaises(InvalidBookingState):
                cancel_approved_booking(
                    db,
                    booking_id="booking-1",
                    approver_id="admin-1",
                    reason="Phòng cần bảo trì",
                )

        transaction.update.assert_not_called()
        transaction.delete.assert_not_called()

    def test_waitlist_is_created_only_for_an_overlapping_approved_booking(self):
        conflict = Snapshot(
            "approved-1",
            self.start + timedelta(minutes=15),
            self.end + timedelta(minutes=15),
        )
        db, transaction, room_ref, waitlist_ref = self._waitlist_db([conflict])

        with patch("firebase_api.services.firestore.transactional", side_effect=lambda fn: fn):
            entry = create_waitlist_entry(
                db,
                room_id="room-1",
                start_time=self.start,
                end_time=self.end,
                user_id="user-1",
                attendee_count=4,
                purpose="Lab work",
            )

        self.assertEqual(entry["id"], "waitlist-1")
        self.assertEqual(entry["status"], "WAITING")
        transaction.update.assert_called_once()
        self.assertEqual(transaction.update.call_args.args[0], room_ref)
        self.assertEqual(transaction.create.call_count, 2)
        self.assertEqual(transaction.create.call_args_list[0].args[0], waitlist_ref)
        notification_data = transaction.create.call_args_list[1].args[1]
        self.assertEqual(notification_data["type"], "WAITLIST_REQUEST")
        self.assertEqual(notification_data["waitlist_id"], "waitlist-1")
        self.assertEqual(notification_data["status"], "WAITING")
        self.assertFalse(notification_data["read"])

    def test_waitlist_rejects_a_time_with_no_approved_conflict(self):
        db, transaction, _, _ = self._waitlist_db([])

        with patch("firebase_api.services.firestore.transactional", side_effect=lambda fn: fn):
            with self.assertRaises(WaitlistNotNeeded):
                create_waitlist_entry(
                    db,
                    room_id="room-1",
                    start_time=self.start,
                    end_time=self.end,
                    user_id="user-1",
                    attendee_count=4,
                    purpose="Lab work",
                )

        transaction.update.assert_not_called()
        transaction.create.assert_not_called()

    def test_waitlist_approval_creates_approved_booking_and_calendar_event(self):
        db, transaction, waitlist_ref, room_ref = self._waitlist_decision_db()

        with patch("firebase_api.services.firestore.transactional", side_effect=lambda fn: fn):
            result = decide_waitlist_entry(
                db,
                waitlist_id="waitlist-1",
                approver_id="approver-1",
                decision="APPROVED",
                reason="Đã kiểm tra lịch và phòng phù hợp.",
            )

        self.assertEqual(result["status"], "APPROVED")
        self.assertEqual(result["id"], "booking-new")
        self.assertTrue(result["qr_code_token"])
        creates = transaction.create.call_args_list
        self.assertEqual(creates[0].args[1]["status"], "APPROVED")
        self.assertEqual(creates[0].args[1]["waitlist_id"], "waitlist-1")
        self.assertEqual(
            creates[0].args[1]["decision_reason"],
            "Đã kiểm tra lịch và phòng phù hợp.",
        )
        self.assertEqual(creates[1].args[1]["booking_id"], "booking-new")
        self.assertEqual(creates[2].args[1]["type"], "WAITLIST_STATUS")
        self.assertEqual(creates[2].args[1]["status"], "APPROVED")
        self.assertIn(
            "Đã kiểm tra lịch và phòng phù hợp.",
            creates[2].args[1]["message"],
        )
        self.assertTrue(
            any(
                call.args[0] == waitlist_ref
                and call.args[1]["status"] == "APPROVED"
                and call.args[1]["decision_reason"]
                == "Đã kiểm tra lịch và phòng phù hợp."
                for call in transaction.update.call_args_list
            )
        )
        self.assertTrue(
            any(call.args[0] == room_ref for call in transaction.update.call_args_list)
        )

    def test_waitlist_cannot_be_approved_while_booking_conflicts(self):
        conflict = Snapshot(
            "approved-1",
            self.start + timedelta(minutes=15),
            self.end + timedelta(minutes=15),
        )
        db, transaction, _, _ = self._waitlist_decision_db([conflict])

        with patch("firebase_api.services.firestore.transactional", side_effect=lambda fn: fn):
            with self.assertRaises(BookingConflict):
                decide_waitlist_entry(
                    db,
                    waitlist_id="waitlist-1",
                    approver_id="approver-1",
                    decision="APPROVED",
                )

        transaction.update.assert_not_called()
        transaction.create.assert_not_called()

    def test_waitlist_cancellation_keeps_history_and_notifies_user(self):
        db, transaction, waitlist_ref, room_ref = self._waitlist_decision_db()

        with patch("firebase_api.services.firestore.transactional", side_effect=lambda fn: fn):
            result = decide_waitlist_entry(
                db,
                waitlist_id="waitlist-1",
                approver_id="approver-1",
                decision="CANCELLED",
                reason="Người đặt đã hủy nhu cầu.",
            )

        self.assertEqual(result, {"id": "waitlist-1", "status": "CANCELLED"})
        transaction.update.assert_called_once()
        self.assertEqual(transaction.update.call_args.args[0], waitlist_ref)
        self.assertEqual(
            transaction.update.call_args.args[1]["decision_reason"],
            "Người đặt đã hủy nhu cầu.",
        )
        self.assertEqual(transaction.create.call_args.args[1]["type"], "WAITLIST_STATUS")
        self.assertEqual(transaction.create.call_args.args[1]["status"], "CANCELLED")
        room_ref.get.assert_not_called()

    def test_waitlist_cannot_be_decided_twice(self):
        db, transaction, _, _ = self._waitlist_decision_db(status="CANCELLED")

        with patch("firebase_api.services.firestore.transactional", side_effect=lambda fn: fn):
            with self.assertRaises(InvalidWaitlistState):
                decide_waitlist_entry(
                    db,
                    waitlist_id="waitlist-1",
                    approver_id="approver-1",
                    decision="APPROVED",
                )

        transaction.update.assert_not_called()
        transaction.create.assert_not_called()

    def test_waitlist_request_requires_timezone_and_positive_interval(self):
        with self.assertRaises(ValueError):
            WaitlistCreate(
                start_time="2026-06-01T10:00:00",
                end_time="2026-06-01T11:00:00Z",
                attendee_count=2,
                purpose="Study group",
            )
        with self.assertRaises(ValueError):
            WaitlistCreate(
                start_time="2026-06-01T11:00:00Z",
                end_time="2026-06-01T10:00:00Z",
                attendee_count=2,
                purpose="Study group",
            )


if __name__ == "__main__":
    unittest.main()

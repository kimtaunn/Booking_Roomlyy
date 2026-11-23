import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from firebase_api.repository import get_waitlist_entry, list_user_waitlist_entries


class UserWaitlistRepositoryTests(unittest.TestCase):
    def test_get_waitlist_entry_includes_room_details(self):
        waitlist_snapshot = Mock()
        waitlist_snapshot.exists = True
        waitlist_snapshot.id = "waitlist-1"
        waitlist_snapshot.to_dict.return_value = {
            "room_id": "room-1",
            "status": "WAITING",
        }
        room_snapshot = Mock()
        room_snapshot.exists = True
        room_snapshot.id = "room-1"
        room_snapshot.to_dict.return_value = {"name": "Phòng G503"}
        waitlist_collection = Mock()
        waitlist_collection.document.return_value.get.return_value = waitlist_snapshot
        room_collection = Mock()
        room_collection.document.return_value.get.return_value = room_snapshot
        db = Mock()
        db.collection.side_effect = {
            "waitlist": waitlist_collection,
            "rooms": room_collection,
        }.__getitem__

        entry = get_waitlist_entry(db, "waitlist-1")

        self.assertEqual(entry["id"], "waitlist-1")
        self.assertEqual(entry["status"], "WAITING")
        self.assertEqual(entry["room"]["name"], "Phòng G503")

    def test_promoted_entries_are_not_shown_twice_as_bookings_and_waitlist(self):
        created_at = datetime(2026, 11, 24, tzinfo=timezone.utc)
        snapshots = [
            Mock(status="WAITING", created_at=created_at),
            Mock(status="APPROVED", created_at=created_at),
            Mock(status="CANCELLED", created_at=created_at),
        ]
        query = Mock()
        query.stream.return_value = snapshots
        collection = Mock()
        collection.where.return_value = query
        db = Mock()
        db.collection.return_value = collection

        with patch(
            "firebase_api.repository._booking_data",
            side_effect=lambda _db, snapshot, _cache: {
                "status": snapshot.status,
                "created_at": snapshot.created_at,
            },
        ):
            entries = list_user_waitlist_entries(db, "user-1")

        self.assertEqual(
            [entry["status"] for entry in entries],
            ["WAITING", "CANCELLED"],
        )

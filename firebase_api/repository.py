from datetime import datetime, timezone
from typing import Any

from google.cloud.firestore_v1.base_query import FieldFilter


ROOM_TYPE_LABELS = {
    "CLASSROOM": "Phòng học",
    "LAB": "Phòng Lab",
}
BOOKING_STATUS_LABELS = {
    "PENDING": "Chờ duyệt",
    "APPROVED": "Đã duyệt",
    "CHECKED_IN": "Đã check-in",
    "REJECTED": "Từ chối",
    "CANCELLED": "Đã hủy",
    "WAITING": "Chờ phòng trống",
}


def _room_data(snapshot, *, is_active_required: bool = False) -> dict[str, Any] | None:
    if not snapshot.exists:
        return None

    data = snapshot.to_dict() or {}
    if is_active_required and data.get("is_active") is not True:
        return None
    room_type = data.get("room_type", "")
    return {
        **data,
        "id": snapshot.id,
        "pk": snapshot.id,
        "room_type_label": ROOM_TYPE_LABELS.get(room_type, room_type),
    }


def get_room(db, room_id: str, *, active_only: bool = False) -> dict[str, Any] | None:
    snapshot = db.collection("rooms").document(room_id).get()
    return _room_data(snapshot, is_active_required=active_only)


def list_active_rooms(db) -> list[dict[str, Any]]:
    query = db.collection("rooms").where(filter=FieldFilter("is_active", "==", True))
    rooms = [_room_data(snapshot, is_active_required=True) for snapshot in query.stream()]
    return sorted(
        (room for room in rooms if room is not None),
        key=lambda room: room.get("name", "").casefold(),
    )


def list_rooms(db) -> list[dict[str, Any]]:
    rooms = [_room_data(snapshot) for snapshot in db.collection("rooms").stream()]
    return sorted(
        (room for room in rooms if room is not None),
        key=lambda room: room.get("name", "").casefold(),
    )


def _booking_data(db, snapshot, room_cache: dict[str, Any]) -> dict[str, Any]:
    data = snapshot.to_dict() or {}
    room_id = data.get("room_id", "")
    if room_id not in room_cache:
        room_cache[room_id] = get_room(db, room_id) if room_id else None
    room = room_cache[room_id] or {
        "id": room_id,
        "pk": room_id,
        "name": "Phòng không còn tồn tại",
        "room_type": "",
        "room_type_label": "Không xác định",
        "capacity": 0,
        "equipment": [],
    }
    return {
        **data,
        "id": snapshot.id,
        "pk": snapshot.id,
        "room": room,
        "status_label": BOOKING_STATUS_LABELS.get(
            data.get("status", ""), data.get("status", "")
        ),
    }


def get_booking(db, booking_id: str) -> dict[str, Any] | None:
    snapshot = db.collection("bookings").document(booking_id).get()
    if not snapshot.exists:
        return None
    return _booking_data(db, snapshot, {})


def get_waitlist_entry(db, waitlist_id: str) -> dict[str, Any] | None:
    snapshot = db.collection("waitlist").document(waitlist_id).get()
    if not snapshot.exists:
        return None
    return _booking_data(db, snapshot, {})


def list_user_bookings(db, user_id: str) -> list[dict[str, Any]]:
    query = db.collection("bookings").where(
        filter=FieldFilter("user_id", "==", user_id)
    )
    room_cache: dict[str, Any] = {}
    bookings = [_booking_data(db, snapshot, room_cache) for snapshot in query.stream()]
    return sorted(
        bookings,
        key=lambda booking: booking.get(
            "start_time", datetime.min.replace(tzinfo=timezone.utc)
        ),
        reverse=True,
    )


def list_user_waitlist_entries(db, user_id: str) -> list[dict[str, Any]]:
    query = db.collection("waitlist").where(
        filter=FieldFilter("user_id", "==", user_id)
    )
    room_cache: dict[str, Any] = {}
    entries = [_booking_data(db, snapshot, room_cache) for snapshot in query.stream()]
    entries = [entry for entry in entries if entry.get("status") != "APPROVED"]
    return sorted(
        entries,
        key=lambda entry: entry.get(
            "created_at", datetime.min.replace(tzinfo=timezone.utc)
        ),
        reverse=True,
    )


def list_waitlist_entries(db, status: str = "WAITING") -> list[dict[str, Any]]:
    query = db.collection("waitlist").where(
        filter=FieldFilter("status", "==", status)
    )
    room_cache: dict[str, Any] = {}
    entries = [_booking_data(db, snapshot, room_cache) for snapshot in query.stream()]
    return sorted(
        entries,
        key=lambda entry: entry.get(
            "start_time", datetime.min.replace(tzinfo=timezone.utc)
        ),
    )


def list_bookings_in_period(
    db, *, start_time: datetime, end_time: datetime
) -> list[dict[str, Any]]:
    query = (
        db.collection("bookings")
        .where(filter=FieldFilter("start_time", ">=", start_time))
        .where(filter=FieldFilter("start_time", "<", end_time))
    )
    room_cache: dict[str, Any] = {}
    bookings = [_booking_data(db, snapshot, room_cache) for snapshot in query.stream()]
    return sorted(bookings, key=lambda booking: booking.get("start_time"))


def list_bookings_by_status(db, status: str | None = None) -> list[dict[str, Any]]:
    query = db.collection("bookings")
    if status is not None:
        query = query.where(filter=FieldFilter("status", "==", status))

    room_cache: dict[str, Any] = {}
    bookings = [_booking_data(db, snapshot, room_cache) for snapshot in query.stream()]
    return sorted(
        bookings,
        key=lambda booking: booking.get(
            "start_time", datetime.min.replace(tzinfo=timezone.utc)
        ),
    )


def list_calendar_events(
    db,
    *,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    room_id: str | None = None,
) -> list[dict[str, Any]]:
    query = db.collection("calendar_events")
    if room_id is not None:
        query = query.where(filter=FieldFilter("room_id", "==", room_id))
    if end_time is not None:
        query = query.where(filter=FieldFilter("start_time", "<", end_time))
    if start_time is not None:
        query = query.where(filter=FieldFilter("end_time", ">", start_time))

    events = []
    for snapshot in query.stream():
        event = snapshot.to_dict() or {}
        if start_time is not None and event.get("end_time", start_time) <= start_time:
            continue
        if end_time is not None and event.get("start_time", end_time) >= end_time:
            continue
        events.append({"id": snapshot.id, **event})
    return sorted(events, key=lambda event: event.get("start_time"))

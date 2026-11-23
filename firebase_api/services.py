import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from firebase_admin import auth, firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from firebase_api.repository import list_calendar_events


class BookingError(Exception):
    pass


class RoomNotFound(BookingError):
    pass


class BookingNotFound(BookingError):
    pass


class RoomUnavailable(BookingError):
    pass


class CapacityExceeded(BookingError):
    pass


class BookingConflict(BookingError):
    pass


class InvalidBookingState(BookingError):
    pass


class InvalidWaitlistState(BookingError):
    pass


class WaitlistNotNeeded(BookingError):
    pass


def assign_user_role(db, *, user_id: str, role: str) -> dict[str, str]:
    auth.get_user(user_id)
    db.collection("users").document(user_id).set({"role": role}, merge=True)
    return {"uid": user_id, "role": role}


def _approver_request_notifications(
    db,
    *,
    requester_id: str,
    request_id: str,
    notification_type: str,
    status: str,
    message: str,
) -> list[tuple[Any, dict[str, Any]]]:
    profiles = (
        db.collection("users")
        .where(filter=FieldFilter("role", "in", ["ADMIN", "APPROVER"]))
        .stream()
    )
    notifications = []
    for profile in profiles:
        if profile.id == requester_id:
            continue
        notification_ref = (
            db.collection("users")
            .document(profile.id)
            .collection("notifications")
            .document(f"{notification_type.lower()}_{request_id}")
        )
        notification_data = {
            "type": notification_type,
            "request_id": request_id,
            "status": status,
            "message": message,
            "created_at": firestore.SERVER_TIMESTAMP,
            "read": False,
        }
        notification_data[
            "booking_id" if notification_type == "BOOKING_REQUEST" else "waitlist_id"
        ] = request_id
        notifications.append((notification_ref, notification_data))
    return notifications


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Datetime values must include a timezone.")
    return value.astimezone(timezone.utc)


def _overlaps(
    existing_start: datetime,
    existing_end: datetime,
    requested_start: datetime,
    requested_end: datetime,
) -> bool:
    return existing_start < requested_end and existing_end > requested_start


def _find_overlap(
    snapshots: Iterable[Any],
    start_time: datetime,
    end_time: datetime,
    *,
    exclude_booking_id: str | None = None,
) -> Any | None:
    for snapshot in snapshots:
        if snapshot.id == exclude_booking_id:
            continue
        data = snapshot.to_dict() or {}
        existing_start = data.get("start_time")
        existing_end = data.get("end_time")
        if existing_start and existing_end and _overlaps(
            existing_start, existing_end, start_time, end_time
        ):
            return snapshot
    return None


def _approved_bookings_query(db, room_id: str, end_time: datetime):
    return (
        db.collection("bookings")
        .where(filter=FieldFilter("room_id", "==", room_id))
        .where(filter=FieldFilter("status", "in", ["APPROVED", "CHECKED_IN"]))
        .where(filter=FieldFilter("start_time", "<", end_time))
    )


def _check_room_rules(room_data: dict[str, Any], attendee_count: int) -> None:
    is_active = room_data.get("is_active")
    if not isinstance(is_active, bool) or not is_active:
        raise RoomUnavailable("This room is not active.")
    capacity = room_data.get("capacity")
    if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 1:
        raise RoomUnavailable("Room capacity is missing or invalid.")
    if attendee_count > capacity:
        raise CapacityExceeded(f"Room capacity is {capacity}.")


def _bump_room_lock(transaction, room_ref) -> None:
    transaction.update(
        room_ref,
        {"booking_lock_version": firestore.Increment(1)},
    )


def create_booking_with_lock(
    db,
    *,
    room_id: str,
    start_time: datetime,
    end_time: datetime,
    user_id: str,
    attendee_count: int,
    purpose: str,
) -> dict[str, Any]:
    start_time = _as_utc(start_time)
    end_time = _as_utc(end_time)
    if end_time <= start_time:
        raise ValueError("end_time must be later than start_time.")
    if attendee_count < 1:
        raise ValueError("attendee_count must be positive.")

    room_ref = db.collection("rooms").document(room_id)
    booking_ref = db.collection("bookings").document(str(uuid.uuid4()))
    booking_data = {
        "room_id": room_id,
        "user_id": user_id,
        "start_time": start_time,
        "end_time": end_time,
        "attendee_count": attendee_count,
        "purpose": purpose,
        "status": "PENDING",
        "qr_code_token": None,
        "created_at": firestore.SERVER_TIMESTAMP,
        "updated_at": firestore.SERVER_TIMESTAMP,
    }
    request_notifications = _approver_request_notifications(
        db,
        requester_id=user_id,
        request_id=booking_ref.id,
        notification_type="BOOKING_REQUEST",
        status="PENDING",
        message="Có yêu cầu đặt phòng mới đang chờ duyệt.",
    )

    @firestore.transactional
    def create_in_transaction(transaction):
        room_snapshot = room_ref.get(transaction=transaction)
        if not room_snapshot.exists:
            raise RoomNotFound("Room does not exist.")
        room_data = room_snapshot.to_dict() or {}
        _check_room_rules(room_data, attendee_count)

        conflicts = _approved_bookings_query(db, room_id, end_time).get(
            transaction=transaction
        )
        if _find_overlap(conflicts, start_time, end_time):
            raise BookingConflict("The room is already approved for this time.")

        _bump_room_lock(transaction, room_ref)
        transaction.create(booking_ref, booking_data)
        for notification_ref, notification_data in request_notifications:
            transaction.create(notification_ref, notification_data)
        return {
            "id": booking_ref.id,
            "room_id": room_id,
            "user_id": user_id,
            "start_time": start_time,
            "end_time": end_time,
            "status": "PENDING",
        }

    return create_in_transaction(db.transaction(max_attempts=5))


def cancel_approved_booking(
    db,
    *,
    booking_id: str,
    approver_id: str,
    reason: str,
) -> dict[str, str]:
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise ValueError("A cancellation reason of 1000 characters or fewer is required.")

    booking_ref = db.collection("bookings").document(booking_id)

    @firestore.transactional
    def cancel_in_transaction(transaction):
        booking_snapshot = booking_ref.get(transaction=transaction)
        if not booking_snapshot.exists:
            raise BookingNotFound("Booking does not exist.")
        booking_data = booking_snapshot.to_dict() or {}
        if booking_data.get("status") != "APPROVED":
            raise InvalidBookingState("Only APPROVED bookings can be cancelled.")

        user_id = booking_data["user_id"]
        room_ref = db.collection("rooms").document(booking_data["room_id"])
        room_snapshot = room_ref.get(transaction=transaction)
        notification_ref = (
            db.collection("users")
            .document(user_id)
            .collection("notifications")
            .document(f"booking_{booking_id}_cancelled")
        )

        if room_snapshot.exists:
            _bump_room_lock(transaction, room_ref)
        transaction.update(
            booking_ref,
            {
                "status": "CANCELLED",
                "decision_reason": reason.strip(),
                "decided_by": approver_id,
                "qr_code_token": None,
                "updated_at": firestore.SERVER_TIMESTAMP,
            },
        )
        transaction.delete(
            db.collection("calendar_events").document(booking_id)
        )
        transaction.create(
            notification_ref,
            {
                "type": "BOOKING_STATUS",
                "booking_id": booking_id,
                "status": "CANCELLED",
                "message": f"Đặt phòng đã bị quản trị viên hủy. Lý do: {reason.strip()}",
                "created_at": firestore.SERVER_TIMESTAMP,
                "read": False,
            },
        )
        return {"id": booking_id, "status": "CANCELLED"}

    return cancel_in_transaction(db.transaction(max_attempts=5))


def create_waitlist_entry(
    db,
    *,
    room_id: str,
    start_time: datetime,
    end_time: datetime,
    user_id: str,
    attendee_count: int,
    purpose: str,
) -> dict[str, Any]:
    start_time = _as_utc(start_time)
    end_time = _as_utc(end_time)
    if end_time <= start_time:
        raise ValueError("end_time must be later than start_time.")
    if attendee_count < 1:
        raise ValueError("attendee_count must be positive.")

    room_ref = db.collection("rooms").document(room_id)
    waitlist_ref = db.collection("waitlist").document(str(uuid.uuid4()))
    request_notifications = _approver_request_notifications(
        db,
        requester_id=user_id,
        request_id=waitlist_ref.id,
        notification_type="WAITLIST_REQUEST",
        status="WAITING",
        message="Có yêu cầu mới trong danh sách chờ.",
    )
    waitlist_data = {
        "room_id": room_id,
        "user_id": user_id,
        "start_time": start_time,
        "end_time": end_time,
        "attendee_count": attendee_count,
        "purpose": purpose,
        "status": "WAITING",
        "created_at": firestore.SERVER_TIMESTAMP,
    }

    @firestore.transactional
    def join_in_transaction(transaction):
        room_snapshot = room_ref.get(transaction=transaction)
        if not room_snapshot.exists:
            raise RoomNotFound("Room does not exist.")
        _check_room_rules(room_snapshot.to_dict() or {}, attendee_count)
        conflicts = _approved_bookings_query(db, room_id, end_time).get(
            transaction=transaction
        )
        if not _find_overlap(conflicts, start_time, end_time):
            raise WaitlistNotNeeded("The room is available for this time.")

        _bump_room_lock(transaction, room_ref)
        transaction.create(waitlist_ref, waitlist_data)
        for notification_ref, notification_data in request_notifications:
            transaction.create(notification_ref, notification_data)
        return {
            "id": waitlist_ref.id,
            "room_id": room_id,
            "user_id": user_id,
            "start_time": start_time,
            "end_time": end_time,
            "status": "WAITING",
        }

    return join_in_transaction(db.transaction(max_attempts=5))


def decide_waitlist_entry(
    db,
    *,
    waitlist_id: str,
    approver_id: str,
    decision: str,
    reason: str = "",
) -> dict[str, Any]:
    if decision not in {"APPROVED", "CANCELLED"}:
        raise ValueError("decision must be APPROVED or CANCELLED.")
    if decision == "CANCELLED" and not reason.strip():
        raise ValueError("A cancellation reason is required.")
    if len(reason) > 1000:
        raise ValueError("The decision reason must be 1000 characters or fewer.")

    waitlist_ref = db.collection("waitlist").document(waitlist_id)
    booking_ref = db.collection("bookings").document(str(uuid.uuid4()))
    qr_token = str(uuid.uuid4()) if decision == "APPROVED" else None

    @firestore.transactional
    def decide_in_transaction(transaction):
        waitlist_snapshot = waitlist_ref.get(transaction=transaction)
        if not waitlist_snapshot.exists:
            raise BookingNotFound("Waitlist request does not exist.")
        waitlist_data = waitlist_snapshot.to_dict() or {}
        if waitlist_data.get("status") != "WAITING":
            raise InvalidWaitlistState("This request is no longer waiting.")

        user_id = waitlist_data.get("user_id")
        if not user_id:
            raise BookingError("Waitlist request has no associated user.")
        notification_ref = (
            db.collection("users")
            .document(user_id)
            .collection("notifications")
            .document(f"waitlist_{waitlist_id}_{decision.lower()}")
        )

        if decision == "CANCELLED":
            transaction.update(
                waitlist_ref,
                {
                    "status": "CANCELLED",
                    "decision_reason": reason.strip(),
                    "decided_by": approver_id,
                    "updated_at": firestore.SERVER_TIMESTAMP,
                },
            )
            transaction.create(
                notification_ref,
                {
                    "type": "WAITLIST_STATUS",
                    "waitlist_id": waitlist_id,
                    "status": "CANCELLED",
                    "message": f"Yêu cầu trong danh sách chờ đã bị hủy. Lý do: {reason.strip()}",
                    "created_at": firestore.SERVER_TIMESTAMP,
                    "read": False,
                },
            )
            return {"id": waitlist_id, "status": "CANCELLED"}

        room_id = waitlist_data.get("room_id")
        if not isinstance(room_id, str) or not room_id:
            raise RoomNotFound("Waitlist request has no associated room.")
        room_ref = db.collection("rooms").document(room_id)
        room_snapshot = room_ref.get(transaction=transaction)
        if not room_snapshot.exists:
            raise RoomNotFound("Room does not exist.")
        room_data = room_snapshot.to_dict() or {}
        attendee_count = waitlist_data.get("attendee_count")
        if (
            isinstance(attendee_count, bool)
            or not isinstance(attendee_count, int)
            or attendee_count < 1
        ):
            raise BookingError("Waitlist request has an invalid attendee count.")
        _check_room_rules(room_data, attendee_count)

        start_time = waitlist_data.get("start_time")
        end_time = waitlist_data.get("end_time")
        if (
            not isinstance(start_time, datetime)
            or not isinstance(end_time, datetime)
            or end_time <= start_time
        ):
            raise BookingError("Waitlist request has an invalid time range.")
        conflicts = _approved_bookings_query(db, room_id, end_time).get(
            transaction=transaction
        )
        if _find_overlap(conflicts, start_time, end_time):
            raise BookingConflict(
                "Khung giờ vẫn còn trùng với lịch đã duyệt; yêu cầu được giữ trong hàng chờ."
            )

        _bump_room_lock(transaction, room_ref)
        transaction.create(
            booking_ref,
            {
                "room_id": room_id,
                "user_id": user_id,
                "start_time": start_time,
                "end_time": end_time,
                "attendee_count": attendee_count,
                "purpose": waitlist_data.get("purpose", ""),
                "status": "APPROVED",
                "qr_code_token": qr_token,
                "created_at": waitlist_data.get("created_at", firestore.SERVER_TIMESTAMP),
                "updated_at": firestore.SERVER_TIMESTAMP,
                "decided_by": approver_id,
                "waitlist_id": waitlist_id,
                "decision_reason": reason.strip(),
            },
        )
        transaction.update(
            waitlist_ref,
            {
                "status": "APPROVED",
                "approved_booking_id": booking_ref.id,
                "decision_reason": reason.strip(),
                "decided_by": approver_id,
                "updated_at": firestore.SERVER_TIMESTAMP,
            },
        )
        calendar_ref = db.collection("calendar_events").document(booking_ref.id)
        transaction.create(
            calendar_ref,
            {
                "booking_id": booking_ref.id,
                "room_id": room_id,
                "room_name": room_data.get("name", room_id),
                "start_time": start_time,
                "end_time": end_time,
                "status": "APPROVED",
                "attendee_count": attendee_count,
            },
        )
        transaction.create(
            notification_ref,
            {
                "type": "WAITLIST_STATUS",
                "waitlist_id": waitlist_id,
                "booking_id": booking_ref.id,
                "status": "APPROVED",
                "message": (
                    "Yêu cầu trong danh sách chờ đã được duyệt. "
                    "Mã QR check-in đã sẵn sàng."
                    + (f" Lý do: {reason.strip()}" if reason.strip() else "")
                ),
                "created_at": firestore.SERVER_TIMESTAMP,
                "read": False,
            },
        )
        return {
            "id": booking_ref.id,
            "waitlist_id": waitlist_id,
            "status": "APPROVED",
            "qr_code_token": qr_token,
        }

    return decide_in_transaction(db.transaction(max_attempts=5))


def decide_booking(
    db,
    *,
    booking_id: str,
    approver_id: str,
    decision: str,
    reason: str = "",
) -> dict[str, Any]:
    if decision not in {"APPROVED", "REJECTED"}:
        raise ValueError("decision must be APPROVED or REJECTED.")

    booking_ref = db.collection("bookings").document(booking_id)
    qr_token = str(uuid.uuid4()) if decision == "APPROVED" else None
    @firestore.transactional
    def decide_in_transaction(transaction):
        booking_snapshot = booking_ref.get(transaction=transaction)
        if not booking_snapshot.exists:
            raise BookingNotFound("Booking does not exist.")
        booking_data = booking_snapshot.to_dict() or {}
        if booking_data.get("status") != "PENDING":
            raise InvalidBookingState("Only PENDING bookings can be decided.")

        room_id = booking_data["room_id"]
        room_ref = db.collection("rooms").document(room_id)
        room_snapshot = room_ref.get(transaction=transaction)
        if not room_snapshot.exists:
            raise RoomNotFound("Room does not exist.")
        room_data = room_snapshot.to_dict() or {}

        if decision == "APPROVED":
            _check_room_rules(room_data, int(booking_data["attendee_count"]))
            conflicts = _approved_bookings_query(
                db, room_id, booking_data["end_time"]
            ).get(transaction=transaction)
            if _find_overlap(
                conflicts,
                booking_data["start_time"],
                booking_data["end_time"],
                exclude_booking_id=booking_id,
            ):
                raise BookingConflict("Another booking is already approved.")

        user_id = booking_data["user_id"]
        notification_ref = (
            db.collection("users")
            .document(user_id)
            .collection("notifications")
            .document(f"booking_{booking_id}_{decision.lower()}")
        )

        _bump_room_lock(transaction, room_ref)
        transaction.update(
            booking_ref,
            {
                "status": decision,
                "decision_reason": reason,
                "decided_by": approver_id,
                "qr_code_token": qr_token,
                "updated_at": firestore.SERVER_TIMESTAMP,
            },
        )
        transaction.create(
            notification_ref,
            {
                "type": "BOOKING_STATUS",
                "booking_id": booking_id,
                "status": decision,
                "message": f"Your booking was {decision.lower()}.",
                "created_at": firestore.SERVER_TIMESTAMP,
                "read": False,
            },
        )

        if decision == "APPROVED":
            calendar_ref = db.collection("calendar_events").document(booking_id)
            transaction.create(
                calendar_ref,
                {
                    "booking_id": booking_id,
                    "room_id": room_id,
                    "room_name": room_data.get("name", room_id),
                    "start_time": booking_data["start_time"],
                    "end_time": booking_data["end_time"],
                    "status": "APPROVED",
                    "attendee_count": booking_data["attendee_count"],
                },
            )

        return {
            "id": booking_id,
            "status": decision,
            "qr_code_token": qr_token,
        }

    return decide_in_transaction(db.transaction(max_attempts=5))


class CheckInWindowClosed(BookingError):
    pass


def check_in_booking(db, *, token: str, checked_in_at: datetime | None = None):
    if not isinstance(token, str) or not token:
        raise ValueError("A QR check-in token is required.")

    booking_matches = list(
        db.collection("bookings")
        .where(filter=FieldFilter("qr_code_token", "==", token))
        .stream()
    )
    if not booking_matches:
        raise BookingNotFound("QR token was not found.")
    if len(booking_matches) > 1:
        raise BookingError("QR token is assigned to multiple bookings.")

    booking_id = booking_matches[0].id
    booking_ref = db.collection("bookings").document(booking_id)
    check_in_time = _as_utc(checked_in_at or datetime.now(timezone.utc))

    @firestore.transactional
    def check_in_in_transaction(transaction):
        booking_snapshot = booking_ref.get(transaction=transaction)
        if not booking_snapshot.exists:
            raise BookingNotFound("Booking does not exist.")
        booking_data = booking_snapshot.to_dict() or {}
        if booking_data.get("qr_code_token") != token:
            raise BookingNotFound("QR token was not found.")
        if booking_data.get("status") != "APPROVED":
            raise InvalidBookingState(
                "Only approved bookings that have not checked in can be checked in."
            )

        start_time = booking_data.get("start_time")
        if not isinstance(start_time, datetime):
            raise BookingError("Booking has an invalid start time.")
        start_time = _as_utc(start_time)
        window_start = start_time - timedelta(minutes=15)
        window_end = start_time + timedelta(minutes=15)
        if not window_start <= check_in_time <= window_end:
            raise CheckInWindowClosed(
                "Check-in is allowed from 15 minutes before to 15 minutes after the booking start."
            )

        transaction.update(
            booking_ref,
            {
                "status": "CHECKED_IN",
                "checked_in_at": check_in_time,
                "updated_at": firestore.SERVER_TIMESTAMP,
            },
        )
        return {
            "booking_id": booking_id,
            "status": "CHECKED_IN",
            "checked_in_at": check_in_time.isoformat(),
        }

    return check_in_in_transaction(db.transaction(max_attempts=5))


def get_calendar_events(
    db, *, room_id: str, start_time: datetime, end_time: datetime
) -> list[dict[str, Any]]:
    start_time = _as_utc(start_time)
    end_time = _as_utc(end_time)
    if end_time <= start_time:
        raise ValueError("end_time must be later than start_time.")
    return list_calendar_events(
        db,
        room_id=room_id,
        start_time=start_time,
        end_time=end_time,
    )

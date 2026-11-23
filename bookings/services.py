from firebase_api.services import (
    BookingConflict as BookingConflictError,
    BookingError,
    BookingNotFound as BookingNotFoundError,
    CheckInWindowClosed as CheckInWindowClosedError,
    CapacityExceeded as RoomCapacityError,
    InvalidBookingState as BookingStateError,
    RoomNotFound as RoomNotFoundError,
    RoomUnavailable as RoomUnavailableError,
    WaitlistNotNeeded as WaitlistNotNeededError,
    create_booking_with_lock as create_firestore_booking,
    create_waitlist_entry as create_firestore_waitlist_entry,
    cancel_approved_booking as cancel_firestore_booking,
    check_in_booking as check_in_firestore_booking,
    decide_booking as decide_firestore_booking,
    decide_waitlist_entry as decide_firestore_waitlist_entry,
)
from users.firebase_auth import get_firestore_client


def create_booking_with_lock(
    *,
    user,
    room_id: str,
    start_time,
    end_time,
    purpose: str,
    attendee_count: int,
):
    user_id = getattr(user, "firebase_uid", None)
    if not user_id:
        raise ValueError("A signed-in user is required to create a booking.")
    db = get_firestore_client()
    booking = create_firestore_booking(
        db,
        room_id=room_id,
        start_time=start_time,
        end_time=end_time,
        user_id=user_id,
        purpose=purpose,
        attendee_count=attendee_count,
    )
    return booking


def decide_booking_with_lock(
    *,
    booking_id: str,
    is_approved: bool,
    approver_id: str,
    reason: str = "",
):
    return decide_firestore_booking(
        get_firestore_client(),
        booking_id=booking_id,
        approver_id=approver_id,
        decision="APPROVED" if is_approved else "REJECTED",
        reason=reason,
    )


def cancel_approved_booking_with_lock(
    *,
    booking_id: str,
    approver_id: str,
    reason: str,
):
    return cancel_firestore_booking(
        get_firestore_client(),
        booking_id=booking_id,
        approver_id=approver_id,
        reason=reason,
    )


def check_in_booking_with_lock(*, token: str):
    return check_in_firestore_booking(get_firestore_client(), token=token)


def create_waitlist_entry(
    *,
    user,
    room_id: str,
    start_time,
    end_time,
    purpose: str,
    attendee_count: int,
):
    user_id = getattr(user, "firebase_uid", None)
    if not user_id:
        raise ValueError("A signed-in user is required to join the waitlist.")
    return create_firestore_waitlist_entry(
        get_firestore_client(),
        room_id=room_id,
        start_time=start_time,
        end_time=end_time,
        user_id=user_id,
        purpose=purpose,
        attendee_count=attendee_count,
    )


def decide_waitlist_with_lock(
    *,
    waitlist_id: str,
    approver_id: str,
    decision: str,
    reason: str = "",
):
    return decide_firestore_waitlist_entry(
        get_firestore_client(),
        waitlist_id=waitlist_id,
        approver_id=approver_id,
        decision=decision,
        reason=reason,
    )

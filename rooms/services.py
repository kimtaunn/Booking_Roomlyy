from datetime import datetime, timezone
from typing import Any

from firebase_admin import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from rooms.models import Room


class RoomManagementError(ValueError):
    pass


class DuplicateRoomNameError(RoomManagementError):
    pass


class RoomNotFoundError(RoomManagementError):
    pass


class RoomCapacityConflictError(RoomManagementError):
    pass


class RoomInUseError(RoomManagementError):
    pass


def _validate_room_data(data: dict[str, Any]) -> dict[str, Any]:
    name = data.get("name")
    capacity = data.get("capacity")
    room_type = data.get("room_type")
    equipment = data.get("equipment")
    is_active = data.get("is_active", True)

    if not isinstance(name, str) or not name.strip():
        raise ValueError("Tên phòng không được để trống.")
    if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 1:
        raise ValueError("Sức chứa phải là số nguyên dương.")
    if room_type not in Room.RoomType.values:
        raise ValueError("Loại phòng không hợp lệ.")
    if not isinstance(equipment, list) or not all(
        isinstance(item, str) and item.strip() for item in equipment
    ):
        raise ValueError("Danh sách thiết bị không hợp lệ.")
    if not isinstance(is_active, bool):
        raise ValueError("Trạng thái phòng không hợp lệ.")

    return {
        "name": name.strip(),
        "capacity": capacity,
        "room_type": room_type,
        "equipment": list(dict.fromkeys(item.strip() for item in equipment)),
        "is_active": is_active,
    }


def _ensure_unique_name(db, name: str, *, exclude_room_id: str | None = None) -> None:
    normalized_name = name.casefold()
    for snapshot in db.collection("rooms").stream():
        if snapshot.id == exclude_room_id:
            continue
        existing_name = (snapshot.to_dict() or {}).get("name")
        if (
            isinstance(existing_name, str)
            and existing_name.strip().casefold() == normalized_name
        ):
            raise DuplicateRoomNameError("Tên phòng này đã được sử dụng.")


def _ensure_capacity_fits_scheduled_bookings(db, room_id: str, capacity: int) -> None:
    now = datetime.now(timezone.utc)
    for status in ("PENDING", "APPROVED", "CHECKED_IN"):
        query = (
            db.collection("bookings")
            .where(filter=FieldFilter("room_id", "==", room_id))
            .where(filter=FieldFilter("status", "==", status))
        )
        for snapshot in query.stream():
            booking = snapshot.to_dict() or {}
            end_time = booking.get("end_time")
            attendee_count = booking.get("attendee_count")
            if (
                not isinstance(end_time, datetime)
                or isinstance(attendee_count, bool)
                or not isinstance(attendee_count, int)
            ):
                continue
            if end_time.tzinfo is None:
                end_time = end_time.replace(tzinfo=timezone.utc)
            if end_time > now and attendee_count > capacity:
                raise RoomCapacityConflictError(
                    "Sức chứa mới nhỏ hơn số người trong lịch đặt sắp tới."
                )


def create_room(db, *, data: dict[str, Any], actor_id: str) -> dict[str, Any]:
    room_data = _validate_room_data(data)
    _ensure_unique_name(db, room_data["name"])
    room_ref = db.collection("rooms").document()
    room_ref.create(
        {
            **room_data,
            "created_at": firestore.SERVER_TIMESTAMP,
            "created_by": actor_id,
            "updated_at": firestore.SERVER_TIMESTAMP,
            "updated_by": actor_id,
        }
    )
    return {"id": room_ref.id, **room_data}


def update_room(
    db,
    *,
    room_id: str,
    data: dict[str, Any],
    actor_id: str,
) -> dict[str, Any]:
    room_data = _validate_room_data(data)
    room_ref = db.collection("rooms").document(room_id)
    room_snapshot = room_ref.get()
    if not room_snapshot.exists:
        raise RoomNotFoundError("Không tìm thấy phòng cần cập nhật.")
    current_room = room_snapshot.to_dict() or {}
    current_capacity = current_room.get("capacity")
    if (
        isinstance(current_capacity, int)
        and not isinstance(current_capacity, bool)
        and room_data["capacity"] < current_capacity
    ):
        _ensure_capacity_fits_scheduled_bookings(
            db,
            room_id,
            room_data["capacity"],
        )
    _ensure_unique_name(db, room_data["name"], exclude_room_id=room_id)
    room_ref.update(
        {
            **room_data,
            "updated_at": firestore.SERVER_TIMESTAMP,
            "updated_by": actor_id,
        }
    )
    return {"id": room_id, **room_data}


def set_room_active(
    db, *, room_id: str, is_active: bool, actor_id: str
) -> None:
    if not isinstance(is_active, bool):
        raise ValueError("Trạng thái phòng không hợp lệ.")
    room_ref = db.collection("rooms").document(room_id)
    if not room_ref.get().exists:
        raise RoomNotFoundError("Không tìm thấy phòng cần cập nhật.")
    room_ref.update(
        {
            "is_active": is_active,
            "updated_at": firestore.SERVER_TIMESTAMP,
            "updated_by": actor_id,
        }
    )
def delete_room(db, *, room_id: str) -> dict[str, Any]:
    room_ref = db.collection("rooms").document(room_id)
    room_snapshot = room_ref.get()
    if not room_snapshot.exists:
        raise RoomNotFoundError("Không tìm thấy phòng cần xóa.")

    now = datetime.now(timezone.utc)
    for status in ("PENDING", "APPROVED", "CHECKED_IN"):
        query = (
            db.collection("bookings")
            .where(filter=FieldFilter("room_id", "==", room_id))
            .where(filter=FieldFilter("status", "==", status))
        )
        for booking_snapshot in query.stream():
            booking = booking_snapshot.to_dict() or {}
            end_time = booking.get("end_time")
            if isinstance(end_time, datetime):
                if end_time.tzinfo is None:
                    end_time = end_time.replace(tzinfo=timezone.utc)
                if end_time > now:
                    raise RoomInUseError(
                        "Không thể xóa phòng đang có lịch đặt chưa qua."
                    )

    room = room_snapshot.to_dict() or {}
    room_ref.delete()
    return {"id": room_id, **room}

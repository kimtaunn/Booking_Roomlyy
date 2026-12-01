from django.contrib import messages
from django.contrib.auth import get_user_model
from django.http import Http404, HttpResponse, HttpResponseNotAllowed
from django.shortcuts import redirect, render
from django.urls import reverse
from firebase_admin.exceptions import FirebaseError
from google.api_core.exceptions import GoogleAPICallError

from firebase_api.repository import (
    get_room,
    list_active_rooms,
    list_bookings_by_status,
    list_rooms,
    list_waitlist_entries,
)
from rooms.forms import RoomForm
from rooms.services import (
    DuplicateRoomNameError,
    RoomInUseError,
    RoomNotFoundError,
    create_room,
    delete_room,
    set_room_active,
    update_room,
)
from users.firebase_auth import FirebaseConfigurationError, get_firestore_client
from users.permissions import admin_required, booking_approver_required


def room_list(request):
    try:
        rooms = list_active_rooms(get_firestore_client())
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return HttpResponse(
            "Không thể tải danh sách phòng lúc này. Vui lòng thử lại sau.",
            status=503,
        )
    return render(request, "rooms/room_list.html", {"rooms": rooms})


def _admin_firestore_unavailable():
    return HttpResponse(
        "Không thể tải dữ liệu quản trị lúc này. Vui lòng thử lại sau.",
        status=503,
    )


def _management_booking_status(request):
    booking_status = request.GET.get("booking_status", "ALL").strip()
    if booking_status not in {
        "PENDING",
        "WAITING",
        "APPROVED",
        "CHECKED_IN",
        "CANCELLED",
        "ALL",
    }:
        return "ALL"
    return booking_status


def _bookings_for_management_section(db, all_bookings, section, booking_status):
    if section != "bookings":
        return all_bookings

    waitlist_entries = (
        list_waitlist_entries(db)
        if booking_status in {"WAITING", "ALL"}
        else []
    )
    if booking_status == "ALL":
        bookings = [
            booking
            for booking in all_bookings
            if booking.get("status")
            in {"PENDING", "APPROVED", "CHECKED_IN", "CANCELLED"}
        ]
        bookings.extend(waitlist_entries)
        return bookings
    if booking_status == "WAITING":
        return waitlist_entries
    return [
        booking
        for booking in all_bookings
        if booking.get("status") == booking_status
    ]


def _filter_rooms_by_search(rooms, search):
    if not search:
        return rooms

    search_key = search.casefold()
    filtered_rooms = []
    for room in rooms:
        name = room.get("name")
        equipment = room.get("equipment", [])
        if not isinstance(name, str):
            name = ""
        if not isinstance(equipment, list):
            equipment = []
        if search_key in name.casefold() or any(
            isinstance(item, str) and search_key in item.casefold()
            for item in equipment
        ):
            filtered_rooms.append(room)
    return filtered_rooms


def _add_room_booking_counts(rooms, bookings):
    booking_counts = {}
    for booking in bookings:
        room_id = booking.get("room_id")
        if room_id:
            booking_counts[room_id] = booking_counts.get(room_id, 0) + 1
    for room in rooms:
        room["booking_count"] = booking_counts.get(room["id"], 0)


def _add_booking_requester_details(db, bookings):
    users_by_uid = {
        user.firebase_uid: user
        for user in get_user_model().objects.exclude(firebase_uid__isnull=True)
    }
    for booking in bookings:
        user_id = booking.get("user_id")
        local_user = users_by_uid.get(user_id)
        profile = None
        if user_id:
            try:
                profile_snapshot = db.collection("users").document(user_id).get()
                if profile_snapshot.exists:
                    profile = profile_snapshot.to_dict() or {}
            except Exception:
                profile = None
        booking["booked_by_name"] = (
            profile.get("full_name")
            if profile and profile.get("full_name")
            else local_user.get_full_name()
            if local_user and local_user.get_full_name()
            else local_user.email
            if local_user and local_user.email
            else local_user.username
            if local_user
            else "Người dùng chưa xác định"
        )
        booking["booked_by_email"] = (
            profile.get("email")
            if profile and profile.get("email")
            else local_user.email
            if local_user
            else ""
        )
        booking["booked_by_phone"] = profile.get("phone", "") if profile else ""
        booking["booked_by_department"] = (
            profile.get("department", "") if profile else ""
        )


@booking_approver_required
def admin_dashboard(request):
    try:
        db = get_firestore_client()
        rooms = list_rooms(db)
        pending_bookings = list_bookings_by_status(db, "PENDING")
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return _admin_firestore_unavailable()

    return render(
        request,
        "management/dashboard.html",
        {
            "room_count": len(rooms),
            "active_room_count": sum(room.get("is_active") is True for room in rooms),
            "pending_bookings": pending_bookings[:5],
            "pending_count": len(pending_bookings),
        },
    )


@booking_approver_required
def manage_rooms(request):
    form = RoomForm(request.POST or None)
    section = request.GET.get("section", "rooms").strip()
    if section not in {"rooms", "add", "bookings"}:
        section = "rooms"
    if request.method == "POST":
        section = request.POST.get("section", "add").strip()
        if section not in {"rooms", "add", "bookings"}:
            section = "add"

    if request.user.role == "ADMIN" and request.method == "POST" and form.is_valid():
        try:
            create_room(
                get_firestore_client(),
                data=form.cleaned_data,
                actor_id=request.user.firebase_uid,
            )
        except DuplicateRoomNameError as exc:
            form.add_error("name", str(exc))
        except ValueError as exc:
            form.add_error(None, str(exc))
        except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
            return _admin_firestore_unavailable()
        else:
            messages.success(request, "Đã tạo phòng mới.")
            return redirect(f"{reverse('admin_rooms')}?section=rooms")

    try:
        db = get_firestore_client()
        rooms = list_rooms(db)
        booking_status = _management_booking_status(request)
        all_bookings = list_bookings_by_status(db)
        bookings = _bookings_for_management_section(
            db, all_bookings, section, booking_status
        )
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return _admin_firestore_unavailable()

    search = request.GET.get("q", "").strip()[:100]
    rooms = _filter_rooms_by_search(rooms, search)
    _add_room_booking_counts(rooms, all_bookings)
    _add_booking_requester_details(db, bookings)

    return render(
        request,
        "management/rooms.html",
        {
            "form": form,
            "rooms": rooms,
            "search": search,
            "room_bookings": _group_bookings_by_room(rooms, bookings),
            "section": section,
            "booking_status": booking_status,
            "booking_status_options": (
                ("ALL", "Tất cả"),
                ("PENDING", "Chờ duyệt"),
                ("WAITING", "Danh sách chờ"),
                ("APPROVED", "Đã duyệt"),
                ("CHECKED_IN", "Đã check-in"),
                ("CANCELLED", "Đã hủy"),
            ),
        },
    )


def _group_bookings_by_room(rooms, bookings):
    bookings_by_room = {}
    for booking in bookings:
        bookings_by_room.setdefault(booking.get("room_id"), []).append(booking)

    return [
        {
            "room": room,
            "bookings": bookings_by_room.get(room["id"], []),
        }
        for room in rooms
        if bookings_by_room.get(room["id"])
    ]


@admin_required
def edit_room(request, room_id):
    try:
        db = get_firestore_client()
        room = get_room(db, room_id)
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return _admin_firestore_unavailable()
    if room is None:
        raise Http404("Không tìm thấy phòng.")

    form = RoomForm(request.POST or None, initial=room)
    if request.method == "POST" and form.is_valid():
        try:
            update_room(
                db,
                room_id=room_id,
                data=form.cleaned_data,
                actor_id=request.user.firebase_uid,
            )
        except DuplicateRoomNameError as exc:
            form.add_error("name", str(exc))
        except RoomNotFoundError as exc:
            raise Http404(str(exc)) from exc
        except ValueError as exc:
            form.add_error(None, str(exc))
        except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
            return _admin_firestore_unavailable()
        else:
            messages.success(request, "Đã cập nhật thông tin phòng.")
            next_section = request.POST.get("next")
            if next_section == "bookings":
                return redirect(f"{reverse('admin_rooms')}?section=bookings#room-bookings")
            return redirect(f"{reverse('admin_rooms')}?section=rooms")

    return render(
        request,
        "management/room_form.html",
        {"form": form, "room": room},
    )


@admin_required
def delete_room_view(request, room_id):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    try:
        delete_room(get_firestore_client(), room_id=room_id)
    except RoomInUseError as exc:
        messages.error(request, str(exc))
    except RoomNotFoundError as exc:
        raise Http404(str(exc)) from exc
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return _admin_firestore_unavailable()
    else:
        messages.success(request, "Đã xóa phòng.")
    next_section = request.POST.get("next")
    if next_section == "bookings":
        return redirect(f"{reverse('admin_rooms')}?section=bookings#room-bookings")
    return redirect(f"{reverse('admin_rooms')}?section=rooms")


@admin_required
def set_room_status(request, room_id):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    active_value = request.POST.get("is_active")
    if active_value not in {"true", "false"}:
        return HttpResponse("Trạng thái phòng không hợp lệ.", status=400)

    try:
        set_room_active(
            get_firestore_client(),
            room_id=room_id,
            is_active=active_value == "true",
            actor_id=request.user.firebase_uid,
        )
    except RoomNotFoundError as exc:
        raise Http404(str(exc)) from exc
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return _admin_firestore_unavailable()

    messages.success(
        request,
        "Đã mở lại phòng." if active_value == "true" else "Đã ngừng hoạt động phòng.",
    )
    next_section = request.POST.get("next")
    if next_section == "bookings":
        return redirect(f"{reverse('admin_rooms')}?section=bookings#room-bookings")
    return redirect(f"{reverse('admin_rooms')}?section=rooms")

import io
import json
from json import JSONDecodeError
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse, HttpResponseNotAllowed, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from firebase_admin.exceptions import FirebaseError
from google.api_core.exceptions import GoogleAPICallError
import qrcode
from qrcode.image.svg import SvgPathImage

from bookings.forms import BookingRequestForm
from bookings.services import (
    BookingConflictError,
    BookingError,
    BookingNotFoundError,
    BookingStateError,
    CheckInWindowClosedError,
    RoomCapacityError,
    RoomNotFoundError,
    RoomUnavailableError,
    WaitlistNotNeededError,
    check_in_booking_with_lock,
    cancel_approved_booking_with_lock,
    create_booking_with_lock,
    create_waitlist_entry,
    decide_booking_with_lock,
    decide_waitlist_with_lock,
)
from config.api import api_error
from firebase_api.repository import (
    BOOKING_STATUS_LABELS,
    get_booking,
    get_room,
    list_active_rooms,
    list_bookings_by_status,
    list_calendar_events,
    list_user_bookings,
    list_user_waitlist_entries,
)
from users.firebase_auth import (
    FirebaseConfigurationError,
    FirebaseRoleLookupError,
    get_firestore_client,
)
from users.permissions import (
    admin_required,
    booking_approver_required,
    can_approve_bookings,
)


def _request_json(request):
    if request.content_type != "application/json":
        raise ValueError("Content-Type must be application/json.")
    try:
        payload = json.loads(request.body)
    except (JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError("Request body must contain valid JSON.") from exc
    if not isinstance(payload, dict):
        raise ValueError("JSON request body must be an object.")
    return payload


def _parse_aware_datetime(value, field_name):
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be an ISO 8601 datetime string.")
    parsed = parse_datetime(value)
    if parsed is None:
        raise ValueError(f"{field_name} is not a valid datetime.")
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def _booking_error_response(exc):
    if isinstance(exc, BookingConflictError):
        return api_error(str(exc), 409, "booking_conflict")
    if isinstance(exc, BookingStateError):
        return api_error(str(exc), 409, "invalid_booking_state")
    if isinstance(exc, CheckInWindowClosedError):
        return api_error(str(exc), 409, "check_in_window_closed")
    if isinstance(exc, (RoomNotFoundError, BookingNotFoundError)):
        return api_error(str(exc), 404, "booking_or_room_not_found")
    if isinstance(exc, RoomCapacityError):
        return api_error(str(exc), 400, "room_capacity_exceeded")
    if isinstance(exc, RoomUnavailableError):
        return api_error(str(exc), 409, "room_unavailable")
    if isinstance(exc, WaitlistNotNeededError):
        return api_error(str(exc), 409, "waitlist_not_needed")
    return api_error(str(exc), 400)


def _firebase_unavailable_response():
    return HttpResponse(
        "Dịch vụ hiện không khả dụng. Vui lòng thử lại sau.",
        status=503,
    )


def _firebase_uid(request):
    return getattr(request.user, "firebase_uid", None)


@login_required
def create_booking(request, room_id):
    if not _firebase_uid(request):
        return HttpResponse(
            "Tài khoản chưa được thiết lập đầy đủ. Vui lòng đăng nhập lại.",
            status=403,
        )

    try:
        db = get_firestore_client()
        room = get_room(db, room_id, active_only=True)
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return _firebase_unavailable_response()
    if room is None:
        raise Http404("Room does not exist or is inactive.")

    form = BookingRequestForm(request.POST or None)
    waitlist_available = False
    if request.method == "POST" and form.is_valid():
        try:
            create_booking_with_lock(
                user=request.user,
                room_id=room_id,
                **form.cleaned_data,
            )
        except BookingConflictError as exc:
            form.add_error(None, str(exc))
            waitlist_available = True
        except BookingError as exc:
            form.add_error(None, str(exc))
        except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
            return _firebase_unavailable_response()
        except ValueError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Yêu cầu đặt phòng đã được gửi để duyệt.")
            return redirect("my_bookings")

    return render(
        request,
        "bookings/create_booking.html",
        {"form": form, "room": room, "waitlist_available": waitlist_available},
    )


@login_required
def join_waitlist(request, room_id):
    if not _firebase_uid(request):
        return HttpResponse(
            "Tài khoản chưa được thiết lập đầy đủ. Vui lòng đăng nhập lại.",
            status=403,
        )

    try:
        db = get_firestore_client()
        room = get_room(db, room_id, active_only=True)
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return _firebase_unavailable_response()
    if room is None:
        raise Http404("Room does not exist or is inactive.")

    form = BookingRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            create_waitlist_entry(
                user=request.user,
                room_id=room_id,
                **form.cleaned_data,
            )
        except BookingError as exc:
            form.add_error(None, str(exc))
        except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
            return _firebase_unavailable_response()
        except ValueError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Bạn đã được thêm vào danh sách chờ.")
            return redirect("my_bookings")

    return render(
        request,
        "bookings/create_booking.html",
        {"form": form, "room": room, "joining_waitlist": True},
    )


@login_required
def my_bookings(request):
    user_id = _firebase_uid(request)
    if not user_id:
        return HttpResponse(
            "Tài khoản chưa được thiết lập đầy đủ. Vui lòng đăng nhập lại.",
            status=403,
        )
    try:
        db = get_firestore_client()
        bookings = list_user_bookings(db, user_id)
        waitlist_entries = list_user_waitlist_entries(db, user_id)
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return _firebase_unavailable_response()
    return render(
        request,
        "bookings/my_bookings.html",
        {"bookings": bookings, "waitlist_entries": waitlist_entries},
    )


@login_required
@require_GET
def booking_qr(request, booking_id):
    user_id = _firebase_uid(request)
    if not user_id:
        return HttpResponse(
            "Tài khoản chưa được thiết lập đầy đủ. Vui lòng đăng nhập lại.",
            status=403,
        )
    try:
        booking = get_booking(get_firestore_client(), booking_id)
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return _firebase_unavailable_response()
    if (
        booking is None
        or booking.get("user_id") != user_id
        or booking.get("status") != "APPROVED"
        or not booking.get("qr_code_token")
    ):
        raise Http404("No available check-in QR for this booking.")

    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=4,
    )
    qr.add_data(booking["qr_code_token"])
    qr.make(fit=True)
    image = qr.make_image(image_factory=SvgPathImage)
    output = io.BytesIO()
    image.save(output)
    response = HttpResponse(output.getvalue(), content_type="image/svg+xml")
    response["Cache-Control"] = "private, no-store"
    return response


@login_required
def calendar_page(request):
    if not _firebase_uid(request):
        return HttpResponse(
            "Tài khoản chưa được thiết lập đầy đủ. Vui lòng đăng nhập lại.",
            status=403,
        )
    try:
        rooms = list_active_rooms(get_firestore_client())
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return _firebase_unavailable_response()
    return render(request, "bookings/calendar.html", {"rooms": rooms})


@require_GET
def api_booking_events(request):
    if not request.user.is_authenticated or not _firebase_uid(request):
        return api_error("Authentication is required.", 401, "authentication_required")

    start_time = end_time = None
    start_value = request.GET.get("start")
    end_value = request.GET.get("end")
    try:
        if start_value:
            start_time = _parse_aware_datetime(start_value, "start")
        if end_value:
            end_time = _parse_aware_datetime(end_value, "end")
    except ValueError as exc:
        return api_error(str(exc), 400)
    if start_time and end_time and end_time <= start_time:
        return api_error("end must be later than start.", 400)

    room_id = request.GET.get("room_id") or None
    try:
        db = get_firestore_client()
        events = list_calendar_events(
            db,
            start_time=start_time,
            end_time=end_time,
            room_id=room_id,
        )
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return api_error(
            "Không thể tải lịch lúc này. Vui lòng thử lại sau.",
            503,
            "firestore_unavailable",
        )

    room_names = {}
    response_events = []
    try:
        for event in events:
            event_room_id = event.get("room_id", "")
            room_name = event.get("room_name")
            if not room_name and event_room_id not in room_names:
                room = get_room(db, event_room_id) if event_room_id else None
                room_names[event_room_id] = (
                    room.get("name", event_room_id) if room else event_room_id
                )
            response_events.append(
                {
                    "id": event.get("booking_id", event["id"]),
                    "title": room_name or room_names[event_room_id],
                    "start": event["start_time"].isoformat(),
                    "end": event["end_time"].isoformat(),
                    "allDay": False,
                    "backgroundColor": "#6d5ce8",
                    "extendedProps": {
                        "status": event.get("status", "APPROVED"),
                        "attendee_count": event.get("attendee_count"),
                        "room_id": event_room_id,
                    },
                }
            )
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return api_error(
            "Không thể tải thông tin phòng lúc này. Vui lòng thử lại sau.",
            503,
            "firestore_unavailable",
        )
    return JsonResponse(response_events, safe=False)


@csrf_exempt
@require_POST
def api_check_in(request):
    try:
        payload = _request_json(request)
    except ValueError as exc:
        return api_error(str(exc), 400)

    token = payload.get("qr_code_token")
    if not isinstance(token, str) or not token.strip():
        return api_error("qr_code_token is required.", 400)
    try:
        token = str(UUID(token.strip()))
    except ValueError:
        return api_error("qr_code_token must be a valid UUID.", 400)

    try:
        result = check_in_booking_with_lock(token=token)
    except BookingError as exc:
        return _booking_error_response(exc)
    except ValueError as exc:
        return api_error(str(exc), 400)
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return api_error(
            "Không thể xác thực check-in lúc này. Vui lòng thử lại sau.",
            503,
            "firestore_unavailable",
        )
    return JsonResponse(result)


def api_create_booking(request, room_id):
    if request.method != "POST":
        return api_error("Only POST is allowed.", 405, "method_not_allowed")
    if not request.user.is_authenticated or not _firebase_uid(request):
        return api_error("Authentication is required.", 401, "authentication_required")

    try:
        payload = _request_json(request)
        start_time = _parse_aware_datetime(payload.get("start_time"), "start_time")
        end_time = _parse_aware_datetime(payload.get("end_time"), "end_time")
        attendee_count = payload.get("attendee_count")
        purpose = payload.get("purpose")
        if (
            isinstance(attendee_count, bool)
            or not isinstance(attendee_count, int)
            or attendee_count < 1
        ):
            raise ValueError("attendee_count must be a positive integer.")
        if not isinstance(purpose, str) or not purpose.strip():
            raise ValueError("purpose must be a non-empty string.")
    except ValueError as exc:
        return api_error(str(exc), 400)

    try:
        booking = create_booking_with_lock(
            user=request.user,
            room_id=room_id,
            start_time=start_time,
            end_time=end_time,
            purpose=purpose.strip(),
            attendee_count=attendee_count,
        )
    except BookingError as exc:
        return _booking_error_response(exc)
    except ValueError as exc:
        return api_error(str(exc), 400)
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return api_error(
            "Không thể gửi yêu cầu đặt phòng lúc này. Vui lòng thử lại sau.",
            503,
            "firestore_unavailable",
        )

    return JsonResponse(booking, status=201)


def api_join_waitlist(request, room_id):
    if request.method != "POST":
        return api_error("Only POST is allowed.", 405, "method_not_allowed")
    if not request.user.is_authenticated or not _firebase_uid(request):
        return api_error("Authentication is required.", 401, "authentication_required")
    try:
        payload = _request_json(request)
        start_time = _parse_aware_datetime(payload.get("start_time"), "start_time")
        end_time = _parse_aware_datetime(payload.get("end_time"), "end_time")
        attendee_count = payload.get("attendee_count")
        purpose = payload.get("purpose")
        if (
            isinstance(attendee_count, bool)
            or not isinstance(attendee_count, int)
            or attendee_count < 1
        ):
            raise ValueError("attendee_count must be a positive integer.")
        if not isinstance(purpose, str) or not purpose.strip():
            raise ValueError("purpose must be a non-empty string.")
    except ValueError as exc:
        return api_error(str(exc), 400)

    try:
        result = create_waitlist_entry(
            user=request.user,
            room_id=room_id,
            start_time=start_time,
            end_time=end_time,
            attendee_count=attendee_count,
            purpose=purpose.strip(),
        )
    except BookingError as exc:
        return _booking_error_response(exc)
    except ValueError as exc:
        return api_error(str(exc), 400)
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return api_error(
            "Không thể thêm vào danh sách chờ lúc này. Vui lòng thử lại sau.",
            503,
            "firestore_unavailable",
        )
    return JsonResponse(result, status=201)


def api_decide_booking(request, booking_id):
    if request.method != "POST":
        return api_error("Only POST is allowed.", 405, "method_not_allowed")
    if not request.user.is_authenticated or not _firebase_uid(request):
        return api_error("Authentication is required.", 401, "authentication_required")
    try:
        can_approve = can_approve_bookings(request.user)
    except FirebaseRoleLookupError:
        return api_error(
            "Không thể xác minh quyền truy cập lúc này.",
            503,
            "role_service_unavailable",
        )
    if not can_approve:
        return api_error("Approver or admin role is required.", 403, "permission_denied")

    try:
        payload = _request_json(request)
    except ValueError as exc:
        return api_error(str(exc), 400)

    decision = payload.get("decision")
    if not isinstance(decision, str) or decision not in {"APPROVED", "REJECTED"}:
        return api_error("decision must be either APPROVED or REJECTED.", 400)
    reason = payload.get("reason", "")
    if not isinstance(reason, str) or len(reason) > 1000:
        return api_error("reason must be 1000 characters or fewer.", 400)

    try:
        result = decide_booking_with_lock(
            booking_id=str(booking_id),
            approver_id=_firebase_uid(request),
            is_approved=decision == "APPROVED",
            reason=reason,
        )
    except BookingError as exc:
        return _booking_error_response(exc)
    except ValueError as exc:
        return api_error(str(exc), 400)
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return api_error(
            "Không thể cập nhật yêu cầu đặt phòng lúc này. Vui lòng thử lại sau.",
            503,
            "firestore_unavailable",
        )

    return JsonResponse(result)


@booking_approver_required
def admin_bookings(request):
    return redirect(f"{reverse('admin_rooms')}?section=bookings#room-bookings")

@booking_approver_required
def admin_decide_booking(request, booking_id):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])

    decision = request.POST.get("decision")
    reason = request.POST.get("reason", "").strip()
    if decision not in {"APPROVED", "REJECTED"}:
        messages.error(request, "Thao tác duyệt không hợp lệ.")
        return redirect(f"{reverse('admin_rooms')}?section=bookings#room-bookings")
    if len(reason) > 1000:
        messages.error(request, "Lý do từ chối tối đa 1000 ký tự.")
        return redirect(f"{reverse('admin_rooms')}?section=bookings#room-bookings")

    try:
        decide_booking_with_lock(
            booking_id=booking_id,
            approver_id=request.user.firebase_uid,
            is_approved=decision == "APPROVED",
            reason=reason,
        )
    except BookingError as exc:
        messages.error(request, str(exc))
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return _firebase_unavailable_response()
    else:
        messages.success(
            request,
            "Đã duyệt yêu cầu." if decision == "APPROVED" else "Đã từ chối yêu cầu.",
        )
    return redirect(f"{reverse('admin_rooms')}?section=bookings#room-bookings")
@booking_approver_required
def admin_decide_waitlist(request, waitlist_id):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])

    decision = request.POST.get("decision")
    reason = request.POST.get("reason", "").strip()
    if decision not in {"APPROVED", "CANCELLED"}:
        messages.error(request, "Thao tác hàng chờ không hợp lệ.")
        return redirect(f"{reverse('admin_rooms')}?section=bookings#room-bookings")
    if decision == "CANCELLED" and not reason:
        messages.error(request, "Vui lòng nhập lý do hủy khỏi danh sách chờ.")
        return redirect(f"{reverse('admin_rooms')}?section=bookings#room-bookings")
    if len(reason) > 1000:
        messages.error(request, "Lý do tối đa 1000 ký tự.")
        return redirect(f"{reverse('admin_rooms')}?section=bookings#room-bookings")

    try:
        decide_waitlist_with_lock(
            waitlist_id=waitlist_id,
            approver_id=request.user.firebase_uid,
            decision=decision,
            reason=reason,
        )
    except BookingError as exc:
        messages.error(request, str(exc))
    except ValueError as exc:
        messages.error(request, str(exc))
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return _firebase_unavailable_response()
    else:
        messages.success(
            request,
            "Đã duyệt yêu cầu chờ phòng trống."
            if decision == "APPROVED"
            else "Đã hủy yêu cầu khỏi danh sách chờ.",
        )
    return redirect(f"{reverse('admin_rooms')}?section=bookings#room-bookings")


@admin_required
def admin_cancel_booking(request, booking_id):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])

    reason = request.POST.get("reason", "").strip()
    if not reason:
        messages.error(request, "Vui lòng nhập lý do hủy lịch.")
        return redirect(f"{reverse('admin_rooms')}?section=bookings#room-bookings")
    if len(reason) > 1000:
        messages.error(request, "Lý do hủy tối đa 1000 ký tự.")
        return redirect(f"{reverse('admin_rooms')}?section=bookings#room-bookings")

    try:
        cancel_approved_booking_with_lock(
            booking_id=booking_id,
            approver_id=request.user.firebase_uid,
            reason=reason,
        )
    except BookingError as exc:
        messages.error(request, str(exc))
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return _firebase_unavailable_response()
    else:
        messages.success(request, "Đã hủy lịch đặt phòng.")
    return redirect(f"{reverse('admin_rooms')}?section=bookings#room-bookings")

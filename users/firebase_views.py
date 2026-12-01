import json
from datetime import datetime
from json import JSONDecodeError
from urllib.parse import urlsplit

from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.contrib.auth import get_user_model
from firebase_admin.exceptions import FirebaseError
from google.api_core.exceptions import GoogleAPICallError

from config.api import api_error
from firebase_api.repository import list_user_bookings
from users.firebase_auth import (
    FirebaseConfigurationError,
    FirebaseRoleLookupError,
    get_firebase_role,
    get_firestore_client,
)


@login_required
@require_POST
def mark_notifications_read(request):
    if not request.user.firebase_uid:
        return api_error("Tài khoản chưa liên kết Firebase.", 403, "firebase_uid_missing")
    try:
        payload = json.loads(request.body or b"{}")
    except (JSONDecodeError, UnicodeDecodeError):
        return api_error("Nội dung yêu cầu không hợp lệ.", 400, "invalid_request")
    if not isinstance(payload, dict):
        return api_error("Nội dung yêu cầu không hợp lệ.", 400, "invalid_request")
    notification_type = payload.get("type")
    if notification_type not in (None, "BOOKING_REQUEST"):
        return api_error("Loại thông báo không hợp lệ.", 400, "invalid_notification_type")

    try:
        db = get_firestore_client()
        notifications = (
            db
            .collection("users")
            .document(request.user.firebase_uid)
            .collection("notifications")
        )
        from google.cloud.firestore_v1.base_query import FieldFilter

        unread = notifications.where(
            filter=FieldFilter("read", "==", False)
        ).stream()
        batch = db.batch()
        count = 0
        for snapshot in unread:
            if (
                notification_type
                and (snapshot.to_dict() or {}).get("type") != notification_type
            ):
                continue
            batch.update(snapshot.reference, {"read": True})
            count += 1
        if count:
            batch.commit()
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return api_error(
            "Không thể đánh dấu thông báo đã xem.",
            503,
            "notification_service_unavailable",
        )
    return JsonResponse({"unread_count": 0, "marked_read": count})


def _profile_booking_summary(bookings):
    approved_bookings = [
        booking
        for booking in bookings
        if booking.get("status") in {"APPROVED", "CHECKED_IN"}
    ]
    duration_seconds = 0.0
    for booking in approved_bookings:
        start_time = booking.get("start_time")
        end_time = booking.get("end_time")
        if not isinstance(start_time, datetime) or not isinstance(end_time, datetime):
            continue
        if timezone.is_naive(start_time):
            start_time = timezone.make_aware(start_time)
        if timezone.is_naive(end_time):
            end_time = timezone.make_aware(end_time)
        if end_time > start_time:
            duration_seconds += (end_time - start_time).total_seconds()

    pending_count = sum(
        booking.get("status") == "PENDING" for booking in bookings
    )
    return approved_bookings, round(duration_seconds / 3600, 1), pending_count


@login_required
def firebase_profile(request):
    extra_profile = {}
    firestore_db = None
    if request.user.firebase_uid:
        try:
            firestore_db = get_firestore_client()
            profile = (
                firestore_db.collection("users")
                .document(request.user.firebase_uid)
                .get()
            )
            if profile.exists:
                extra_profile = profile.to_dict() or {}
        except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
            extra_profile = {}

    if request.method == "POST":
        full_name = request.POST.get("full_name", "").strip()
        phone = request.POST.get("phone", "").strip()
        department = request.POST.get("department", "").strip()

        if not 2 <= len(full_name) <= 80:
            profile_error = "Họ và tên phải có từ 2 đến 80 ký tự."
        elif phone and (not phone.isdigit() or not 8 <= len(phone) <= 15):
            profile_error = "Số điện thoại phải gồm 8-15 chữ số."
        elif len(department) > 100:
            profile_error = "Đơn vị công tác không được vượt quá 100 ký tự."
        else:
            name_parts = full_name.split(" ", 1)
            request.user.first_name = name_parts[0][:150]
            request.user.last_name = name_parts[1][:150] if len(name_parts) == 2 else ""
            request.user.save(update_fields=["first_name", "last_name"])

            extra_profile.update(
                {
                    "display_name": full_name,
                    "phone": phone,
                    "department": department,
                }
            )
            try:
                if request.user.firebase_uid:
                    get_firestore_client().collection("users").document(
                        request.user.firebase_uid
                    ).set(extra_profile, merge=True)
            except Exception:
                pass
            profile_error = None

        if profile_error is None:
            from django.contrib import messages

            messages.success(request, "Đã cập nhật hồ sơ.")
    else:
        profile_error = None

    bookings = []
    if request.user.firebase_uid:
        if firestore_db is None:
            return HttpResponse(
                "Không thể tải thống kê đặt phòng lúc này. Vui lòng thử lại sau.",
                status=503,
            )
        try:
            bookings = list_user_bookings(firestore_db, request.user.firebase_uid)
        except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
            return HttpResponse(
                "Không thể tải thống kê đặt phòng lúc này. Vui lòng thử lại sau.",
                status=503,
            )

    approved_bookings, booking_hours, pending_count = _profile_booking_summary(
        bookings
    )
    display_name = (
        extra_profile.get("display_name")
        or request.user.get_full_name()
        or request.user.username
    )
    context = {
        "profile_display_name": display_name,
        "profile_phone": extra_profile.get("phone", ""),
        "profile_department": extra_profile.get("department", ""),
        "profile_error": profile_error,
        "booking_count": len(bookings),
        "approved_count": len(approved_bookings),
        "booking_hours": booking_hours,
        "booking_days": round(booking_hours / 24, 1),
        "pending_count": pending_count,
    }
    return render(request, "users/profile.html", context)


@require_POST
def firebase_registration(request):
    if not request.user.is_authenticated or not getattr(request, "firebase_claims", None):
        return api_error(
            "Phiên đăng ký không hợp lệ. Vui lòng đăng ký lại.",
            401,
            "invalid_token",
        )

    try:
        payload = json.loads(request.body or "{}")
    except JSONDecodeError:
        return api_error("Request body must be valid JSON.", 400, "invalid_json")
    if not isinstance(payload, dict):
        return api_error("Request body must be a JSON object.", 400, "invalid_json")

    full_name = payload.get("full_name")
    email = payload.get("email")
    if not isinstance(full_name, str) or not 2 <= len(full_name.strip()) <= 80:
        return api_error(
            "Họ và tên phải có từ 2 đến 80 ký tự.",
            400,
            "invalid_full_name",
        )
    if not isinstance(email, str):
        return api_error("Email không hợp lệ.", 400, "invalid_email")

    email = email.strip()
    try:
        validate_email(email)
    except ValidationError:
        return api_error("Email không hợp lệ.", 400, "invalid_email")

    claims = request.firebase_claims
    claim_email = claims.get("email")
    if not isinstance(claim_email, str) or claim_email.lower() != email.lower():
        return api_error(
            "Email đăng ký không khớp với tài khoản Firebase.",
            400,
            "email_mismatch",
        )

    full_name = " ".join(full_name.strip().split())
    name_parts = full_name.split(" ", 1)
    user_model = get_user_model()
    user = request.user
    user.first_name = name_parts[0][:150]
    user.last_name = name_parts[1][:150] if len(name_parts) == 2 else ""
    user.email = email
    user.save(update_fields=["first_name", "last_name", "email"])

    try:
        firestore = get_firestore_client()
        profile_ref = firestore.collection("users").document(user.firebase_uid)
        profile = profile_ref.get()
        profile_data = profile.to_dict() if profile.exists else {}
        role = profile_data.get("role") if isinstance(profile_data, dict) else None
        if role not in user_model.Role.values:
            role = user_model.Role.USER
        profile_ref.set(
            {
                "email": email,
                "display_name": full_name,
                "role": role,
            },
            merge=True,
        )
    except Exception:
        return api_error(
            "Không thể lưu hồ sơ người dùng lúc này.",
            503,
            "profile_service_unavailable",
        )

    user.role = role
    user.save(update_fields=["role"])
    login(
        request,
        user,
        backend="django.contrib.auth.backends.ModelBackend",
    )

    return JsonResponse(
        {
            "registered": True,
            "role": role,
            "redirect_url": reverse("room_list"),
        }
    )


@require_POST
def firebase_session_login(request):
    if not request.user.is_authenticated or not getattr(request, "firebase_claims", None):
        return api_error(
            "Phiên đăng nhập không hợp lệ. Vui lòng đăng nhập lại.",
            401,
            "invalid_token",
        )

    try:
        payload = json.loads(request.body or "{}")
    except JSONDecodeError:
        return api_error("Request body must be valid JSON.", 400, "invalid_json")
    if not isinstance(payload, dict):
        return api_error("Request body must be a JSON object.", 400, "invalid_json")

    try:
        role = get_firebase_role(request.user.firebase_uid)
    except FirebaseRoleLookupError:
        return api_error(
            "Không thể xác minh quyền truy cập lúc này.",
            503,
            "role_service_unavailable",
        )
    request.user.role = role
    request.user.save(update_fields=["role"])

    login(
        request,
        request.user,
        backend="django.contrib.auth.backends.ModelBackend",
    )
    next_url = payload.get("next", "")
    if not isinstance(next_url, str) or not url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        next_url = ""

    default_url = {
        "ADMIN": reverse("admin_dashboard"),
        "APPROVER": reverse("admin_bookings"),
    }.get(role, reverse("room_list"))
    next_path = urlsplit(next_url).path
    management_path = reverse("admin_dashboard")
    booking_management_path = reverse("admin_bookings")
    blocked_management_path = role == "USER" and next_path.startswith(
        management_path
    )
    approver_restricted_path = role == "APPROVER" and (
        next_path.startswith(management_path)
        and not next_path.startswith(booking_management_path)
    )
    if next_url and not (blocked_management_path or approver_restricted_path):
        redirect_url = next_url
    else:
        redirect_url = default_url

    return JsonResponse(
        {"authenticated": True, "role": role, "redirect_url": redirect_url}
    )

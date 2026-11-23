import json
from json import JSONDecodeError
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_POST
from firebase_admin.exceptions import FirebaseError
from google.api_core.exceptions import GoogleAPICallError

from ai_assistant.ai_service import (
    AIServiceError,
    AIServiceUnavailable,
    ask_openai,
    generate_decision_reason,
    summarize_weekly_usage,
    suggest_room,
)
from config.api import api_error
from firebase_api.repository import (
    get_booking,
    get_waitlist_entry,
    list_active_rooms,
    list_bookings_in_period,
)
from users.firebase_auth import (
    FirebaseConfigurationError,
    FirebaseRoleLookupError,
    get_firestore_client,
)
from users.permissions import can_approve_bookings


def _firebase_uid(request):
    return getattr(request.user, "firebase_uid", None)


def _firestore_unavailable():
    return api_error(
        "Dịch vụ hiện không khả dụng. Vui lòng thử lại sau.",
        503,
        "firestore_unavailable",
    )


def _read_json_object(request):
    if request.content_type != "application/json":
        raise ValueError("Content-Type must be application/json.")
    try:
        payload = json.loads(request.body)
    except (JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError("Request body must contain valid JSON.") from exc
    if not isinstance(payload, dict):
        raise ValueError("JSON request body must be an object.")
    return payload


def _decision_booking_info(booking):
    return {
        "room_name": booking["room"]["name"],
        "purpose": booking["purpose"],
        "start_time": timezone.localtime(booking["start_time"]).strftime(
            "%d/%m/%Y %H:%M"
        ),
        "end_time": timezone.localtime(booking["end_time"]).strftime(
            "%d/%m/%Y %H:%M"
        ),
        "attendee_count": booking["attendee_count"],
    }


@login_required
def assistant_page(request):
    return render(request, "ai_assistant/assistant.html")


@require_POST
def api_suggest_room(request):
    if not request.user.is_authenticated or not _firebase_uid(request):
        return api_error("Authentication is required.", 401, "authentication_required")
    try:
        payload = _read_json_object(request)
    except ValueError as exc:
        return api_error(str(exc), 400)

    requirement = payload.get("requirement")
    if not isinstance(requirement, str) or not requirement.strip():
        return api_error("requirement must be a non-empty string.", 400)

    try:
        rooms = list_active_rooms(get_firestore_client())
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return _firestore_unavailable()
    suggestion = suggest_room(requirement.strip(), rooms)
    return JsonResponse(suggestion)


@require_POST
def api_ask(request):
    if not request.user.is_authenticated or not _firebase_uid(request):
        return api_error("Authentication is required.", 401, "authentication_required")
    try:
        payload = _read_json_object(request)
    except ValueError as exc:
        return api_error(str(exc), 400)

    question = payload.get("question")
    web_search = payload.get("web_search", False)
    if not isinstance(question, str) or not question.strip():
        return api_error("question must be a non-empty string.", 400)
    if len(question) > 4000:
        return api_error("question must be 4000 characters or fewer.", 400)
    if not isinstance(web_search, bool):
        return api_error("web_search must be a boolean.", 400)

    try:
        result = ask_openai(question.strip(), web_search=web_search)
    except AIServiceUnavailable as exc:
        return api_error(str(exc), 503, "openai_not_configured")
    except AIServiceError as exc:
        return api_error(str(exc), 502, "openai_request_failed")
    return JsonResponse(result)


@require_POST
def api_decision_reason(request, booking_id):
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
        payload = _read_json_object(request)
    except ValueError as exc:
        return api_error(str(exc), 400)

    decision = payload.get("decision")
    if not isinstance(decision, str) or decision not in {"APPROVED", "REJECTED"}:
        return api_error("decision must be either APPROVED or REJECTED.", 400)
    reason_hint = payload.get("reason", "")
    if not isinstance(reason_hint, str) or len(reason_hint) > 1000:
        return api_error("reason must be 1000 characters or fewer.", 400)
    try:
        booking = get_booking(get_firestore_client(), booking_id)
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return _firestore_unavailable()
    if booking is None:
        return api_error("Booking was not found.", 404, "booking_not_found")
    if booking.get("status") != "PENDING":
        return api_error(
            "Only PENDING bookings can receive a decision draft.",
            409,
            "invalid_booking_state",
        )

    return JsonResponse(
        {
            "booking_id": booking["id"],
            "decision": decision,
            "draft_reason": generate_decision_reason(
                _decision_booking_info(booking),
                is_approved=decision == "APPROVED",
                reason_hint=reason_hint.strip(),
            ),
        }
    )


@require_POST
def api_waitlist_decision_reason(request, waitlist_id):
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
        payload = _read_json_object(request)
    except ValueError as exc:
        return api_error(str(exc), 400)

    decision = payload.get("decision")
    if not isinstance(decision, str) or decision not in {"APPROVED", "CANCELLED"}:
        return api_error("decision must be either APPROVED or CANCELLED.", 400)
    reason_hint = payload.get("reason", "")
    if not isinstance(reason_hint, str) or len(reason_hint) > 1000:
        return api_error("reason must be 1000 characters or fewer.", 400)
    try:
        waitlist_entry = get_waitlist_entry(get_firestore_client(), waitlist_id)
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return _firestore_unavailable()
    if waitlist_entry is None:
        return api_error("Waitlist request was not found.", 404, "waitlist_not_found")
    if waitlist_entry.get("status") != "WAITING":
        return api_error(
            "Only WAITING requests can receive a decision draft.",
            409,
            "invalid_waitlist_state",
        )

    return JsonResponse(
        {
            "waitlist_id": waitlist_entry["id"],
            "decision": decision,
            "draft_reason": generate_decision_reason(
                _decision_booking_info(waitlist_entry),
                is_approved=decision == "APPROVED",
                reason_hint=reason_hint.strip(),
                decision=decision,
            ),
        }
    )


@require_POST
def api_weekly_usage_summary(request):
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

    end_time = timezone.now()
    start_time = end_time - timedelta(days=7)
    try:
        bookings = list_bookings_in_period(
            get_firestore_client(),
            start_time=start_time,
            end_time=end_time,
        )
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
        return _firestore_unavailable()
    data = [
        {
            "room_name": booking["room"]["name"],
            "status": booking["status"],
            "attendee_count": booking["attendee_count"],
            "start_time": booking["start_time"].isoformat(),
            "end_time": booking["end_time"].isoformat(),
        }
        for booking in bookings
        if booking["status"] not in {"CANCELLED", "REJECTED"}
    ]
    return JsonResponse(
        {
            "period": {
                "start": start_time.isoformat(),
                "end": end_time.isoformat(),
            },
            "booking_count": len(data),
            "summary": summarize_weekly_usage(data),
        }
    )

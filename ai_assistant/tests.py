import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase, override_settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from ai_assistant.ai_service import (
    generate_decision_reason,
    summarize_weekly_usage,
    suggest_room,
    ask_openai,
    AIServiceUnavailable,
)


@override_settings(OPENAI_API_KEY="")
class AiServiceFallbackTests(SimpleTestCase):
    def test_suggest_room_matches_type_equipment_and_capacity(self):
        rooms = [
            {
                "id": 1,
                "name": "Phòng học 101",
                "capacity": 40,
                "room_type": "CLASSROOM",
                "equipment": ["máy chiếu"],
            },
            {
                "id": 2,
                "name": "Lab 201",
                "capacity": 35,
                "room_type": "LAB",
                "equipment": ["30 máy tính", "máy chiếu"],
            },
        ]

        result = suggest_room(
            "cần phòng lab 30 máy có máy chiếu sáng mai",
            rooms,
        )

        self.assertEqual(result["room"]["id"], 2)
        self.assertEqual(result["source"], "fallback")

    def test_decision_reason_falls_back_to_professional_template(self):
        reason = generate_decision_reason(
            {"room_name": "Lab 201", "purpose": "thực hành"},
            is_approved=True,
        )

        self.assertIn("Lab 201", reason)
        self.assertIn("đã được duyệt", reason)

    def test_decision_reason_fallback_includes_approver_reason_hint(self):
        reason = generate_decision_reason(
            {"room_name": "Lab 201"},
            is_approved=False,
            reason_hint="Trùng lịch học chính thức.",
        )

        self.assertIn("Lab 201", reason)
        self.assertIn("Trùng lịch học chính thức", reason)

    def test_waitlist_cancellation_fallback_names_the_waitlist(self):
        reason = generate_decision_reason(
            {
                "room_name": "Lab 201",
                "start_time": "30/11/2026 07:00",
                "end_time": "30/11/2026 11:00",
            },
            is_approved=False,
            decision="CANCELLED",
        )

        self.assertIn("hủy khỏi danh sách chờ", reason)
        self.assertIn("30/11/2026 07:00", reason)

    def test_decision_reason_fallback_stays_within_post_limit(self):
        reason = generate_decision_reason(
            {"room_name": "Lab 201"},
            is_approved=False,
            reason_hint="ghi chú " * 200,
        )

        self.assertLessEqual(len(reason), 1000)

    def test_weekly_summary_falls_back_to_local_aggregation(self):
        summary = summarize_weekly_usage(
            [
                {"room_name": "Lab 201", "status": "APPROVED"},
                {"room_name": "Lab 201", "status": "PENDING"},
                {"room_name": "Phòng 101", "status": "APPROVED"},
            ]
        )

        self.assertIn("3 lượt đặt phòng", summary)
        self.assertIn("Lab 201", summary)

    def test_empty_week_has_clear_summary(self):
        self.assertIn("chưa ghi nhận", summarize_weekly_usage([]))

    def test_openai_question_returns_web_citations(self):
        annotation = SimpleNamespace(
            type="url_citation",
            title="Nguồn kiểm chứng",
            url="https://example.com/article",
        )
        response = SimpleNamespace(
            output_text="Đây là câu trả lời có nguồn.",
            output=[
                SimpleNamespace(
                    type="message",
                    content=[SimpleNamespace(annotations=[annotation])],
                )
            ],
        )
        mock_client = SimpleNamespace(
            responses=SimpleNamespace(
                create=Mock(return_value=response)
            )
        )

        with override_settings(
            OPENAI_API_KEY="test-key",
            OPENAI_MODEL="gpt-4o-mini",
            OPENAI_WEB_SEARCH_MODEL="gpt-6.2-astra",
        ), patch("openai.OpenAI", return_value=mock_client) as openai_client:
            result = ask_openai("Tìm thông tin mới", web_search=True)

        self.assertEqual(result["answer"], "Đây là câu trả lời có nguồn.")
        self.assertEqual(result["citations"][0]["url"], "https://example.com/article")
        self.assertTrue(result["web_search"])
        openai_client.assert_called_once_with(api_key="test-key")
        mock_client.responses.create.assert_called_once()
        self.assertEqual(
            mock_client.responses.create.call_args.kwargs["tools"][0]["type"],
            "web_search",
        )

    def test_openai_question_requires_api_key(self):
        with self.assertRaises(AIServiceUnavailable):
            ask_openai("Câu hỏi")


@override_settings(OPENAI_API_KEY="")
class AiApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="ai-user",
            password="test-password",
            firebase_uid="firebase-ai-user",
        )
        self.room = {
            "id": "lab-ai",
            "name": "Lab AI",
            "capacity": 32,
            "room_type": "LAB",
            "equipment": ["32 máy tính", "máy chiếu"],
        }

    def test_room_suggestion_endpoint_uses_fallback_without_key(self):
        self.client.force_login(self.user)

        with patch("ai_assistant.views.get_firestore_client"), patch(
            "ai_assistant.views.list_active_rooms",
            return_value=[self.room],
        ):
            response = self.client.post(
                reverse("api_suggest_room"),
                data=json.dumps(
                    {"requirement": "cần phòng lab 30 máy có máy chiếu"}
                ),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content)
        self.assertEqual(result["room"]["id"], self.room["id"])
        self.assertEqual(result["source"], "fallback")

    def test_approver_can_request_ai_draft_for_booking_rejection(self):
        self.client.force_login(self.user)
        booking = {
            "id": "booking-1",
            "room": {"name": "Phòng G503"},
            "purpose": "Học bù",
            "start_time": datetime(2026, 11, 30, 0, tzinfo=timezone.utc),
            "end_time": datetime(2026, 11, 30, 4, tzinfo=timezone.utc),
            "attendee_count": 14,
            "status": "PENDING",
        }
        with patch("ai_assistant.views.can_approve_bookings", return_value=True), patch(
            "ai_assistant.views.get_firestore_client"
        ), patch("ai_assistant.views.get_booking", return_value=booking), patch(
            "ai_assistant.views.generate_decision_reason",
            return_value="Phòng đã có lịch học chính thức.",
        ) as generate_reason:
            response = self.client.post(
                reverse("api_decision_reason", args=["booking-1"]),
                data=json.dumps(
                    {
                        "decision": "REJECTED",
                        "reason": "Trùng lịch học chính thức của khoa.",
                    }
                ),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["draft_reason"],
            "Phòng đã có lịch học chính thức.",
        )
        self.assertFalse(generate_reason.call_args.kwargs["is_approved"])
        self.assertEqual(
            generate_reason.call_args.kwargs["reason_hint"],
            "Trùng lịch học chính thức của khoa.",
        )

    def test_approver_can_request_ai_draft_for_booking_approval(self):
        self.client.force_login(self.user)
        booking = {
            "id": "booking-1",
            "room": {"name": "Phòng G503"},
            "purpose": "Học bù",
            "start_time": datetime(2026, 11, 30, 0, tzinfo=timezone.utc),
            "end_time": datetime(2026, 11, 30, 4, tzinfo=timezone.utc),
            "attendee_count": 14,
            "status": "PENDING",
        }
        with patch("ai_assistant.views.can_approve_bookings", return_value=True), patch(
            "ai_assistant.views.get_firestore_client"
        ), patch("ai_assistant.views.get_booking", return_value=booking), patch(
            "ai_assistant.views.generate_decision_reason",
            return_value="Yêu cầu đã được duyệt.",
        ) as generate_reason:
            response = self.client.post(
                reverse("api_decision_reason", args=["booking-1"]),
                data=json.dumps({"decision": "APPROVED", "reason": "Đã kiểm tra lịch."}),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["draft_reason"],
            "Yêu cầu đã được duyệt.",
        )
        self.assertTrue(generate_reason.call_args.kwargs["is_approved"])
        self.assertEqual(
            generate_reason.call_args.kwargs["reason_hint"],
            "Đã kiểm tra lịch.",
        )

    def test_decision_reason_api_rejects_non_pending_booking(self):
        self.client.force_login(self.user)
        booking = {
            "id": "booking-1",
            "room": {"name": "Phòng G503"},
            "purpose": "Học bù",
            "start_time": datetime(2026, 11, 30, 0, tzinfo=timezone.utc),
            "end_time": datetime(2026, 11, 30, 4, tzinfo=timezone.utc),
            "attendee_count": 14,
            "status": "APPROVED",
        }
        with patch("ai_assistant.views.can_approve_bookings", return_value=True), patch(
            "ai_assistant.views.get_firestore_client"
        ), patch("ai_assistant.views.get_booking", return_value=booking), patch(
            "ai_assistant.views.generate_decision_reason"
        ) as generate_reason:
            response = self.client.post(
                reverse("api_decision_reason", args=["booking-1"]),
                data=json.dumps({"decision": "APPROVED"}),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 409)
        generate_reason.assert_not_called()

    def test_approver_can_request_ai_draft_for_waitlist_cancellation(self):
        self.client.force_login(self.user)
        waitlist_entry = {
            "id": "waitlist-1",
            "room": {"name": "Phòng G503"},
            "purpose": "Học bù",
            "start_time": datetime(2026, 11, 30, 0, tzinfo=timezone.utc),
            "end_time": datetime(2026, 11, 30, 4, tzinfo=timezone.utc),
            "attendee_count": 14,
            "status": "WAITING",
        }
        with patch("ai_assistant.views.can_approve_bookings", return_value=True), patch(
            "ai_assistant.views.get_firestore_client"
        ), patch(
            "ai_assistant.views.get_waitlist_entry", return_value=waitlist_entry
        ), patch(
            "ai_assistant.views.generate_decision_reason",
            return_value="Yêu cầu đã được hủy khỏi danh sách chờ.",
        ) as generate_reason:
            response = self.client.post(
                reverse("api_waitlist_decision_reason", args=["waitlist-1"]),
                data=json.dumps(
                    {
                        "decision": "CANCELLED",
                        "reason": "Không còn nhu cầu.",
                    }
                ),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["draft_reason"],
            "Yêu cầu đã được hủy khỏi danh sách chờ.",
        )
        self.assertEqual(generate_reason.call_args.args[0]["room_name"], "Phòng G503")
        self.assertEqual(
            generate_reason.call_args.args[0]["start_time"],
            "30/11/2026 07:00",
        )
        self.assertFalse(generate_reason.call_args.kwargs["is_approved"])
        self.assertEqual(generate_reason.call_args.kwargs["decision"], "CANCELLED")
        self.assertEqual(
            generate_reason.call_args.kwargs["reason_hint"],
            "Không còn nhu cầu.",
        )

    def test_approver_can_request_ai_draft_for_waitlist_approval(self):
        self.client.force_login(self.user)
        waitlist_entry = {
            "id": "waitlist-1",
            "room": {"name": "Phòng G503"},
            "purpose": "Học bù",
            "start_time": datetime(2026, 11, 30, 0, tzinfo=timezone.utc),
            "end_time": datetime(2026, 11, 30, 4, tzinfo=timezone.utc),
            "attendee_count": 14,
            "status": "WAITING",
        }
        with patch("ai_assistant.views.can_approve_bookings", return_value=True), patch(
            "ai_assistant.views.get_firestore_client"
        ), patch(
            "ai_assistant.views.get_waitlist_entry", return_value=waitlist_entry
        ), patch(
            "ai_assistant.views.generate_decision_reason",
            return_value="Yêu cầu đã được duyệt.",
        ) as generate_reason:
            response = self.client.post(
                reverse("api_waitlist_decision_reason", args=["waitlist-1"]),
                data=json.dumps({"decision": "APPROVED"}),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["decision"], "APPROVED")
        self.assertTrue(generate_reason.call_args.kwargs["is_approved"])
        self.assertEqual(generate_reason.call_args.kwargs["decision"], "APPROVED")

    def test_waitlist_decision_reason_rejects_non_waiting_entry(self):
        self.client.force_login(self.user)
        waitlist_entry = {
            "id": "waitlist-1",
            "status": "CANCELLED",
        }
        with patch("ai_assistant.views.can_approve_bookings", return_value=True), patch(
            "ai_assistant.views.get_firestore_client"
        ), patch(
            "ai_assistant.views.get_waitlist_entry", return_value=waitlist_entry
        ), patch("ai_assistant.views.generate_decision_reason") as generate_reason:
            response = self.client.post(
                reverse("api_waitlist_decision_reason", args=["waitlist-1"]),
                data=json.dumps({"decision": "APPROVED"}),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 409)
        generate_reason.assert_not_called()

    def test_regular_user_cannot_request_ai_decision_draft(self):
        self.client.force_login(self.user)

        with patch("ai_assistant.views.can_approve_bookings", return_value=False):
            response = self.client.post(
                reverse("api_decision_reason", args=["booking-1"]),
                data=json.dumps({"decision": "REJECTED"}),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 403)

    def test_weekly_summary_requires_approver_role(self):
        self.client.force_login(self.user)

        with patch("ai_assistant.views.can_approve_bookings", return_value=False):
            response = self.client.post(
                reverse("api_weekly_usage"),
                data="{}",
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 403)

    def test_assistant_page_requires_login(self):
        response = self.client.get(reverse("ai_assistant_page"))
        self.assertEqual(response.status_code, 302)

    def test_authenticated_user_can_open_assistant_page(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("ai_assistant_page"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Tìm kiếm web")
        self.assertContains(response, reverse("api_ask"))

    def test_question_endpoint_reports_missing_openai_key(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("api_ask"),
            data=json.dumps({"question": "Tìm thông tin", "web_search": True}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            json.loads(response.content)["error"]["code"],
            "openai_not_configured",
        )

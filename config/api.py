from django.http import JsonResponse


def api_error(message, status, code="invalid_request"):
    return JsonResponse(
        {"error": {"code": code, "message": message}},
        status=status,
    )

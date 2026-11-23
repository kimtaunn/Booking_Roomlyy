from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse

from users.firebase_auth import FirebaseRoleLookupError, get_firebase_role


def can_approve_bookings(user):
    if not user.is_authenticated or not user.firebase_uid:
        return False
    return get_firebase_role(user.firebase_uid) in {"APPROVER", "ADMIN"}


def roles_required(*allowed_roles):
    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapped(request, *args, **kwargs):
            firebase_uid = getattr(request.user, "firebase_uid", None)
            if not firebase_uid:
                raise PermissionDenied

            try:
                role = get_firebase_role(firebase_uid)
            except FirebaseRoleLookupError:
                return HttpResponse(
                    "Không thể xác minh quyền truy cập lúc này. Vui lòng thử lại sau.",
                    status=503,
                )

            request.user.role = role
            if role not in allowed_roles:
                raise PermissionDenied
            return view_func(request, *args, **kwargs)

        return wrapped

    return decorator


admin_required = roles_required("ADMIN")
booking_approver_required = roles_required("APPROVER", "ADMIN")

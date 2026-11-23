from django.contrib import messages
from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.shortcuts import redirect, render
from firebase_admin import auth
from firebase_admin.exceptions import FirebaseError
from google.api_core.exceptions import GoogleAPICallError

from firebase_api.services import assign_user_role
from users.forms import UserRoleForm
from users.firebase_auth import FirebaseConfigurationError, get_firestore_client
from users.permissions import admin_required


@admin_required
def manage_user_roles(request):
    form = UserRoleForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            target = auth.get_user_by_email(form.cleaned_data["email"])
            if target.uid == request.user.firebase_uid:
                form.add_error("email", "Không thể tự thay đổi vai trò của chính mình.")
            else:
                role = form.cleaned_data["role"]
                assign_user_role(
                    get_firestore_client(),
                    user_id=target.uid,
                    role=role,
                )
                get_user_model().objects.filter(firebase_uid=target.uid).update(
                    role=role
                )
        except auth.UserNotFoundError:
            form.add_error("email", "Không tìm thấy tài khoản có email này.")
        except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError):
            return HttpResponse(
                "Không thể cập nhật vai trò lúc này. Vui lòng thử lại sau.",
                status=503,
            )
        else:
            if not form.errors:
                messages.success(request, "Đã cập nhật vai trò tài khoản.")
                return redirect("admin_user_roles")

    return render(request, "management/user_roles.html", {"form": form})

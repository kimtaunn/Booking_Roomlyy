import hashlib
import json
import logging
import os

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.conf import settings
from django.middleware.csrf import CsrfViewMiddleware
from firebase_admin.exceptions import FirebaseError
from google.api_core.exceptions import GoogleAPICallError


logger = logging.getLogger(__name__)


class FirebaseAuthenticationError(Exception):
    pass


class FirebaseConfigurationError(FirebaseAuthenticationError):
    pass


class FirebaseRoleLookupError(Exception):
    pass


def _firebase_app():
    import firebase_admin
    from firebase_admin import credentials

    try:
        return firebase_admin.get_app()
    except ValueError:
        pass

    service_account_json = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON", "")
    service_account_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "")
    try:
        if service_account_json:
            service_account_info = json.loads(service_account_json)
            credential = credentials.Certificate(service_account_info)
            project_id = (
                os.getenv("FIREBASE_PROJECT_ID")
                or getattr(settings, "FIREBASE_PROJECT_ID", "")
                or service_account_info.get("project_id")
            )
        elif service_account_path:
            credential = credentials.Certificate(service_account_path)
            project_id = os.getenv("FIREBASE_PROJECT_ID") or getattr(
                settings,
                "FIREBASE_PROJECT_ID",
                "",
            )
        else:
            raise FirebaseConfigurationError(
                "Configure FIREBASE_SERVICE_ACCOUNT_JSON or "
                "GOOGLE_APPLICATION_CREDENTIALS."
            )
    except FirebaseConfigurationError:
        raise
    except Exception as exc:
        raise FirebaseConfigurationError(
            "Firebase service-account configuration is invalid."
        ) from exc

    options = {"projectId": project_id} if project_id else None
    try:
        return firebase_admin.initialize_app(credential, options=options)
    except ValueError:
        # Another request may have initialized the default app concurrently.
        try:
            return firebase_admin.get_app()
        except ValueError as exc:
            raise FirebaseConfigurationError(
                "Firebase Admin could not initialize its default app."
            ) from exc
    except Exception as exc:
        raise FirebaseConfigurationError(
            "Firebase Admin could not initialize its default app."
        ) from exc


def get_firebase_role(firebase_uid):
    from firebase_admin import firestore

    user_model = get_user_model()
    try:
        profile = (
            firestore.client(app=_firebase_app())
            .collection("users")
            .document(firebase_uid)
            .get()
        )
    except (FirebaseConfigurationError, FirebaseError, GoogleAPICallError) as exc:
        logger.error("Firebase role lookup failed.")
        raise FirebaseRoleLookupError(
            "Could not verify the Firebase user's role."
        ) from exc

    if not profile.exists:
        return user_model.Role.USER

    role = (profile.to_dict() or {}).get("role")
    if role not in user_model.Role.values:
        logger.error("Firebase user profile has a missing or invalid role.")
        return user_model.Role.USER
    return role


def get_firestore_client():
    from firebase_admin import firestore

    return firestore.client(app=_firebase_app())


def verify_firebase_id_token(token):
    from firebase_admin import auth

    app = _firebase_app()
    try:
        return auth.verify_id_token(token, app=app, check_revoked=True)
    except Exception as exc:
        raise FirebaseAuthenticationError(
            "Firebase ID token verification failed."
        ) from exc


class FirebaseAuthenticationMiddleware:
    """Authenticate requests carrying a Firebase Bearer ID token."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        authorization = request.headers.get("Authorization", "")
        scheme, separator, token = authorization.partition(" ")
        if scheme.lower() == "bearer":
            if not separator or not token.strip():
                request.user = AnonymousUser()
            else:
                self._authenticate_request(request, token.strip())
        return self.get_response(request)

    @staticmethod
    def _authenticate_request(request, token):
        try:
            claims = verify_firebase_id_token(token)
        except FirebaseConfigurationError:
            logger.error("Firebase auth token received but Firebase is not configured.")
            request.user = AnonymousUser()
            return
        except FirebaseAuthenticationError:
            logger.warning("Rejected invalid Firebase ID token.")
            request.user = AnonymousUser()
            return

        firebase_uid = claims.get("uid") or claims.get("sub")
        if not isinstance(firebase_uid, str) or not firebase_uid:
            logger.warning("Rejected Firebase token without a UID claim.")
            request.user = AnonymousUser()
            return

        user_model = get_user_model()
        username = "firebase_" + hashlib.sha256(
            firebase_uid.encode("utf-8")
        ).hexdigest()
        user, _ = user_model.objects.get_or_create(
            firebase_uid=firebase_uid,
            defaults={
                "username": username,
                "email": (
                    claims.get("email", "")
                    if isinstance(claims.get("email", ""), str)
                    else ""
                ),
                "role": user_model.Role.USER,
            },
        )
        if not user.is_active:
            request.user = AnonymousUser()
            return

        request.user = user
        request.firebase_claims = claims


class FirebaseAwareCsrfViewMiddleware(CsrfViewMiddleware):
    """Skip CSRF only for requests authenticated by a verified Firebase token."""

    def process_view(self, request, callback, callback_args, callback_kwargs):
        if getattr(request, "firebase_claims", None):
            return None
        return super().process_view(
            request,
            callback,
            callback_args,
            callback_kwargs,
        )

import logging
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from firebase_admin import auth
from firebase_admin.exceptions import FirebaseError
from google.api_core.exceptions import GoogleAPICallError


logger = logging.getLogger(__name__)
APPROVER_ROLES = {"APPROVER", "ADMIN"}
VALID_ROLES = {"USER", "APPROVER", "ADMIN"}


bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict[str, Any]:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Firebase Bearer ID token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        return auth.verify_id_token(credentials.credentials, check_revoked=True)
    except (ValueError, FirebaseError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Firebase ID token is invalid or expired.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def get_firestore(request: Request):
    return request.app.state.firestore


def get_user_role(db, user_id: str) -> str:
    try:
        profile = db.collection("users").document(user_id).get()
    except (FirebaseError, GoogleAPICallError) as exc:
        logger.error("Firebase role lookup failed.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not verify the Firebase user's role.",
        ) from exc

    role = (profile.to_dict() or {}).get("role") if profile.exists else "USER"
    if not isinstance(role, str) or role not in VALID_ROLES:
        logger.error("Firebase user profile has a missing or invalid role.")
        return "USER"
    return role


def require_approver(
    user: dict[str, Any] = Depends(get_current_user),
    db=Depends(get_firestore),
) -> dict[str, Any]:
    if get_user_role(db, user["uid"]) not in APPROVER_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="APPROVER or ADMIN role is required.",
        )
    return user


def require_admin(
    user: dict[str, Any] = Depends(get_current_user),
    db=Depends(get_firestore),
) -> dict[str, Any]:
    if get_user_role(db, user["uid"]) != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="ADMIN role is required.",
        )
    return user

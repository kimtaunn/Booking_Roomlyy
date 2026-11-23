import os
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from firebase_admin import auth
from firebase_admin.exceptions import FirebaseError
from google.api_core.exceptions import GoogleAPICallError

from firebase_api.auth import (
    get_current_user,
    get_firestore,
    require_admin,
    require_approver,
)
from firebase_api.firebase import initialize_firestore
from firebase_api.schemas import (
    BookingCreate,
    BookingDecision,
    UserRoleUpdate,
    WaitlistCreate,
)
from firebase_api.services import (
    BookingConflict,
    BookingError,
    BookingNotFound,
    CapacityExceeded,
    InvalidBookingState,
    RoomNotFound,
    RoomUnavailable,
    WaitlistNotNeeded,
    assign_user_role,
    create_booking_with_lock,
    create_waitlist_entry,
    decide_booking,
    get_calendar_events,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.firestore = initialize_firestore()
    yield


app = FastAPI(title="Roomly Firebase API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in os.getenv("CORS_ALLOWED_ORIGINS", "").split(",")
        if origin.strip()
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["Authorization", "Content-Type"],
)


def _raise_booking_http_error(exc: BookingError) -> None:
    if isinstance(exc, BookingConflict):
        code = status.HTTP_409_CONFLICT
    elif isinstance(exc, (RoomNotFound, BookingNotFound)):
        code = status.HTTP_404_NOT_FOUND
    elif isinstance(exc, CapacityExceeded):
        code = status.HTTP_422_UNPROCESSABLE_ENTITY
    elif isinstance(exc, WaitlistNotNeeded):
        code = status.HTTP_409_CONFLICT
    elif isinstance(exc, (RoomUnavailable, InvalidBookingState)):
        code = status.HTTP_409_CONFLICT
    else:
        code = status.HTTP_400_BAD_REQUEST
    raise HTTPException(status_code=code, detail=str(exc)) from exc


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/bookings", status_code=status.HTTP_201_CREATED)
def create_booking(
    payload: BookingCreate,
    user: dict[str, Any] = Depends(get_current_user),
    db=Depends(get_firestore),
):
    try:
        return create_booking_with_lock(
            db,
            room_id=payload.room_id,
            start_time=payload.start_time,
            end_time=payload.end_time,
            user_id=user["uid"],
            attendee_count=payload.attendee_count,
            purpose=payload.purpose,
        )
    except BookingError as exc:
        _raise_booking_http_error(exc)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


@app.post("/rooms/{room_id}/waitlist", status_code=status.HTTP_201_CREATED)
def join_waitlist(
    room_id: str,
    payload: WaitlistCreate,
    user: dict[str, Any] = Depends(get_current_user),
    db=Depends(get_firestore),
):
    try:
        return create_waitlist_entry(
            db,
            room_id=room_id,
            start_time=payload.start_time,
            end_time=payload.end_time,
            user_id=user["uid"],
            attendee_count=payload.attendee_count,
            purpose=payload.purpose,
        )
    except BookingError as exc:
        _raise_booking_http_error(exc)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


@app.post("/bookings/{booking_id}/decision")
def booking_decision(
    booking_id: str,
    payload: BookingDecision,
    user: dict[str, Any] = Depends(require_approver),
    db=Depends(get_firestore),
):
    try:
        return decide_booking(
            db,
            booking_id=booking_id,
            approver_id=user["uid"],
            decision=payload.decision,
            reason=payload.reason,
        )
    except BookingError as exc:
        _raise_booking_http_error(exc)


@app.patch("/users/{user_id}/role")
def update_user_role(
    user_id: str,
    payload: UserRoleUpdate,
    user: dict[str, Any] = Depends(require_admin),
    db=Depends(get_firestore),
):
    if user_id == user["uid"]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Admins cannot change their own role.",
        )
    try:
        return assign_user_role(db, user_id=user_id, role=payload.role)
    except auth.UserNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Firebase user does not exist.",
        ) from exc
    except (FirebaseError, GoogleAPICallError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not update the Firebase user's role.",
        ) from exc


@app.get(
    "/rooms/{room_id}/calendar",
    dependencies=[Depends(get_current_user)],
)
def room_calendar(
    room_id: str,
    start_time: datetime = Query(),
    end_time: datetime = Query(),
    db=Depends(get_firestore),
):
    try:
        return get_calendar_events(
            db, room_id=room_id, start_time=start_time, end_time=end_time
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

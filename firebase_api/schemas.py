from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, StrictInt, field_validator, model_validator


class BookingCreate(BaseModel):
    room_id: str = Field(min_length=1, max_length=128)
    start_time: datetime
    end_time: datetime
    attendee_count: StrictInt = Field(gt=0)
    purpose: str = Field(min_length=1, max_length=1000)

    @field_validator("room_id")
    @classmethod
    def require_single_document_id(cls, value: str) -> str:
        if "/" in value:
            raise ValueError("room_id cannot contain '/'.")
        return value

    @field_validator("start_time", "end_time")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Datetime values must include a timezone.")
        return value

    @model_validator(mode="after")
    def require_positive_duration(self):
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be later than start_time.")
        return self


class WaitlistCreate(BaseModel):
    start_time: datetime
    end_time: datetime
    attendee_count: StrictInt = Field(gt=0)
    purpose: str = Field(min_length=1, max_length=1000)

    @field_validator("start_time", "end_time")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Datetime values must include a timezone.")
        return value

    @model_validator(mode="after")
    def require_positive_duration(self):
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be later than start_time.")
        return self


class BookingDecision(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    reason: str = Field(default="", max_length=1000)


class UserRoleUpdate(BaseModel):
    role: Literal["USER", "APPROVER", "ADMIN"]
